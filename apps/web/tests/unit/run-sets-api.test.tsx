import { QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  ApiError,
  NetworkError,
  attachmentName,
  describeApiError,
  downloadFromApi,
} from "../../src/api/client";
import { PROCESS_IDLE_MS } from "../../src/api/processing";
import { queryKeys } from "../../src/api/query-keys";
import {
  SHARE_TOKEN_HEADER,
  activeRunCount,
  downloadSharedAttachment,
  importProblems,
  parseManifestFile,
  sharedExports,
  sharedRerunErrorMessage,
  sharedRerunRefusal,
  shareUrl,
  statusCountsChanged,
  useRerunSharedRun,
  useRunSetProcessing,
  useSharedRunSet,
  useSharedRuns,
  type RunOut,
  type RunSetOut,
  type RunSetProcessOut,
  type SharedRunSetOut,
} from "../../src/api/run-sets";
import { routeFetch } from "./api-fixtures";
import { json, requestPath, testQueryClient } from "./render-with-providers";

const TOKEN = "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789-_";

// Fixture run set and batch in the API's shapes; not research results.
function runSet(statusCounts: Record<string, number>): RunSetOut {
  return {
    id: 3,
    name: "Fixture run set",
    is_demo: false,
    created_at: "2026-11-27T08:00:00Z",
    plan: { sources: [], profiles: [], mutations: [], verifiers: [], skipped: [] },
    run_count: Object.values(statusCounts).reduce((sum, count) => sum + count, 0),
    status_counts: statusCounts,
  };
}

const batch = {
  executed: 2,
  deferred_busy: 0,
  skipped: 0,
  recovered: 0,
  failed_after_cut_off: 0,
  stopped_by_budget: false,
  duration_ms: 412,
  queued_remaining: 0,
};

/** A busy answer (HTTP 202) carries an empty batch: nothing was started. */
const emptyBatch = {
  executed: 0,
  deferred_busy: 0,
  skipped: 0,
  recovered: 0,
  failed_after_cut_off: 0,
  stopped_by_budget: false,
  duration_ms: 0,
  queued_remaining: 0,
};

function runFixture(overrides: Partial<RunOut> = {}): RunOut {
  return {
    id: 31,
    run_set_id: 3,
    mutation_id: 5,
    catalog_id: "M1",
    verifier: {
      key: "reference",
      display_name: "Reference verifier",
      version: "1.0.0",
      mode: "automated",
    },
    profile: { hash_algorithm: "sha256", signature_form: "cms" },
    status: "finished",
    manual: false,
    imported: false,
    sandboxed: false,
    result: "detected",
    baseline_verdict: null,
    capability_confirmed: true,
    requested_by_owner: true,
    rerun_of_id: null,
    created_at: "2026-11-27T08:00:00Z",
    queued_at: "2026-11-27T08:00:01Z",
    started_at: "2026-11-27T08:00:02Z",
    finished_at: "2026-11-27T08:00:03Z",
    ...overrides,
  };
}

function wrapperFor(client = testQueryClient()) {
  return {
    client,
    wrapper: ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    ),
  };
}

/** The share token header of one fetch call, and whether its URL names the token. */
function tokenOf(call: Parameters<typeof fetch>): { header: string | null; inUrl: boolean } {
  const [input, init] = call;
  return {
    header: new Headers(init?.headers).get(SHARE_TOKEN_HEADER),
    inUrl: requestPath(input).includes(TOKEN),
  };
}

