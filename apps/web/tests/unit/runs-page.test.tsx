/**
 * The runs page (PRD F7): list, filters, run strip, details, re-run, live
 * processing (ADR 0006) and the import section (F6). API answers are fixtures
 * in the generated schema types: not real digests, runs or verifier output.
 */
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { RunSetOut } from "../../src/api/run-sets";
import type { ManifestOut, RunDetailOut, RunOut, RunPage } from "../../src/api/runs";
import { HashAlgorithmProvider } from "../../src/app/hash-algorithm";
import { RunsPage } from "../../src/pages/RunsPage";
import { routeFetch, signedInMe, signedOut, signedOutMe } from "./api-fixtures";
import { json, renderWithProviders, requestPath } from "./render-with-providers";

const REFERENCE = {
  key: "reference",
  display_name: "Reference verifier",
  version: "1.0.0",
  mode: "automated",
} as const;
const FACTUM = {
  key: "factum-rs",
  display_name: "factum-rs",
  version: "2.6.0",
  mode: "manual",
} as const;
const AFF4_FORENSIC = {
  key: "aff4-forensic",
  display_name: "aff4-forensic",
  version: "0.1.2",
  mode: "automated",
} as const;

function runFixture(overrides: Partial<RunOut> = {}): RunOut {
  return {
    id: 41,
    run_set_id: null,
    mutation_id: 7,
    catalog_id: "M1",
    verifier: REFERENCE,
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
    queued_at: "2026-11-27T08:00:00Z",
    started_at: "2026-11-27T08:00:01Z",
    finished_at: "2026-11-27T08:00:02Z",
    ...overrides,
  };
}

function manifestFixture(overrides: Partial<ManifestOut> = {}): ManifestOut {
  return {
    manifest_version: 1,
    spec_revision: "AFF4-L Standard v1.0-ALPHA, Revision 1, September 2026",
    mutation: "M1",
    recipe: { mutation: "M1", params: { member: "information.turtle" } },
    recipe_digest: "aa".repeat(32),
    source_digest: "ab".repeat(32),
    container_digest: "cd".repeat(32),
    verifier: "reference",
    verifier_name: "Reference verifier",
    verifier_version: "1.0.0",
    mode: "automated",
    profile: { hash_algorithm: "sha256", signature_form: "cms" },
    capability_confirmed: true,
    support: "supported",
    verdict: "invalid",
    result: "detected",
    baseline_verdict: null,
    openssl_version: "OpenSSL 3.0.18 fixture",
    commands: [
      {
        argv: ["openssl", "cms", "-verify", "-binary", "-inform", "PEM"],
        exit_code: 0,
        output: "fixture command output",
        output_truncated: true,
        duration_ms: 1800,
        timed_out: false,
        sandboxed: false,
      },
    ],
    exit_code: 0,
    output: "fixture captured output",
    output_truncated: false,
    duration_ms: 412,
    sandboxed: false,
    manual: false,
    signature_forms: ["cms"],
    checks: [],
    details: {},
    error: null,
    started_at: "2026-11-27T08:00:01Z",
    finished_at: "2026-11-27T08:00:02Z",
    ...overrides,
  };
}

function detailFixture(run: RunOut, manifest: ManifestOut | null): RunDetailOut {
  return { ...run, manifest, attachment: null };
}

function page(items: RunOut[]): RunPage {
  return { items, total: items.length, limit: 50, offset: 0 };
}

function runSetFixture(overrides: Partial<RunSetOut> = {}): RunSetOut {
  return {
    id: 3,
    name: "Fixture run set",
    is_demo: false,
    created_at: "2026-11-27T07:00:00Z",
    plan: {
      sources: [{ signature_form: "cms", container_id: 12, digest: "ab".repeat(32) }],
      profiles: [{ hash_algorithm: "sha256", signature_form: "cms" }],
      mutations: ["M1", "M12"],
      verifiers: [{ key: "reference", version: "1.0.0", mode: "automated", in_service: true }],
      skipped: [],
    },
    run_count: 2,
    status_counts: { finished: 2 },
    ...overrides,
  };
}

