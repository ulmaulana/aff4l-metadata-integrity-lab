/**
 * Queue processing while a page is open (ADR 0006). There is no resident
 * worker: a page that shows queued runs calls a process endpoint, which runs
 * one short batch of one queue, and calls it again while runs wait. The run
 * set page uses `POST /api/run-sets/{id}/process`; pages that show standalone
 * runs use `POST /api/runs/process`.
 *
 * Both endpoints answer 202 with `busy: true` when a batch of the same queue
 * already runs (another tab, another page). That is not a failure: the page
 * waits and asks again.
 */
import type { components } from "@coverage/api-types";
import { useEffect, useEffectEvent, useState } from "react";
import { ApiError, NetworkError, describeApiError } from "./client";

export type BatchOut = components["schemas"]["BatchOut"];

export interface ProcessingState {
  /** True while the page has runs to process. */
  active: boolean;
  /** True when the last call found a batch of the same queue already running. */
  busy: boolean;
  /** The last batch the page ran itself, if any. */
  lastBatch: BatchOut | null;
  /** Why the last call failed, and whether the page keeps trying. */
  failure: { message: string; retrying: boolean } | null;
}

/** What one call of a process endpoint did, as the loop needs it. */
export interface ProcessOutcome {
  /** The endpoint answered 202: another batch of the same queue runs. Nothing was started. */
  busy: boolean;
  batch: BatchOut;
  /** Runs finished or changed, so the page refreshed what shows them. */
  moved: boolean;
  /** False when nothing is left to process; the loop then stops. */
  more: boolean;
}

/** After a batch that did work, the next call follows after 1 s. */
export const PROCESS_AGAIN_MS = 1_000;
/** Each idle batch (and every busy answer) waits 5 s more, ... */
export const PROCESS_IDLE_MS = 5_000;
/** ... up to 30 s. */
export const PROCESS_MAX_WAIT_MS = 30_000;

/** True when the batch finished, recovered or ended runs. */
export function batchMoved(batch: BatchOut): boolean {
  return batch.executed + batch.recovered + batch.failed_after_cut_off > 0;
}

/**
 * The wait before the next call and the new count of idle rounds. A busy
 * answer waits 5 s and leaves the count alone: the other batch is doing the
 * work. A batch that moved runs, or stopped at its time budget, asks again
 * after 1 s; idle batches back off by 5 s each, up to 30 s.
 */
export function nextProcessDelay(
  outcome: Pick<ProcessOutcome, "busy" | "moved" | "batch">,
  idleRounds: number,
): { delay: number; idleRounds: number } {
  if (outcome.busy) return { delay: PROCESS_IDLE_MS, idleRounds };
  const rounds = outcome.moved || outcome.batch.stopped_by_budget ? 0 : idleRounds + 1;
  return {
    delay:
      rounds === 0 ? PROCESS_AGAIN_MS : Math.min(PROCESS_MAX_WAIT_MS, PROCESS_IDLE_MS * rounds),
    idleRounds: rounds,
  };
}

/** Network failures, rate limits and server errors are worth another try. */
export function retryableProcessError(error: unknown): boolean {
  if (error instanceof NetworkError) return true;
  return error instanceof ApiError && (error.status >= 500 || error.status === 429);
}

/**
 * Calls `process` while `active`, one call at a time, with the waits of
 * nextProcessDelay; failures that are worth another try back off from 5 s to
 * 30 s, others stop the loop. `queue` names the queue: a new one restarts the
 * loop. `process` reads the page's current values; it may change on every
 * render without restarting anything.
 */
export function useProcessingLoop(
  queue: string,
  active: boolean,
  process: (signal: AbortSignal) => Promise<ProcessOutcome>,
): ProcessingState {
  const [busy, setBusy] = useState(false);
  const [lastBatch, setLastBatch] = useState<BatchOut | null>(null);
  const [failure, setFailure] = useState<ProcessingState["failure"]>(null);
  const callProcess = useEffectEvent(process);

  useEffect(() => {
    if (!active) return undefined;
    const controller = new AbortController();
    // A function, so each check reads the signal again after an await.
    const stopped = () => controller.signal.aborted;
    let timer: number | undefined;
    let idleRounds = 0;
    let failures = 0;

    const schedule = (delay: number) => {
      timer = window.setTimeout(() => {
        void tick();
      }, delay);
    };

    async function tick() {
      try {
        const outcome = await callProcess(controller.signal);
        if (stopped()) return;
        failures = 0;
        setFailure(null);
        setBusy(outcome.busy);
        // A busy answer carries an empty batch; keep the last real one.
        if (!outcome.busy) setLastBatch(outcome.batch);
        if (!outcome.more) return;
        const next = nextProcessDelay(outcome, idleRounds);
        idleRounds = next.idleRounds;
        schedule(next.delay);
      } catch (error) {
        if (stopped()) return;
        const again = retryableProcessError(error);
        setBusy(false);
        setFailure({ message: describeApiError(error), retrying: again });
        if (!again) return;
        failures += 1;
        schedule(Math.min(PROCESS_MAX_WAIT_MS, PROCESS_IDLE_MS * 2 ** (failures - 1)));
      }
    }

    void tick();
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [active, queue]);

  return {
    active,
    busy: active && busy,
    lastBatch: active ? lastBatch : null,
    failure: active ? failure : null,
  };
}