beforeEach(() => {
  document.cookie = "coverage_csrf=test-csrf";
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("describeApiError", () => {
  it("shows the API's own message, or only the status, never the request path", () => {
    const path = "/api/shared/run-set";
    expect(
      describeApiError(
        new ApiError("GET", path, 404, {
          error: { code: "share_link_invalid", message: "This share link does not exist." },
        }),
      ),
    ).toBe("This share link does not exist.");
    const proxied = describeApiError(new ApiError("GET", path, 502, "<html>Bad gateway</html>"));
    expect(proxied).toBe("The API answered HTTP 502.");
    expect(proxied).not.toContain("token");
    expect(describeApiError(new NetworkError("GET", path, { cause: new Error("x") }))).toBe(
      "The API could not be reached.",
    );
  });
});

describe("run set facts", () => {
  it("counts pending, queued and running runs as active", () => {
    expect(activeRunCount(runSet({ finished: 4, queued: 2, running: 1, pending: 3 }))).toBe(6);
    expect(activeRunCount(runSet({ finished: 4, awaiting_manual: 2, awaiting_import: 1 }))).toBe(0);
  });

  it("keeps the share token in the fragment of /share", () => {
    expect(shareUrl("tok_en-1234567890abcdefgh", "https://lab.example")).toBe(
      "https://lab.example/share#tok_en-1234567890abcdefgh",
    );
  });

  it("reads the file name of an attachment header", () => {
    expect(attachmentName('attachment; filename="run-set-3.csv"', "x.csv")).toBe("run-set-3.csv");
    expect(attachmentName('attachment; filename="../../etc/passwd"', "x.csv")).toBe("x.csv");
    expect(attachmentName(null, "x.json")).toBe("x.json");
  });
});

describe("parseManifestFile", () => {
  it("accepts the execute-plan file and a bare list", () => {
    expect(parseManifestFile('{"manifests": [{"verifier": "aff4-forensic"}]}')).toEqual([
      { verifier: "aff4-forensic" },
    ]);
    expect(parseManifestFile('[{"a": 1}, {"b": 2}]')).toHaveLength(2);
  });

  it.each([
    ["not json", "The file is not JSON."],
    ['{"runs": []}', 'The file has no "manifests" list.'],
    ['{"manifests": []}', "The file lists no manifests."],
    ['{"manifests": [1]}', "Manifest 0 is not an object."],
    [JSON.stringify({ manifests: Array.from({ length: 501 }, () => ({})) }), "501 manifests"],
  ])("refuses %s", (text, message) => {
    expect(() => parseManifestFile(text)).toThrow(message);
  });

  it("lists the API's refusals by manifest index", () => {
    const error = new ApiError("POST", "/api/run-sets/3/imports", 422, {
      error: {
        code: "import_rejected",
        message: "Importing the manifests failed: 1 of 2 were refused, so none was stored.",
        details: { problems: [{ index: 1, reason: "the recipe digest does not match" }] },
      },
    });
    expect(importProblems(error)).toEqual([
      { index: 1, reason: "the recipe digest does not match" },
    ]);
    expect(importProblems(new Error("other"))).toEqual([]);
  });
});

describe("downloadFromApi", () => {
  it("saves the export under the server's file name", async () => {
    const fetchMock = vi.fn<typeof fetch>(() =>
      Promise.resolve(
        new Response("run_id,result\n", {
          headers: {
            "Content-Type": "text/csv; charset=utf-8",
            "Content-Disposition": 'attachment; filename="run-set-3.csv"',
          },
        }),
      ),
    );
    vi.stubGlobal("fetch", fetchMock);
    // jsdom has no object URLs.
    Object.defineProperty(URL, "createObjectURL", {
      value: vi.fn(() => "blob:fixture"),
      configurable: true,
    });
    Object.defineProperty(URL, "revokeObjectURL", { value: vi.fn(), configurable: true });
    const clicks: string[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      clicks.push(`${this.download} ${this.href}`);
    });

    await expect(downloadFromApi("/api/run-sets/3/export.csv", "fallback.csv")).resolves.toBe(
      "run-set-3.csv",
    );
    expect(clicks).toEqual(["run-set-3.csv blob:fixture"]);
    const [input, init] = fetchMock.mock.calls[0] ?? [];
    expect(requestPath(input as URL)).toBe("/api/run-sets/3/export.csv");
    expect(init?.credentials).toBe("include");
  });

  it("reports the API's error instead of saving its body", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn<typeof fetch>(() =>
        Promise.resolve(
          json({ error: { code: "sign_in_required", message: "Sign-in required." } }, 401),
        ),
      ),
    );
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click");
    await expect(downloadFromApi("/api/account/export", "a.json")).rejects.toMatchObject({
      status: 401,
      message: "Sign-in required.",
    });
    expect(click).not.toHaveBeenCalled();
  });
});

