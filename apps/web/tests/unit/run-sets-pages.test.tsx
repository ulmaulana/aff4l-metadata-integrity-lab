import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import type { ReactElement } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { MeOut } from "../../src/api/account";
import type {
  CatalogOut,
  ContainerPage,
  DemoRunSetOut,
  RunDetailOut,
  RunOut,
  RunSetOut,
  SharedRunSetOut,
  VerifiersOut,
} from "../../src/api/run-sets";
import type { MatrixOut } from "../../src/api/types";
import { HashAlgorithmProvider } from "../../src/app/hash-algorithm";
import { CoverageIndexPage, CoverageMatrixPage } from "../../src/pages/CoveragePages";
import { HomePage } from "../../src/pages/HomePage";
import { SharePage } from "../../src/pages/SharePage";
import { routeFetch } from "./api-fixtures";
import { containerFixture, json, renderWithProviders, requestPath } from "./render-with-providers";

// Fixtures in the API's shapes. They are not research results, digests or verifier output.
const TOKEN = "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789-_";
const PROFILE = { hash_algorithm: "sha256", signature_form: "cms" } as const;
const MATRIX_QUERY = "hash_algorithm=sha256&signature_form=cms";

const signedInMe: MeOut = {
  signed_in: true,
  user: {
    id: 1,
    username: "ada",
    display_name: "Ada Examiner",
    is_admin: false,
    suspended: false,
    created_at: "2026-11-01T08:00:00Z",
  },
};
const signedOutMe: MeOut = { signed_in: false, user: null };

function runSetFixture(overrides: Partial<RunSetOut> = {}): RunSetOut {
  return {
    id: 3,
    name: "Fixture pair",
    is_demo: false,
    created_at: "2026-11-27T08:00:00Z",
    plan: {
      sources: [{ signature_form: "cms", container_id: 12, digest: "ab".repeat(32) }],
      profiles: [PROFILE],
      mutations: ["M1", "M3", "M12"],
      verifiers: [{ key: "reference", version: "1.0.0", mode: "automated", in_service: true }],
      skipped: [
        { profile: PROFILE, mutation: "M3", reason: "the fixture source has no secondary store" },
      ],
    },
    run_count: 2,
    status_counts: { finished: 2 },
    ...overrides,
  };
}

const matrixFixture: MatrixOut = {
  run_set_id: 3,
  profile: PROFILE,
  source_digest: "ab".repeat(32),
  rows: ["M1", "M12"],
  columns: [{ key: "reference", display_name: "Reference verifier", version: "1.0.0" }],
  cells: [
    {
      mutation: "M1",
      verifier: "reference",
      status: "finished",
      source_digest: "ab".repeat(32),
      imported: false,
      run_id: 31,
      result: "detected",
      baseline_verdict: null,
      manual: false,
      capability_confirmed: true,
      finished_at: "2026-11-27T08:01:00Z",
    },
    {
      mutation: "M12",
      verifier: "reference",
      status: "finished",
      source_digest: "ab".repeat(32),
      imported: false,
      run_id: 32,
      result: null,
      baseline_verdict: "valid",
      manual: false,
      capability_confirmed: true,
      finished_at: "2026-11-27T08:01:00Z",
    },
  ],
  column_summaries: [
    {
      verifier: "reference",
      baseline_verdict: "valid",
      counts: true,
      detected: 1,
      missed: 0,
      errors: 0,
      not_supported: 0,
      supported: 1,
    },
  ],
  row_summaries: [{ mutation: "M1", detected: 1, supported: 1 }],
  detected_total: 1,
  supported_total: 1,
};

const catalogFixture: CatalogOut = {
  profile: PROFILE,
  entries: [
    {
      id: "M1",
      title: "Edit a value in primary metadata",
      elements: ["information.turtle"],
      edits_value: true,
      baseline: false,
      covering: ["primary_hash.sha256"],
    },
    {
      id: "M12",
      title: "No change (baseline)",
      elements: [],
      edits_value: false,
      baseline: true,
      covering: [],
    },
  ],
};