const RUNS = "GET /api/runs?limit=50&offset=0";
const RUN_SETS = "GET /api/run-sets?limit=200&offset=0";
const noRunSets = { items: [], total: 0, limit: 200, offset: 0 };

let fetchMock: ReturnType<typeof routeFetch>;

function serve(routes: Record<string, unknown>) {
  fetchMock = routeFetch({ "GET /api/me": signedInMe, [RUN_SETS]: noRunSets, ...routes });
  vi.stubGlobal("fetch", fetchMock);
}

function calls(method: string, path: string) {
  return fetchMock.mock.calls.filter(
    ([input, init]) =>
      (init?.method ?? "GET").toUpperCase() === method && requestPath(input) === path,
  );
}

function renderRuns(path = "/runs") {
  return renderWithProviders(
    <HashAlgorithmProvider>
      <RunsPage />
    </HashAlgorithmProvider>,
    { path },
  );
}

beforeEach(() => {
  document.cookie = "coverage_csrf=test-csrf-token; path=/";
});

afterEach(() => {
  vi.unstubAllGlobals();
  document.cookie = "coverage_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/";
});

describe("RunsPage", () => {
  it("says what belongs on an empty page and offers Run mutation", async () => {
    serve({ [RUNS]: page([]) });
    renderRuns();
    expect(await screen.findByText("No runs yet.")).toBeDefined();
    expect(screen.getByText("Run a mutation to see results here.")).toBeDefined();
    expect(screen.getByRole("link", { name: "Run mutation" }).getAttribute("href")).toBe(
      "/mutations",
    );
  });

  it("shows a visitor what a run is, without filters and without asking for runs", async () => {
    serve({ "GET /api/me": signedOutMe });
    renderRuns();
    const section = await screen.findByRole("region", { name: "Sign in to see your runs." });
    expect(within(section).getByText(/one verifier executed once/)).toBeDefined();
    expect(within(section).getByText(/open each manifest/)).toBeDefined();
    expect(within(section).getByRole("link", { name: "Sign in" }).getAttribute("href")).toBe(
      "/sign-in?next=%2Fruns",
    );
    expect(
      within(section).getByRole("link", { name: "Open the demonstration" }).getAttribute("href"),
    ).toBe("/");
    expect(screen.queryByRole("group", { name: "Filters" })).toBeNull();
    expect(fetchMock.mock.calls.map(([input]) => requestPath(input))).toEqual(["/api/me"]);
  });

  it("shows the same state when the session expires while the page is open", async () => {
    serve({ [RUNS]: signedOut, [RUN_SETS]: signedOut });
    renderRuns();
    const section = await screen.findByRole("region", { name: "Sign in to see your runs." });
    expect(within(section).getByRole("link", { name: "Sign in" }).getAttribute("href")).toBe(
      "/sign-in?next=%2Fruns",
    );
    expect(screen.queryByRole("group", { name: "Filters" })).toBeNull();
  });

  it("lists runs with their words, baseline verdicts and flags", async () => {
    serve({
      [RUNS]: page([
        runFixture({
          id: 45,
          status: "queued",
          sandboxed: null,
          result: null,
          finished_at: null,
          run_set_id: 3,
        }),
        runFixture({
          id: 44,
          verifier: AFF4_FORENSIC,
          result: "not_supported",
          imported: true,
          capability_confirmed: false,
          finished_at: "2026-11-27T08:04:00Z",
        }),
        runFixture({
          id: 43,
          verifier: FACTUM,
          result: "missed",
          manual: true,
          capability_confirmed: false,
          finished_at: "2026-11-27T08:03:00Z",
        }),
        runFixture({ id: 42, catalog_id: "M12", result: null, baseline_verdict: "valid" }),
        runFixture(),
      ]),
      [RUN_SETS]: { ...noRunSets, items: [runSetFixture({ status_counts: { queued: 1 } })] },
      "POST /api/run-sets/3/process": {
        batch: {
          executed: 1,
          deferred_busy: 0,
          skipped: 0,
          recovered: 0,
          failed_after_cut_off: 0,
          stopped_by_budget: false,
          duration_ms: 412,
          queued_remaining: 0,
        },
        run_set: runSetFixture({ status_counts: { finished: 3 } }),
      },
    });
    renderRuns();

    const table = await screen.findByRole("table", { name: "Runs" });
    const rows = within(table).getAllByRole("row");
    expect(rows).toHaveLength(6);
    expect(rows[1]?.textContent).toContain("Queued");
    // No manifest yet, so nothing is said about a sandbox.
    expect(rows[1]?.textContent).not.toContain("sandboxed");
    expect(rows[2]?.textContent).toContain("Not supported");
    expect(rows[2]?.textContent).toContain("Imported");
    expect(rows[2]?.textContent).toContain("Capability unconfirmed");
    expect(rows[3]?.textContent).toContain("Missed");
    expect(rows[3]?.textContent).toContain("Manually recorded");
    expect(rows[4]?.textContent).toContain("Valid");
    expect(rows[5]?.textContent).toContain("Detected");
    expect(rows[5]?.textContent).toContain("2026-11-27 08:00:02 UTC");
    // ADR 0006: runs execute in the api process and record "not sandboxed".
    expect(rows[5]?.textContent).toContain("Not sandboxed");

    // Flags are part of the accessible names, not only visible words.
    expect(
      screen.getByRole("button", {
        name: "Details for run 43, M1 on factum-rs 2.6.0, manually recorded, capability unconfirmed",
      }),
    ).toBeDefined();
    const strip = screen.getByRole("list", { name: "Finished runs in time order" });
    const marks = within(strip).getAllByRole("img");
    // The baseline run is drawn with its verdict, in time order with the others.
    expect(marks.map((mark) => mark.getAttribute("aria-label"))).toEqual([
      "Run 42, M12 on Reference verifier 1.0.0: Valid (baseline verdict), 2026-11-27 08:00:02 UTC",
      "Run 41, M1 on Reference verifier 1.0.0: Detected, 2026-11-27 08:00:02 UTC",
      "Run 43, M1 on factum-rs 2.6.0, manually recorded, capability unconfirmed: Missed, 2026-11-27 08:03:00 UTC",
      "Run 44, M1 on aff4-forensic 0.1.2, imported, capability unconfirmed: Not supported, 2026-11-27 08:04:00 UTC",
    ]);

    // A queued run in a run set: the page processes that run set (ADR 0006).
    await waitFor(() => {
      expect(calls("POST", "/api/run-sets/3/process")).toHaveLength(1);
    });
    expect(
      screen.getByText("1 run is queued or running. This page looks again every 5.0 s."),
    ).toBeDefined();
  });

  it("filters by result and keeps the hash algorithm in the URL", async () => {
    serve({
      [RUNS]: page([runFixture()]),
      "GET /api/runs?result=missed&limit=50&offset=0": page([]),
    });
    const { router } = renderRuns();
    await screen.findByRole("table", { name: "Runs" });

    fireEvent.change(screen.getByLabelText("Result"), { target: { value: "missed" } });
    expect(await screen.findByText("No runs match these filters.")).toBeDefined();
    expect(router.state.location.search).toContain("result=missed");
    expect(router.state.location.search).toContain("hash=sha256");

    const [clear] = screen.getAllByRole("button", { name: "Clear filters" });
    if (clear === undefined) throw new Error("no Clear filters button");
    fireEvent.click(clear);
    await screen.findByRole("table", { name: "Runs" });
    expect(router.state.location.search).toBe("?hash=sha256");
  });

  it("filters baseline runs by their verdict instead of a result", async () => {
    serve({
      [RUNS]: page([runFixture()]),
      "GET /api/runs?result=missed&limit=50&offset=0": page([]),
      "GET /api/runs?baseline_verdict=invalid&limit=50&offset=0": page([
        runFixture({ id: 42, catalog_id: "M12", result: null, baseline_verdict: "invalid" }),
      ]),
    });
    const { router } = renderRuns();
    await screen.findByRole("table", { name: "Runs" });

    fireEvent.change(screen.getByLabelText("Result"), { target: { value: "missed" } });
    expect(await screen.findByText("No runs match these filters.")).toBeDefined();
    // A run has a result or a baseline verdict, never both: choosing one clears the other.
    fireEvent.change(screen.getByLabelText("Baseline verdict"), { target: { value: "invalid" } });
    const table = await screen.findByRole("table", { name: "Runs" });
    expect(within(table).getAllByRole("row")[1]?.textContent).toContain("Invalid");
    expect(router.state.location.search).toContain("baseline=invalid");
    expect(router.state.location.search).not.toContain("result=");
    expect(screen.getByLabelText<HTMLSelectElement>("Result").value).toBe("");
    expect(calls("GET", "/api/runs?baseline_verdict=invalid&limit=50&offset=0")).toHaveLength(1);
  });

  it("processes queued runs outside run sets while the page is open (ADR 0006)", async () => {
    let listed = 0;
    serve({
      // The second read follows the batch that finished the run.
      [RUNS]: () => {
        listed += 1;
        return json(
          page([
            listed === 1
              ? runFixture({
                  id: 46,
                  status: "queued",
                  sandboxed: null,
                  result: null,
                  finished_at: null,
                })
              : runFixture({ id: 46 }),
          ]),
        );
      },
      "POST /api/runs/process": {
        busy: false,
        batch: {
          executed: 1,
          deferred_busy: 0,
          skipped: 0,
          recovered: 0,
          failed_after_cut_off: 0,
          stopped_by_budget: false,
          duration_ms: 412,
          queued_remaining: 0,
        },
      },
    });
    renderRuns();

    await waitFor(() => {
      expect(calls("POST", "/api/runs/process")).toHaveLength(1);
    });
    const [, init] = calls("POST", "/api/runs/process")[0] ?? [];
    expect(new Headers(init?.headers).get("X-CSRF-Token")).toBe("test-csrf-token");
    // The batch moved the run, so the list is read again and shows its result.
    const table = await screen.findByRole("table", { name: "Runs" });
    await waitFor(() => {
      expect(within(table).getAllByRole("row")[1]?.textContent).toContain("Detected");
    });
    expect(calls("GET", "/api/runs?limit=50&offset=0").length).toBeGreaterThanOrEqual(2);
    // Nothing waits any more: the processing stops and its status line goes.
    expect(screen.queryByText(/queued runs outside run sets/)).toBeNull();
  });

  it("reads the filters from a link", async () => {
    serve({ "GET /api/runs?mutation=M3&run_set_id=3&mutation_id=21&limit=50&offset=0": page([]) });
    renderRuns("/runs?mutation=M3&run_set=3&mutation_id=21&result=bogus");
    expect(await screen.findByText("No runs match these filters.")).toBeDefined();
    expect(screen.getByText(/Showing the runs of mutation/).textContent).toContain("21");
  });

  it("expands a run into its manifest and re-runs it", async () => {
    const run = runFixture();
    serve({
      [RUNS]: page([run]),
      "GET /api/runs/41": detailFixture(run, manifestFixture()),
      "POST /api/runs/41/rerun": () =>
        json(runFixture({ id: 50, status: "queued", result: null, finished_at: null }), 201),
    });
    renderRuns();
    fireEvent.click(
      await screen.findByRole("button", {
        name: "Details for run 41, M1 on Reference verifier 1.0.0",
      }),
    );

    expect(
      await screen.findByText("AFF4-L Standard v1.0-ALPHA, Revision 1, September 2026"),
    ).toBeDefined();
    expect(screen.getByText(/^abab abab abab/).textContent).toBe(
      "abab abab abab abab abab abab abab abab abab abab abab abab abab abab abab abab",
    );
    expect(screen.getByText("412 ms")).toBeDefined();
    expect(screen.getByText("1.8 s")).toBeDefined();
    expect(screen.getByText("OpenSSL 3.0.18 fixture")).toBeDefined();
    expect(screen.getByText("2026-11-27 08:00:01 UTC")).toBeDefined();
    expect(screen.getByText("openssl cms -verify -binary -inform PEM")).toBeDefined();
    expect(screen.getAllByText("No, not sandboxed")).toHaveLength(2);
    expect(screen.getByText(/Output truncated at 64 KB/)).toBeDefined();
    // The row and the detail both say it, in words.
    expect(screen.getAllByRole("list", { name: "Flags" }).map((list) => list.textContent)).toEqual([
      "Not sandboxed",
      "Not sandboxed",
    ]);

    fireEvent.click(screen.getByRole("button", { name: "Re-run" }));
    expect(await screen.findByText("Re-run started: run 50 is queued.")).toBeDefined();
    expect(calls("POST", "/api/runs/41/rerun")).toHaveLength(1);
  });

  it("names the failed step and exit code of a run that ended in Error, and offers Re-run", async () => {
    const run = runFixture({ result: "error" });
    serve({
      [RUNS]: page([run]),
      "GET /api/runs/41": detailFixture(
        run,
        manifestFixture({
          result: "error",
          verdict: "error",
          exit_code: 2,
          error: "Fixture: the verifier output could not be read.",
          commands: [
            {
              argv: ["/usr/bin/openssl", "cms", "-verify"],
              exit_code: 2,
              output: "fixture error output",
              output_truncated: false,
              duration_ms: 30,
              timed_out: false,
              sandboxed: false,
            },
          ],
        }),
      ),
      "POST /api/runs/41/rerun": () =>
        json(runFixture({ id: 51, status: "queued", result: null, finished_at: null }), 201),
    });
    renderRuns();
    fireEvent.click(await screen.findByRole("button", { name: /^Details for run 41/ }));

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("Command openssl cms failed with exit code 2.");
    expect(alert.textContent).toContain("Fixture: the verifier output could not be read.");
    fireEvent.click(within(alert).getByRole("button", { name: "Re-run" }));
    expect(await screen.findByText("Re-run started: run 51 is queued.")).toBeDefined();
  });

  it("shows the import section of a run set with runs awaiting import", async () => {
    serve({
      "GET /api/runs?run_set_id=3&limit=50&offset=0": page([
        runFixture({
          id: 60,
          run_set_id: 3,
          verifier: AFF4_FORENSIC,
          status: "awaiting_import",
          result: null,
          finished_at: null,
        }),
      ]),
      [RUN_SETS]: {
        ...noRunSets,
        items: [runSetFixture({ status_counts: { awaiting_import: 1 } })],
      },
    });
    renderRuns("/runs?run_set=3");
    expect(
      await screen.findByRole("heading", { name: "Import manifests for Fixture run set" }),
    ).toBeDefined();
    expect(screen.getByText(/1 run of this run set waits for a manifest/)).toBeDefined();
    expect(
      screen.getByText(
        "uv run coverage-lab execute-plan plan.json sources --output manifests.json",
      ),
    ).toBeDefined();
    expect((await screen.findByRole("table", { name: "Runs" })).textContent).toContain(
      "Awaiting import",
    );
  });

  it("offers the import of every run set with runs awaiting import", async () => {
    serve({
      [RUNS]: page([runFixture()]),
      [RUN_SETS]: {
        ...noRunSets,
        items: [runSetFixture({ status_counts: { awaiting_import: 2 } })],
      },
      "GET /api/runs?run_set_id=3&limit=50&offset=0": page([]),
    });
    const { router } = renderRuns();
    const open = await screen.findByRole("button", { name: "Import into Fixture run set (2)" });
    await act(async () => {
      fireEvent.click(open);
      await Promise.resolve();
    });
    expect(router.state.location.search).toContain("run_set=3");
    expect(
      await screen.findByRole("heading", { name: "Import manifests for Fixture run set" }),
    ).toBeDefined();
  });
});