describe("useRunSetProcessing", () => {
  it("processes this run set's queue while runs wait and stores the run set it returns", async () => {
    const finished = runSet({ finished: 3 });
    const fetchMock = vi.fn<typeof fetch>(() =>
      Promise.resolve(json({ busy: false, batch, run_set: finished } satisfies RunSetProcessOut)),
    );
    vi.stubGlobal("fetch", fetchMock);
    const client = testQueryClient();
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );

    const { result } = renderHook(() => useRunSetProcessing(3, true), { wrapper });
    await waitFor(() => {
      expect(result.current.lastBatch?.executed).toBe(2);
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [input, init] = fetchMock.mock.calls[0] ?? [];
    expect(requestPath(input as URL)).toBe("/api/run-sets/3/process");
    expect(init?.method).toBe("POST");
    expect(new Headers(init?.headers).get("X-CSRF-Token")).toBe("test-csrf");
    expect(client.getQueryData(queryKeys.runSets.detail(3))).toEqual(finished);
  });

  it("does nothing while no run waits", () => {
    const fetchMock = vi.fn<typeof fetch>();
    vi.stubGlobal("fetch", fetchMock);
    const client = testQueryClient();
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );
    const { result } = renderHook(() => useRunSetProcessing(3, false), { wrapper });
    expect(result.current).toEqual({ active: false, busy: false, lastBatch: null, failure: null });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("stops and says why when the API refuses the batch", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn<typeof fetch>(() =>
        Promise.resolve(json({ error: { code: "not_found", message: "Run set not found." } }, 404)),
      ),
    );
    const client = testQueryClient();
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );
    const { result } = renderHook(() => useRunSetProcessing(3, true), { wrapper });
    await waitFor(() => {
      expect(result.current.failure).toEqual({ message: "Run set not found.", retrying: false });
    });
  });

  it("waits while another batch of the run set runs, without a failure, then asks again", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    const waiting = runSet({ finished: 2, queued: 1 });
    // Another tab's batch finished the queued run meanwhile: the counts tell.
    const movedElsewhere = runSet({ finished: 3 });
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(
        json({ busy: true, batch: emptyBatch, run_set: waiting } satisfies RunSetProcessOut, 202),
      )
      .mockResolvedValueOnce(
        json(
          { busy: true, batch: emptyBatch, run_set: movedElsewhere } satisfies RunSetProcessOut,
          202,
        ),
      );
    vi.stubGlobal("fetch", fetchMock);
    const { client, wrapper } = wrapperFor();
    client.setQueryData(queryKeys.runSets.detail(3), waiting);
    const invalidate = vi.spyOn(client, "invalidateQueries");

    const { result } = renderHook(() => useRunSetProcessing(3, true), { wrapper });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(result.current).toEqual({ active: true, busy: true, lastBatch: null, failure: null });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(invalidate).not.toHaveBeenCalled();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(PROCESS_IDLE_MS);
    });
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(client.getQueryData(queryKeys.runSets.detail(3))).toEqual(movedElsewhere);
    expect(invalidate).toHaveBeenCalledWith({ queryKey: queryKeys.runSets.matrices(3) });
    // Nothing waits any more, so the page stops asking.
    await act(async () => {
      await vi.advanceTimersByTimeAsync(60_000);
    });
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(result.current.failure).toBeNull();
  });
});

