/**
 * Queue processing while a page is open (ADR 0006): the pace of the loop and
 * the processing of standalone runs. Batches are fixtures in the API's shapes.
 */
import { QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, NetworkError } from "../../src/api/client";
import {
  PROCESS_AGAIN_MS,
  PROCESS_IDLE_MS,
  PROCESS_MAX_WAIT_MS,
  batchMoved,
  nextProcessDelay,
  retryableProcessError,
  type BatchOut,
} from "../../src/api/processing";
import { queryKeys } from "../../src/api/query-keys";
import { useRunsProcessing, type RunsProcessOut } from "../../src/api/runs";
import { json, requestPath, testQueryClient } from "./render-with-providers";

const idle: BatchOut = {
  executed: 0,
  deferred_busy: 0,
  skipped: 0,
  recovered: 0,
  failed_after_cut_off: 0,
  stopped_by_budget: false,
  duration_ms: 3,
  queued_remaining: 1,
};
const worked: BatchOut = { ...idle, executed: 2, duration_ms: 412, queued_remaining: 0 };

beforeEach(() => {
  document.cookie = "coverage_csrf=test-csrf";
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("the pace of page processing", () => {
  it("counts executed, recovered and cut-off runs as moved", () => {
    expect(batchMoved(idle)).toBe(false);
    expect(batchMoved(worked)).toBe(true);
    expect(batchMoved({ ...idle, recovered: 1 })).toBe(true);
    expect(batchMoved({ ...idle, failed_after_cut_off: 1 })).toBe(true);
  });

  it("asks again after 1 s when runs moved and backs off to 30 s when idle", () => {
    expect(nextProcessDelay({ busy: false, moved: true, batch: worked }, 3)).toEqual({
      delay: PROCESS_AGAIN_MS,
      idleRounds: 0,
    });
    expect(nextProcessDelay({ busy: false, moved: false, batch: idle }, 0)).toEqual({
      delay: PROCESS_IDLE_MS,
      idleRounds: 1,
    });
    expect(nextProcessDelay({ busy: false, moved: false, batch: idle }, 9).delay).toBe(
      PROCESS_MAX_WAIT_MS,
    );
    // A batch cut off by its time budget left work behind.
    expect(
      nextProcessDelay(
        { busy: false, moved: false, batch: { ...idle, stopped_by_budget: true } },
        2,
      ),
    ).toEqual({ delay: PROCESS_AGAIN_MS, idleRounds: 0 });
  });

  it("waits 5 s on a busy answer without counting it as idle", () => {
    expect(nextProcessDelay({ busy: true, moved: false, batch: idle }, 2)).toEqual({
      delay: PROCESS_IDLE_MS,
      idleRounds: 2,
    });
  });

  it("tries again after network failures, rate limits and server errors only", () => {
    const answer = (status: number) => new ApiError("POST", "/api/runs/process", status, null);
    expect(retryableProcessError(new NetworkError("POST", "/api/runs/process", { cause: 1 }))).toBe(
      true,
    );
    expect(retryableProcessError(answer(503))).toBe(true);
    expect(retryableProcessError(answer(429))).toBe(true);
    expect(retryableProcessError(answer(401))).toBe(false);
    expect(retryableProcessError(new Error("other"))).toBe(false);
  });
});

describe("useRunsProcessing", () => {
  function setup(answers: Response[]) {
    const fetchMock = vi.fn<typeof fetch>();
    for (const answer of answers) fetchMock.mockResolvedValueOnce(answer);
    vi.stubGlobal("fetch", fetchMock);
    const client = testQueryClient();
    const invalidate = vi.spyOn(client, "invalidateQueries");
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );
    return { fetchMock, invalidate, wrapper };
  }

  async function flush(ms = 0) {
    await act(async () => {
      await vi.advanceTimersByTimeAsync(ms);
    });
  }

  it("processes the standalone queue with the CSRF header and refreshes the runs", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    const { fetchMock, invalidate, wrapper } = setup([
      json({ busy: false, batch: worked } satisfies RunsProcessOut),
      json({ busy: false, batch: idle } satisfies RunsProcessOut),
    ]);
    const { result } = renderHook(() => useRunsProcessing(true), { wrapper });
    await flush();

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [input, init] = fetchMock.mock.calls[0] ?? [];
    expect(requestPath(input as URL)).toBe("/api/runs/process");
    expect(init?.method).toBe("POST");
    expect(new Headers(init?.headers).get("X-CSRF-Token")).toBe("test-csrf");
    expect(result.current).toEqual({ active: true, busy: false, lastBatch: worked, failure: null });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: queryKeys.runs.all });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: queryKeys.account.all });

    // Runs moved, so the page asks again after 1 s.
    await flush(PROCESS_AGAIN_MS);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(result.current.lastBatch).toEqual(idle);
  });

  it("treats 202 busy as no failure, keeps the last batch and asks again", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    const { fetchMock, invalidate, wrapper } = setup([
      json({ busy: true, batch: { ...idle, queued_remaining: 0 } } satisfies RunsProcessOut, 202),
      json({ busy: false, batch: worked } satisfies RunsProcessOut),
    ]);
    const { result } = renderHook(() => useRunsProcessing(true), { wrapper });
    await flush();
    expect(result.current).toEqual({ active: true, busy: true, lastBatch: null, failure: null });
    expect(invalidate).not.toHaveBeenCalled();

    await flush(PROCESS_IDLE_MS);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(result.current).toEqual({ active: true, busy: false, lastBatch: worked, failure: null });
  });

  it("stops and says why when the API refuses, and does nothing while inactive", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    const { fetchMock, wrapper } = setup([
      json({ error: { code: "sign_in_required", message: "Sign in to continue." } }, 401),
    ]);
    const { result, rerender } = renderHook(({ active }) => useRunsProcessing(active), {
      wrapper,
      initialProps: { active: false },
    });
    await flush(60_000);
    expect(fetchMock).not.toHaveBeenCalled();
    expect(result.current).toEqual({ active: false, busy: false, lastBatch: null, failure: null });

    rerender({ active: true });
    await flush();
    expect(result.current.failure).toEqual({ message: "Sign in to continue.", retrying: false });
    await flush(60_000);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