const runDetailFixture: RunDetailOut = {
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
  profile: PROFILE,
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
  manifest: null,
  attachment: null,
};

const verifiersFixture: VerifiersOut = {
  verifiers: [
    {
      key: "reference",
      display_name: "Reference verifier",
      version: "1.0.0",
      mode: "automated",
      runs_in_service: true,
      capability_confirmed: true,
      capability_source: "coverage_core",
      protections: { "primary_hash.sha256": "supported" },
    },
    {
      key: "gemino",
      display_name: "Gemino",
      version: "2.11.0",
      mode: "manual",
      runs_in_service: false,
      capability_confirmed: false,
      capability_source: "docs/verifiers/gemino-2.11.0.md",
      protections: { "primary_hash.sha256": "unknown" },
    },
  ],
};

function render(ui: ReactElement, path: string, routePath = "*") {
  return renderWithProviders(<HashAlgorithmProvider>{ui}</HashAlgorithmProvider>, {
    path,
    routePath,
  });
}

let fetchMock: ReturnType<typeof routeFetch>;

function answer(routes: Record<string, unknown>) {
  fetchMock = routeFetch({
    [`GET /api/catalog?${MATRIX_QUERY}`]: catalogFixture,
    ...routes,
  });
  vi.stubGlobal("fetch", fetchMock);
}

function calls(): string[] {
  return fetchMock.mock.calls.map(
    ([input, init]) => `${(init?.method ?? "GET").toUpperCase()} ${requestPath(input)}`,
  );
}

function bodyOf(key: string): unknown {
  const call = fetchMock.mock.calls.find(
    ([input, init]) => `${(init?.method ?? "GET").toUpperCase()} ${requestPath(input)}` === key,
  );
  return typeof call?.[1]?.body === "string" ? (JSON.parse(call[1].body) as unknown) : undefined;
}