describe("statusCountsChanged", () => {
  it("tells when a status count or the run count differs", () => {
    expect(statusCountsChanged(runSet({ finished: 2 }), runSet({ finished: 2 }))).toBe(false);
    expect(statusCountsChanged(runSet({ queued: 1 }), runSet({ running: 1 }))).toBe(true);
    expect(statusCountsChanged(runSet({ finished: 2 }), runSet({ finished: 3 }))).toBe(true);
  });
});

describe("a run set opened through a share link", () => {
  const shared: SharedRunSetOut = {
    read_only: true,
    allow_rerun: true,
    run_set: runSet({ finished: 2 }),
  };

  it("sends the token only in the X-Share-Token header", async () => {
    const fetchMock = routeFetch({ "GET /api/shared/run-set": shared });
    vi.stubGlobal("fetch", fetchMock);
    const { wrapper } = wrapperFor();
    const { result } = renderHook(() => useSharedRunSet(TOKEN), { wrapper });
    await waitFor(() => {
      expect(result.current.data).toEqual(shared);
    });
    const [call] = fetchMock.mock.calls;
    if (call === undefined) throw new Error("no request");
    expect(tokenOf(call)).toEqual({ header: TOKEN, inUrl: false });
  });

  it("lists the shared runs with the baseline verdict filter and the token in the header", async () => {
    const page = { items: [runFixture({ catalog_id: "M12" })], total: 1, limit: 50, offset: 0 };
    const fetchMock = routeFetch({
      "GET /api/shared/runs?baseline_verdict=valid&limit=50&offset=0": page,
    });
    vi.stubGlobal("fetch", fetchMock);
    const { wrapper } = wrapperFor();
    const { result } = renderHook(() => useSharedRuns(TOKEN, { baselineVerdict: "valid" }), {
      wrapper,
    });
    await waitFor(() => {
      expect(result.current.runs.map((run) => run.id)).toEqual([31]);
    });
    for (const call of fetchMock.mock.calls) {
      expect(tokenOf(call)).toEqual({ header: TOKEN, inUrl: false });
    }
  });

  it("re-runs with the CSRF and token headers and refreshes the shared run list", async () => {
    const fetchMock = routeFetch({
      "POST /api/shared/runs/31/rerun": () =>
        json(runFixture({ id: 40, status: "queued", requested_by_owner: false }), 201),
    });
    vi.stubGlobal("fetch", fetchMock);
    const { client, wrapper } = wrapperFor();
    const invalidate = vi.spyOn(client, "invalidateQueries");
    const { result } = renderHook(() => useRerunSharedRun(TOKEN), { wrapper });
    await act(async () => {
      await result.current.mutateAsync(31);
    });
    const [call] = fetchMock.mock.calls;
    if (call === undefined) throw new Error("no request");
    expect(tokenOf(call)).toEqual({ header: TOKEN, inUrl: false });
    expect(new Headers(call[1]?.headers).get("X-CSRF-Token")).toBe("test-csrf");
    expect(invalidate).toHaveBeenCalledWith({ queryKey: queryKeys.shared.runLists(TOKEN) });
    // Examiners' re-runs never become matrix cells, so the matrix is not read again.
    expect(invalidate).not.toHaveBeenCalledWith({ queryKey: queryKeys.shared.matrices(TOKEN) });
  });

  it("exports and downloads evidence with the token in the header", async () => {
    expect(sharedExports(TOKEN, 3)).toEqual({
      csvPath: "/api/shared/export.csv",
      jsonPath: "/api/shared/export.json",
      stem: "run-set-3",
      headers: { [SHARE_TOKEN_HEADER]: TOKEN },
    });

    const fetchMock = routeFetch({
      "GET /api/shared/runs/31/attachment": {
        url: "/api/storage/local/fixture-download",
        file_name: "run-31-evidence.png",
      },
      "GET /api/shared/export.csv": () =>
        new Response("run_id,result\n", {
          headers: {
            "Content-Type": "text/csv; charset=utf-8",
            "Content-Disposition": 'attachment; filename="run-set-3.csv"',
          },
        }),
    });
    vi.stubGlobal("fetch", fetchMock);
    Object.defineProperty(URL, "createObjectURL", {
      value: vi.fn(() => "blob:fixture"),
      configurable: true,
    });
    Object.defineProperty(URL, "revokeObjectURL", { value: vi.fn(), configurable: true });
    const clicks: string[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      clicks.push(this.href);
    });

    await downloadSharedAttachment(TOKEN, 31);
    const target = sharedExports(TOKEN, 3);
    await expect(downloadFromApi(target.csvPath, "x.csv", target.headers)).resolves.toBe(
      "run-set-3.csv",
    );
    expect(clicks).toEqual([
      `${window.location.origin}/api/storage/local/fixture-download`,
      "blob:fixture",
    ]);
    // The signed URL is followed by a link, without the token; the api requests carry it.
    expect(clicks.some((href) => href.includes(TOKEN))).toBe(false);
    for (const call of fetchMock.mock.calls) {
      expect(tokenOf(call)).toEqual({ header: TOKEN, inUrl: false });
    }
  });
});