describe("RunsPage, opened from a coverage matrix cell", () => {
  const scrollIntoView = vi.fn();

  beforeEach(() => {
    // jsdom does not lay out pages, so it has no scrollIntoView.
    Object.defineProperty(Element.prototype, "scrollIntoView", {
      configurable: true,
      value: scrollIntoView,
    });
  });

  afterEach(() => {
    Reflect.deleteProperty(Element.prototype, "scrollIntoView");
    scrollIntoView.mockClear();
  });

  it("expands the linked run, scrolls to it and moves the focus there", async () => {
    const run = runFixture();
    serve({
      "GET /api/runs?verifier=reference&mutation=M1&run_set_id=3&limit=50&offset=0": page([
        runFixture({ id: 42, catalog_id: "M1", run_set_id: 3 }),
        { ...run, run_set_id: 3 },
      ]),
      "GET /api/runs/41": detailFixture({ ...run, run_set_id: 3 }, manifestFixture({})),
    });
    const { router } = renderRuns("/runs?run_set=3&mutation=M1&verifier=reference&run=41");

    const disclosure = await screen.findByRole("button", {
      name: "Details for run 41, M1 on Reference verifier 1.0.0",
    });
    await waitFor(() => {
      expect(disclosure.getAttribute("aria-expanded")).toBe("true");
    });
    expect(document.activeElement).toBe(disclosure);
    expect(scrollIntoView).toHaveBeenCalledTimes(1);
    expect(
      await screen.findByText("AFF4-L Standard v1.0-ALPHA, Revision 1, September 2026"),
    ).toBeDefined();
    expect(
      screen
        .getByRole("button", { name: "Details for run 42, M1 on Reference verifier 1.0.0" })
        .getAttribute("aria-expanded"),
    ).toBe("false");

    // Other filters show another list: the link's run is dropped from the URL.
    fireEvent.change(screen.getByLabelText("Result"), { target: { value: "missed" } });
    await waitFor(() => {
      expect(router.state.location.search).not.toContain("run=41");
    });
    expect(router.state.location.search).toContain("run_set=3");
  });

  it("loads later pages until the linked run is found", async () => {
    const newer = Array.from({ length: 50 }, (_, index) => runFixture({ id: 100 - index }));
    serve({
      [RUNS]: { items: newer, total: 51, limit: 50, offset: 0 },
      "GET /api/runs?limit=50&offset=50": {
        items: [runFixture()],
        total: 51,
        limit: 50,
        offset: 50,
      },
      "GET /api/runs/41": detailFixture(runFixture(), manifestFixture({})),
    });
    renderRuns("/runs?run=41");
    const disclosure = await screen.findByRole("button", {
      name: "Details for run 41, M1 on Reference verifier 1.0.0",
    });
    await waitFor(() => {
      expect(disclosure.getAttribute("aria-expanded")).toBe("true");
    });
    expect(calls("GET", "/api/runs?limit=50&offset=50")).toHaveLength(1);
  });

  it("says when the linked run is not in the list", async () => {
    serve({ [RUNS]: page([runFixture({ id: 42 })]) });
    renderRuns("/runs?run=41");
    expect(
      await screen.findByText("Run 41 is not among these runs. Clear the filters to look for it."),
    ).toBeDefined();
    expect(scrollIntoView).not.toHaveBeenCalled();
  });
});