beforeEach(() => {
  document.cookie = "coverage_csrf=test-csrf";
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("CoverageMatrixPage", () => {
  const owner = (runSet: RunSetOut, extra: Record<string, unknown> = {}) => ({
    "GET /api/me": signedInMe,
    "GET /api/run-sets/3": runSet,
    [`GET /api/run-sets/3/matrix?${MATRIX_QUERY}`]: matrixFixture,
    "GET /api/run-sets/3/share-links": { links: [] },
    ...extra,
  });

  it("renders the server's matrix and links each cell to its runs", async () => {
    answer(owner(runSetFixture()));
    render(<CoverageMatrixPage />, "/coverage/3", "/coverage/:runSetId");

    const cell = await screen.findByRole("link", {
      name: "M1 × Reference verifier 1.0.0: Detected",
    });
    expect(cell.getAttribute("href")).toBe(
      "/runs?hash=sha256&run_set=3&mutation=M1&verifier=reference&run=31",
    );
    expect(screen.getByText("01 / 01")).toBeDefined();
    expect(
      screen.getByRole("link", { name: "M12 × Reference verifier 1.0.0: Valid" }),
    ).toBeDefined();
    expect(screen.getByText(/the fixture source has no secondary store/)).toBeDefined();
    expect(
      screen.getByText(/Fixture pair · SHA-256 · Detached CMS$/, { selector: "p" }),
    ).toBeDefined();
    // Nothing waits in the queue, so the page does not process it.
    expect(calls()).not.toContain("POST /api/run-sets/3/process");
  });

  it("processes the queue while runs wait and refreshes the matrix", async () => {
    const finished = runSetFixture({ run_count: 3, status_counts: { finished: 3 } });
    answer(
      owner(runSetFixture({ run_count: 3, status_counts: { finished: 2, queued: 1 } }), {
        "POST /api/run-sets/3/process": {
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
          run_set: finished,
        },
      }),
    );
    render(<CoverageMatrixPage />, "/coverage/3", "/coverage/:runSetId");

    expect(
      await screen.findByText("Every automated run that executes in the service has finished."),
    ).toBeDefined();
    expect(screen.getByText("3 runs: 3 finished")).toBeDefined();
    await waitFor(() => {
      expect(
        calls().filter((call) => call === `GET /api/run-sets/3/matrix?${MATRIX_QUERY}`).length,
      ).toBeGreaterThanOrEqual(2);
    });
    expect(calls().filter((call) => call === "POST /api/run-sets/3/process")).toHaveLength(1);
  });

  it("keeps processing without a failure while another batch of the run set runs", async () => {
    const waiting = runSetFixture({ run_count: 3, status_counts: { finished: 2, queued: 1 } });
    answer(
      owner(waiting, {
        // 202: another tab runs this run set's batch; nothing was started here.
        "POST /api/run-sets/3/process": () =>
          json(
            {
              busy: true,
              batch: {
                executed: 0,
                deferred_busy: 0,
                skipped: 0,
                recovered: 0,
                failed_after_cut_off: 0,
                stopped_by_budget: false,
                duration_ms: 0,
                queued_remaining: 0,
              },
              run_set: waiting,
            },
            202,
          ),
      }),
    );
    render(<CoverageMatrixPage />, "/coverage/3", "/coverage/:runSetId");

    expect(
      await screen.findByText(
        "Processing the queued runs. A batch of this run set is already running, for example in another tab; the page asks again shortly.",
      ),
    ).toBeDefined();
    expect(screen.getByText("3 runs: 2 finished · 1 queued")).toBeDefined();
    expect(screen.queryByText(/failed/)).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("says when the chosen profile is not in the plan and links to the planned ones", async () => {
    answer(owner(runSetFixture()));
    render(<CoverageMatrixPage />, "/coverage/3?hash=sha512", "/coverage/:runSetId");
    expect(
      await screen.findByText("This run set has no SHA-512 · Detached CMS profile."),
    ).toBeDefined();
    expect(
      screen.getByRole("link", { name: "Open SHA-256 · Detached CMS" }).getAttribute("href"),
    ).toBe("/coverage/3?hash=sha256&signature=cms");
    expect(calls().some((call) => call.includes("/matrix"))).toBe(false);
  });

  it("creates a share link, shows it once with its token in the fragment and copies it", async () => {
    answer(
      owner(runSetFixture(), {
        "POST /api/run-sets/3/share-links": () =>
          json(
            {
              id: 8,
              run_set_id: 3,
              allow_rerun: true,
              active: true,
              created_at: "2026-11-27T09:00:00Z",
              revoked_at: null,
              token: TOKEN,
            },
            201,
          ),
      }),
    );
    const writeText = vi.fn(() => Promise.resolve());
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    render(<CoverageMatrixPage />, "/coverage/3", "/coverage/:runSetId");

    expect(
      await screen.findByText(
        "No share links yet. Create one to let an examiner read this run set.",
      ),
    ).toBeDefined();
    fireEvent.click(screen.getByRole("checkbox", { name: "Allow re-run" }));
    fireEvent.click(screen.getByRole("button", { name: "Create share link" }));

    const field = await screen.findByLabelText<HTMLInputElement>("Share link");
    expect(field.value).toBe(`${window.location.origin}/share#${TOKEN}`);
    expect(bodyOf("POST /api/run-sets/3/share-links")).toEqual({ allow_rerun: true });
    fireEvent.click(screen.getByRole("button", { name: "Copy link" }));
    expect(await screen.findByText("Link copied.")).toBeDefined();
    expect(writeText).toHaveBeenCalledWith(`${window.location.origin}/share#${TOKEN}`);
  });

  it("revokes a share link", async () => {
    const link = {
      id: 8,
      run_set_id: 3,
      allow_rerun: false,
      active: true,
      created_at: "2026-11-27T09:00:00Z",
      revoked_at: null,
    };
    answer(
      owner(runSetFixture(), {
        "GET /api/run-sets/3/share-links": { links: [link] },
        "DELETE /api/run-sets/3/share-links/8": {
          ...link,
          active: false,
          revoked_at: "2026-11-27T10:00:00Z",
        },
      }),
    );
    render(<CoverageMatrixPage />, "/coverage/3", "/coverage/:runSetId");
    fireEvent.click(await screen.findByRole("button", { name: "Revoke link 8" }));
    await waitFor(() => {
      expect(calls()).toContain("DELETE /api/run-sets/3/share-links/8");
    });
  });

  it("asks a visitor to sign in and does not ask the API for the run set", async () => {
    answer({ "GET /api/me": signedOutMe });
    render(<CoverageMatrixPage />, "/coverage/3", "/coverage/:runSetId");
    expect(await screen.findByText("Sign in to open this run set.")).toBeDefined();
    expect(screen.getByRole("link", { name: "Sign in" }).getAttribute("href")).toBe(
      "/sign-in?next=%2Fcoverage%2F3",
    );
    expect(calls()).toEqual(["GET /api/me"]);
  });

  it("names an unknown run set", async () => {
    answer({ "GET /api/me": signedInMe });
    render(<CoverageMatrixPage />, "/coverage/99", "/coverage/:runSetId");
    expect(await screen.findByText("No run set at this address.")).toBeDefined();
  });
});

describe("CoverageIndexPage", () => {
  const signed: ContainerPage = {
    items: [
      containerFixture({
        id: 12,
        display_name: "reference-cms.aff4l",
        origin: "built",
        signature_form: "cms",
      }),
      containerFixture({
        id: 13,
        display_name: "mutated.aff4l",
        origin: "mutated",
        signature_form: "cms",
      }),
    ],
    total: 2,
    limit: 200,
    offset: 0,
  };

  function index(extra: Record<string, unknown> = {}) {
    answer({
      "GET /api/me": signedInMe,
      "GET /api/run-sets?limit=50&offset=0": {
        items: [runSetFixture()],
        total: 1,
        limit: 50,
        offset: 0,
      },
      "GET /api/containers?limit=200&offset=0": signed,
      "GET /api/verifiers": verifiersFixture,
      ...extra,
    });
  }

  it("lists the run sets and checks the form before sending it", async () => {
    index();
    render(<CoverageIndexPage />, "/coverage");
    const link = await screen.findByRole("link", { name: "Fixture pair" });
    expect(link.getAttribute("href")).toBe("/coverage/3?hash=sha256");

    await screen.findByRole("checkbox", { name: /Reference verifier 1\.0\.0/ });
    fireEvent.click(screen.getByRole("button", { name: "Create run set" }));
    const alert = screen.getByRole("alert");
    expect(alert.textContent).toContain("Name the run set.");
    expect(alert.textContent).toContain("Choose at least one source container.");
    expect(calls()).not.toContain("POST /api/run-sets");
    // Mutated containers are not offered as sources.
    const select = screen.getByLabelText("Detached CMS source");
    expect(
      within(select)
        .getAllByRole("option")
        .map((option) => option.textContent),
    ).toEqual(["None", expect.stringContaining("reference-cms.aff4l (container 12, built")]);
  });

  it("sends the chosen plan, shows the API's validation messages and opens the new run set", async () => {
    let attempt = 0;
    index({
      "POST /api/run-sets": () => {
        attempt += 1;
        return attempt === 1
          ? json(
              {
                error: {
                  code: "invalid_request",
                  message: "Request check failed: a field is missing or invalid.",
                  details: [
                    {
                      location: ["body", "name"],
                      message: "String should have at most 120 characters",
                    },
                  ],
                },
              },
              422,
            )
          : json(runSetFixture({ id: 9 }), 201);
      },
    });
    const { router } = render(<CoverageIndexPage />, "/coverage");
    await screen.findByRole("checkbox", { name: /Reference verifier 1\.0\.0/ });

    fireEvent.change(screen.getByLabelText("Run set name"), { target: { value: "Pair A" } });
    fireEvent.change(screen.getByLabelText("Detached CMS source"), { target: { value: "12" } });
    fireEvent.click(screen.getByRole("checkbox", { name: "SHA-512 · Detached CMS" }));
    fireEvent.click(screen.getByRole("checkbox", { name: /^M11/ }));
    fireEvent.click(screen.getByRole("button", { name: "Create run set" }));

    const problem = await screen.findByText(/Creating the run set failed\./);
    expect(problem.textContent).toContain("Request check failed: a field is missing or invalid.");
    expect(screen.getByText("name")).toBeDefined();
    expect(bodyOf("POST /api/run-sets")).toEqual({
      name: "Pair A",
      sources: [{ signature_form: "cms", container_id: 12 }],
      profiles: [PROFILE],
      mutations: ["M1", "M2", "M3", "M4", "M5", "M6", "M7", "M8", "M9", "M10", "M12"],
      verifiers: ["reference"],
    });

    fireEvent.click(screen.getByRole("button", { name: "Create run set" }));
    await waitFor(() => {
      expect(router.state.location.pathname).toBe("/coverage/9");
    });
  });

  it("asks a visitor to sign in", async () => {
    answer({ "GET /api/me": signedOutMe });
    render(<CoverageIndexPage />, "/coverage");
    expect(await screen.findByText("Sign in to see your run sets.")).toBeDefined();
  });
});

describe("SharePage", () => {
  const shared = (allowRerun: boolean): SharedRunSetOut => ({
    read_only: true,
    allow_rerun: allowRerun,
    run_set: runSetFixture(),
  });

  /** A run of the shared run set as the run list shows it. */
  function sharedRun(overrides: Partial<RunOut> = {}): RunOut {
    return {
      id: 31,
      run_set_id: 3,
      mutation_id: 5,
      catalog_id: "M1",
      verifier: runDetailFixture.verifier,
      profile: PROFILE,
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

  const runPage = (items: RunOut[]) => ({ items, total: items.length, limit: 50, offset: 0 });
  const SHARED_RUNS = "GET /api/shared/runs?limit=50&offset=0";
  // An examiner's re-run of run 31: listed with the runs, never a matrix cell.
  const examinerRerun = sharedRun({
    id: 40,
    requested_by_owner: false,
    rerun_of_id: 31,
    created_at: "2026-11-27T09:00:00Z",
    finished_at: "2026-11-27T09:00:03Z",
  });

  function share(allowRerun: boolean, me: MeOut, extra: Record<string, unknown> = {}) {
    answer({
      "GET /api/me": me,
      "GET /api/verifiers": verifiersFixture,
      "GET /api/shared/run-set": shared(allowRerun),
      [`GET /api/shared/matrix?${MATRIX_QUERY}`]: matrixFixture,
      "GET /api/shared/runs/31": runDetailFixture,
      [SHARED_RUNS]: runPage([sharedRun()]),
      ...extra,
    });
  }

  /** Every /api/shared request carries the token in X-Share-Token; no URL names it. */
  function expectTokenInHeaderOnly() {
    const sharedCalls = fetchMock.mock.calls.filter(([input]) =>
      requestPath(input).startsWith("/api/shared/"),
    );
    expect(sharedCalls.length).toBeGreaterThan(0);
    for (const [input] of fetchMock.mock.calls) {
      expect(requestPath(input)).not.toContain(TOKEN);
      expect(requestPath(input)).not.toContain("token=");
    }
    for (const [, init] of sharedCalls) {
      expect(new Headers(init?.headers).get("X-Share-Token")).toBe(TOKEN);
    }
  }

  it("shows the shared matrix read-only, keeps the token off the page and re-runs one run", async () => {
    share(true, signedInMe, {
      "POST /api/shared/runs/31/rerun": () =>
        json(sharedRun({ id: 40, status: "queued", result: null, requested_by_owner: false }), 201),
    });
    const { router } = render(<SharePage />, `/share#${TOKEN}`);

    const cell = await screen.findByRole("link", {
      name: "M1 × Reference verifier 1.0.0: Detected",
    });
    expect(
      screen.getByText(/Fixture pair · SHA-256 · Detached CMS$/, { selector: "p" }),
    ).toBeDefined();
    expect(screen.getByText(/^Read-only\./)).toBeDefined();
    fireEvent.click(cell);

    expect(await screen.findByRole("heading", { level: 2, name: "Run 31" })).toBeDefined();
    expect(router.state.location.hash).toBe(`#${TOKEN}`);
    expect(new URLSearchParams(router.state.location.search).get("run")).toBe("31");
    fireEvent.click(await screen.findByRole("button", { name: "Re-run" }));
    expect(await screen.findByText(/Re-run queued as run 40\./)).toBeDefined();
    expect(screen.getByText(/it is listed under Runs, next to run 31/)).toBeDefined();
    // Each run can be re-run once per link: the page offers no second Re-run.
    expect(screen.queryByRole("button", { name: "Re-run" })).toBeNull();
    // The re-run appears in the run list, not in the matrix.
    await waitFor(() => {
      expect(calls().filter((call) => call === SHARED_RUNS).length).toBeGreaterThanOrEqual(2);
    });

    expect(document.body.textContent).not.toContain(TOKEN);
    expectTokenInHeaderOnly();
  });

  it("lists examiners' re-runs under Runs and offers no Re-run of a re-run", async () => {
    share(true, signedInMe, {
      [SHARED_RUNS]: runPage([examinerRerun, sharedRun()]),
      "GET /api/shared/runs/40": { ...runDetailFixture, ...examinerRerun },
    });
    render(<SharePage />, `/share#${TOKEN}`);

    const table = await screen.findByRole("table", { name: "Runs of the shared run set" });
    const rows = within(table).getAllByRole("row");
    expect(rows).toHaveLength(3);
    expect(rows[1]?.textContent).toContain("Requested through a share link");
    expect(rows[2]?.textContent).not.toContain("Requested through a share link");
    // The matrix keeps the owner's run 31 in its cell.
    expect(
      screen
        .getByRole("link", { name: "M1 × Reference verifier 1.0.0: Detected" })
        .getAttribute("href"),
    ).toBe("/share?hash=sha256&run=31#" + TOKEN);

    fireEvent.click(
      screen.getByRole("button", {
        name: "Details for run 40, M1 on Reference verifier 1.0.0, requested through a share link",
      }),
    );
    expect(
      await screen.findByText(/This run is a re-run requested through a share link\./),
    ).toBeDefined();
    expect(screen.getByRole("link", { name: "run 31" }).getAttribute("href")).toBe(
      `/share?hash=sha256&run=31#${TOKEN}`,
    );
    expect(screen.queryByRole("button", { name: "Re-run" })).toBeNull();
    expect(document.body.textContent).not.toContain(TOKEN);
    expectTokenInHeaderOnly();
  });

  it("filters the shared runs by baseline verdict", async () => {
    share(false, signedOutMe, {
      "GET /api/shared/runs?baseline_verdict=valid&limit=50&offset=0": runPage([
        sharedRun({ id: 32, catalog_id: "M12", result: null, baseline_verdict: "valid" }),
      ]),
    });
    render(<SharePage />, `/share#${TOKEN}`);
    await screen.findByRole("table", { name: "Runs of the shared run set" });
    // A shared run set has no run set filter.
    expect(screen.queryByLabelText("Run set")).toBeNull();
    fireEvent.change(screen.getByLabelText("Baseline verdict"), { target: { value: "valid" } });
    await waitFor(() => {
      expect(calls()).toContain("GET /api/shared/runs?baseline_verdict=valid&limit=50&offset=0");
    });
    const table = await screen.findByRole("table", { name: "Runs of the shared run set" });
    await waitFor(() => {
      expect(within(table).getAllByRole("row")[1]?.textContent).toContain("Valid");
    });
    expectTokenInHeaderOnly();
  });

  it("offers no Re-run for runs of a verifier the service does not run", async () => {
    share(true, signedInMe, {
      "GET /api/shared/runs/31": {
        ...runDetailFixture,
        verifier: { key: "gemino", display_name: "Gemino", version: "2.11.0", mode: "manual" },
        manual: true,
      },
    });
    render(<SharePage />, `/share?run=31#${TOKEN}`);
    expect(
      await screen.findByText(
        "Runs of Gemino 2.11.0 are recorded by the owner, by hand or by import, so they cannot be re-run through a share link.",
      ),
    ).toBeDefined();
    expect(screen.queryByRole("button", { name: "Re-run" })).toBeNull();
  });

  it("says so when this link already re-ran the run and hides Re-run", async () => {
    share(true, signedInMe, {
      "POST /api/shared/runs/31/rerun": () =>
        json(
          {
            error: {
              code: "rerun_exists",
              message: "Re-run failed: this run was already re-run through this link.",
            },
          },
          409,
        ),
    });
    render(<SharePage />, `/share?run=31#${TOKEN}`);
    fireEvent.click(await screen.findByRole("button", { name: "Re-run" }));
    expect(
      await screen.findByText(/^This run was already re-run through this share link;/),
    ).toBeDefined();
    expect(screen.queryByRole("button", { name: "Re-run" })).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("names a re-run the API refuses in the page's words", async () => {
    share(true, signedInMe, {
      "POST /api/shared/runs/31/rerun": () =>
        json(
          {
            error: {
              code: "rerun_not_supported",
              message: "Re-run failed: runs of this verifier are recorded by the owner.",
            },
          },
          409,
        ),
    });
    render(<SharePage />, `/share?run=31#${TOKEN}`);
    fireEvent.click(await screen.findByRole("button", { name: "Re-run" }));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toBe(
      "Re-run failed. This run cannot be re-run through a share link. Only runs the owner requested, of a verifier the service runs itself, can be re-run; manual and imported runs and re-runs by examiners cannot.",
    );
    expect(alert.textContent).not.toContain(TOKEN);
  });

  it("downloads a manual run's evidence through the share link", async () => {
    const manualRun: RunDetailOut = {
      ...runDetailFixture,
      verifier: { key: "gemino", display_name: "Gemino", version: "2.11.0", mode: "manual" },
      manual: true,
      attachment: {
        sha256: "ef".repeat(32),
        size: 2048,
        content_type: "image/png",
        created_at: "2026-11-27T08:05:00Z",
      },
    };
    share(false, signedOutMe, {
      "GET /api/shared/runs/31": manualRun,
      "GET /api/shared/runs/31/attachment": {
        url: "/api/storage/local/fixture-download",
        file_name: "run-31-evidence.png",
      },
    });
    const clicks: string[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      clicks.push(`${this.download} ${this.href}`);
    });
    render(<SharePage />, `/share?run=31#${TOKEN}`);
    fireEvent.click(await screen.findByRole("button", { name: "Download screenshot or log" }));
    await waitFor(() => {
      expect(clicks).toEqual([
        `run-31-evidence.png ${window.location.origin}/api/storage/local/fixture-download`,
      ]);
    });
    // The examiner's download goes through /api/shared, never /api/runs.
    expect(calls()).toContain("GET /api/shared/runs/31/attachment");
    expect(calls().some((call) => call.includes("/api/runs/"))).toBe(false);
    expectTokenInHeaderOnly();
  });

  it("offers sign-in instead of Re-run to a visitor", async () => {
    share(true, signedOutMe);
    render(<SharePage />, `/share?run=31#${TOKEN}`);
    expect(await screen.findByRole("heading", { level: 2, name: "Run 31" })).toBeDefined();
    expect(await screen.findByRole("link", { name: "Sign in" })).toBeDefined();
    expect(screen.queryByRole("button", { name: "Re-run" })).toBeNull();
  });

  it("offers no Re-run when the link does not allow it", async () => {
    share(false, signedInMe);
    render(<SharePage />, `/share?run=31#${TOKEN}`);
    expect(
      await screen.findByText("This share link does not allow re-runs; the run set is read-only."),
    ).toBeDefined();
    expect(screen.queryByRole("button", { name: "Re-run" })).toBeNull();
  });

  it("names a revoked or unknown link", async () => {
    answer({
      "GET /api/me": signedOutMe,
      "GET /api/shared/run-set": () =>
        json(
          {
            error: {
              code: "share_link_invalid",
              message: "This share link does not exist or has been revoked.",
            },
          },
          404,
        ),
    });
    render(<SharePage />, `/share#${TOKEN}`);
    expect(
      await screen.findByText("This share link does not exist or has been revoked."),
    ).toBeDefined();
    expectTokenInHeaderOnly();
  });
});

describe("HomePage", () => {
  const demo: DemoRunSetOut = {
    demonstration: true,
    read_only: true,
    notice: "Demonstration data.",
    run_set: runSetFixture({ id: 1, name: "Demonstration run set", is_demo: true }),
  };

  it("shows the demonstration matrix without sign-in and opens a run below it", async () => {
    answer({
      "GET /api/me": signedOutMe,
      "GET /api/demo": demo,
      [`GET /api/demo/matrix?${MATRIX_QUERY}`]: matrixFixture,
      "GET /api/demo/runs/31": runDetailFixture,
    });
    render(<HomePage />, "/");
    expect(screen.getByRole("note").textContent).toContain("Demonstration data.");
    const cell = await screen.findByRole("link", {
      name: "M1 × Reference verifier 1.0.0: Detected",
    });
    expect(cell.getAttribute("href")).toBe("/?hash=sha256&run=31");
    fireEvent.click(cell);
    expect(await screen.findByRole("heading", { level: 2, name: "Run 31" })).toBeDefined();
    expect(screen.getByRole("button", { name: "Export CSV" })).toBeDefined();
  });

  it("says where to start: the five steps in order, each linking to its page", async () => {
    answer({
      "GET /api/me": signedOutMe,
      "GET /api/demo": demo,
      [`GET /api/demo/matrix?${MATRIX_QUERY}`]: matrixFixture,
    });
    render(<HomePage />, "/");
    const steps = screen.getByRole("region", { name: "How the lab works" });
    const items = within(within(steps).getByRole("list")).getAllByRole("listitem");
    expect(items).toHaveLength(5);
    const links = within(steps).getAllByRole("link");
    expect(links.map((link) => [link.textContent, link.getAttribute("href")])).toEqual([
      ["Containers", "/containers?hash=sha256"],
      ["Mutations", "/mutations?hash=sha256"],
      ["Runs", "/runs?hash=sha256"],
      ["Coverage", "/coverage?hash=sha256"],
      ["Diff", "/diff?hash=sha256"],
    ]);
    expect(items.map((item) => item.textContent.slice(0, 1))).toEqual(["1", "2", "3", "4", "5"]);
    expect(within(steps).getByText(/Apply a mutation: one controlled change/)).toBeDefined();
    // Above the demonstration notice and the matrix.
    const notice = screen.getByRole("note");
    expect(steps.compareDocumentPosition(notice) & Node.DOCUMENT_POSITION_FOLLOWING).toBe(
      Node.DOCUMENT_POSITION_FOLLOWING,
    );
    expect(notice.textContent).toContain("The matrix below is a read-only run set");
    await screen.findByRole("link", { name: "M1 × Reference verifier 1.0.0: Detected" });
  });

  it("puts the hash algorithm and the signature form in the header under visible labels", async () => {
    answer({
      "GET /api/me": signedOutMe,
      "GET /api/demo": demo,
      [`GET /api/demo/matrix?${MATRIX_QUERY}`]: matrixFixture,
    });
    render(<HomePage />, "/");
    const hash = await screen.findByRole("radiogroup", { name: "Hash algorithm" });
    const signature = screen.getByRole("radiogroup", { name: "Signature form" });
    for (const [group, label] of [
      [hash, "Hash algorithm"],
      [signature, "Signature form"],
    ] as const) {
      const visible = screen.getByText(label, { selector: "span" });
      expect(group.getAttribute("aria-labelledby")).toBe(visible.id);
      expect(visible.className).toContain("text-secondary");
    }
    await screen.findByRole("link", { name: "M1 × Reference verifier 1.0.0: Detected" });
  });

  it("says when the demonstration run set has not been prepared", async () => {
    answer({
      "GET /api/me": signedOutMe,
      "GET /api/demo": () =>
        json(
          {
            error: {
              code: "demo_unavailable",
              message: "The demonstration run set has not been prepared yet.",
            },
          },
          404,
        ),
    });
    render(<HomePage />, "/");
    expect(await screen.findByText("No demonstration runs yet.")).toBeDefined();
  });
});