describe("sharedRerunRefusal", () => {
  const verifiers = [
    { key: "reference", runs_in_service: true },
    { key: "aff4-forensic", runs_in_service: false },
  ];

  it("accepts a run the owner requested of a verifier the service runs", () => {
    expect(sharedRerunRefusal(runFixture(), verifiers)).toBeNull();
    expect(sharedRerunRefusal(runFixture(), undefined)).toBeNull();
  });

  it("refuses an examiner's re-run", () => {
    expect(sharedRerunRefusal(runFixture({ requested_by_owner: false }), verifiers)).toBe(
      "examiner_rerun",
    );
  });

  const refused: [string, Partial<RunOut>][] = [
    ["a manual run", { manual: true }],
    ["an imported run", { imported: true }],
    ["a run awaiting a manual result", { status: "awaiting_manual" }],
    ["a run awaiting an import", { status: "awaiting_import" }],
    [
      "a run of a verifier the service does not run",
      {
        verifier: {
          key: "aff4-forensic",
          display_name: "aff4-forensic",
          version: "0.1.2",
          mode: "automated",
        },
      },
    ],
    [
      "a run of a manual verifier",
      {
        verifier: { key: "factum-rs", display_name: "factum-rs", version: "2.6.0", mode: "manual" },
      },
    ],
  ];

  it.each(refused)("refuses %s", (_, overrides) => {
    expect(sharedRerunRefusal(runFixture(overrides), verifiers)).toBe("not_in_service");
  });
});

describe("sharedRerunErrorMessage", () => {
  const refusal = (status: number, code: string, message: string) =>
    new ApiError("POST", "/api/shared/runs/31/rerun", status, { error: { code, message } });

  it("names the new 409 refusals in the page's words", () => {
    expect(
      sharedRerunErrorMessage(refusal(409, "rerun_exists", "Re-run failed: already re-run.")),
    ).toBe(
      "This run was already re-run through this share link. Each run can be re-run once per link; the re-run is listed under Runs.",
    );
    expect(
      sharedRerunErrorMessage(refusal(409, "rerun_not_supported", "Re-run failed: not here.")),
    ).toMatch(/^This run cannot be re-run through a share link\./);
  });

  it("keeps the API's own sentence for other errors, never the token", () => {
    const quota = refusal(
      409,
      "quota_exceeded",
      "Run quota reached: 200 of 200 runs started today (UTC); this needs 1 more.",
    );
    expect(sharedRerunErrorMessage(quota)).toBe(
      "Run quota reached: 200 of 200 runs started today (UTC); this needs 1 more.",
    );
    expect(
      sharedRerunErrorMessage(new ApiError("POST", "/api/shared/runs/31/rerun", 502, null)),
    ).toBe("The API answered HTTP 502.");
  });
});
