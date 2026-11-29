/**
 * One path per page of run sets, sharing, the home page, sign-in, account,
 * admin and the method. The api does not run under `vite preview`: every /api
 * call is answered with page.route (mockApi) with fixture data in the API's
 * shapes, never research results. Every call is answered with 2xx, because a
 * browser reports any 4xx or 5xx response as a console error.
 */
import { expect, test, type Page } from "@playwright/test";
import {
  expectFitsAt360,
  mockApi,
  openMenu,
  signIn,
  watchProblems,
  type MockAnswer,
} from "./helpers";

const PRODUCT = "AFF4-L Coverage Lab";
const TOKEN = "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789-_";
const PROFILE = { hash_algorithm: "sha256", signature_form: "cms" } as const;
const MATRIX_QUERY = "hash_algorithm=sha256&signature_form=cms";
const MIB = 1024 * 1024;

type Routes = Record<string, MockAnswer>;

const visitor = { signed_in: false, user: null };

function meAs(isAdmin: boolean) {
  return {
    signed_in: true,
    user: {
      id: 1,
      provider: "github",
      display_name: isAdmin ? "Owner" : "Ada Researcher",
      email: null,
      role: isAdmin ? "admin" : "user",
      is_admin: isAdmin,
      suspended: false,
      created_at: "2026-11-01T08:00:00Z",
    },
  };
}

function runSet(id: number, name: string, statusCounts: Record<string, number>, isDemo = false) {
  return {
    id,
    name,
    is_demo: isDemo,
    created_at: "2026-11-27T08:00:00Z",
    plan: {
      sources: [{ signature_form: "cms", container_id: 12, digest: "ab".repeat(32) }],
      profiles: [PROFILE],
      mutations: ["M1", "M12"],
      verifiers: [{ key: "reference", version: "1.0.0", mode: "automated", in_service: true }],
      skipped: [],
    },
    run_count: Object.values(statusCounts).reduce((sum, count) => sum + count, 0),
    status_counts: statusCounts,
  };
}

function matrix(runSetId: number) {
  const cell = {
    verifier: "reference",
    source_digest: "ab".repeat(32),
    imported: false,
    manual: false,
    capability_confirmed: true,
    finished_at: "2026-11-27T08:01:00Z",
  };
  return {
    run_set_id: runSetId,
    profile: PROFILE,
    source_digest: "ab".repeat(32),
    rows: ["M1", "M12"],
    columns: [{ key: "reference", display_name: "Reference verifier", version: "1.0.0" }],
    cells: [
      {
        ...cell,
        mutation: "M1",
        status: "finished",
        run_id: 31,
        result: "detected",
        baseline_verdict: null,
      },
      {
        ...cell,
        mutation: "M12",
        status: "finished",
        run_id: 32,
        result: null,
        baseline_verdict: "valid",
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
}

const catalog = {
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

const run31Row = {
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
};
const run31 = { ...run31Row, manifest: null, attachment: null };

const verifiers = {
  verifiers: [
    {
      key: "reference",
      display_name: "Reference verifier",
      version: "1.0.0",
      mode: "automated",
      runs_in_service: true,
      capability_confirmed: true,
      capability_source: "coverage_core",
      protections: { "primary_hash.sha256": "supported", "signature.cms": "supported" },
    },
  ],
};

const demo = {
  demonstration: true,
  read_only: true,
  notice: "Demonstration data.",
  run_set: runSet(1, "Demonstration run set", { finished: 2 }, true),
};

const providers = {
  providers: [
    { provider: "github", display_name: "GitHub", login_path: "/api/auth/github/login" },
    { provider: "google", display_name: "Google", login_path: "/api/auth/google/login" },
  ],
};

/** What every page may ask while a visitor browses the public pages. */
const publicApi: Routes = {
  "GET /api/me": { json: visitor },
  "GET /api/demo": { json: demo },
  [`GET /api/demo/matrix?${MATRIX_QUERY}`]: { json: matrix(1) },
  "GET /api/demo/runs/31": { json: { ...run31, run_set_id: 1 } },
  [`GET /api/catalog?${MATRIX_QUERY}`]: { json: catalog },
  "GET /api/verifiers": { json: verifiers },
  "GET /api/auth/providers": { json: providers },
};

/** The checks every page shell passes (as tests/e2e/pages.spec.ts does for the others). */
async function expectShell(page: Page, heading: string) {
  const h1 = page.getByRole("heading", { level: 1, name: heading, exact: true });
  await expect(h1).toBeVisible();
  await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
  await expect(page).toHaveTitle(`${heading} · ${PRODUCT}`);
  await expect(page.getByRole("navigation", { name: "Main" })).toBeVisible();
  // The sidebar holds navigation only; segmented controls sit in page headers.
  await expect(page.getByRole("banner").getByRole("radiogroup")).toHaveCount(0);
  const fonts = await page.evaluate(async () => {
    await document.fonts.ready;
    return [...document.fonts].map((face) => `${face.family}:${face.status}`);
  });
  expect(fonts).toContain("Anybody:loaded");
  expect(fonts.some((face) => face.endsWith(":error"))).toBe(false);
}

async function expectFits(page: Page, heading: string) {
  await expectFitsAt360(page);
  await expect(page.getByRole("heading", { level: 1, name: heading, exact: true })).toBeVisible();
  // Below 1024px the navigation is behind the menu bar's Menu button.
  await openMenu(page);
  await expect(page.getByRole("navigation", { name: "Main" }).getByRole("link")).toHaveCount(5);
}

test("/ shows the demonstration run set to a visitor and opens a run below the matrix", async ({
  page,
  baseURL,
}) => {
  const problems = watchProblems(page, baseURL);
  await mockApi(page, publicApi);
  await page.route("**/api/demo/export.csv", (route) =>
    route.fulfill({
      body: "run_id,result\n",
      headers: {
        "Content-Type": "text/csv; charset=utf-8",
        "Content-Disposition": 'attachment; filename="run-set-1.csv"',
      },
    }),
  );

  await page.goto("/method");
  await page.getByRole("banner").getByRole("link", { name: PRODUCT, exact: true }).click();
  await expect(page).toHaveURL(/\/\?hash=sha256$/);
  await expectShell(page, "Demonstration run set");
  await expect(page.getByRole("note")).toContainText("Demonstration data.");
  const steps = page.getByRole("region", { name: "How the lab works" });
  await expect(steps.getByRole("link")).toHaveText([
    "Containers",
    "Mutations",
    "Runs",
    "Coverage",
    "Diff",
  ]);
  const main = page.getByRole("main");
  await expect(main.getByRole("radiogroup", { name: "Hash algorithm" })).toBeVisible();
  await expect(main.getByRole("radiogroup", { name: "Signature form" })).toBeVisible();

  const cell = page.getByRole("link", { name: "M1 × Reference verifier 1.0.0: Detected" });
  await expect(page.getByText("01 / 01")).toBeVisible();
  await cell.click();
  await expect(page).toHaveURL(/\/\?hash=sha256&run=31$/);
  const panel = page.getByRole("region", { name: "Run 31" });
  await expect(panel).toBeFocused();
  await expect(panel).toContainText("Edit a value in primary metadata");
  await expect(cell).toHaveAttribute("aria-current", "true");

  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export CSV" }).click();
  expect((await download).suggestedFilename()).toBe("run-set-1.csv");
  await expect(page.getByText("run-set-1.csv")).toBeVisible();

  await expectFits(page, "Demonstration run set");
  expect(problems).toEqual([]);
});

test("/sign-in offers GitHub and Google through the API login routes", async ({
  page,
  baseURL,
}) => {
  const problems = watchProblems(page, baseURL);
  await mockApi(page, publicApi);
  await page.goto("/method");
  await page.getByRole("banner").getByRole("link", { name: "Sign in", exact: true }).click();
  await expect(page).toHaveURL(/\/sign-in\?hash=sha256$/);
  await expectShell(page, "Sign in");
  await expect(page.getByRole("link", { name: "Sign in with GitHub" })).toHaveAttribute(
    "href",
    "/api/auth/github/login?next=%2Fcoverage",
  );
  await expect(page.getByRole("link", { name: "Sign in with Google" })).toHaveAttribute(
    "href",
    "/api/auth/google/login?next=%2Fcoverage",
  );
  await expectFits(page, "Sign in");
  expect(problems).toEqual([]);
});

test("/method explains the experiment with the capability tables", async ({ page, baseURL }) => {
  const problems = watchProblems(page, baseURL);
  await mockApi(page, publicApi);
  await page.goto("/");
  await page.getByRole("banner").getByRole("link", { name: "Method", exact: true }).click();
  await expect(page).toHaveURL(/\/method\?hash=sha256$/);
  await expectShell(page, "Method");
  await expect(
    page.getByRole("table", { name: "Mutation catalog, one mutation per mutated container" }),
  ).toBeVisible();
  await expect(
    page.getByRole("table", { name: "Capability table of Reference verifier 1.0.0" }),
  ).toContainText("Primary metadata hash, SHA-256");
  await expect(page.getByRole("heading", { level: 2, name: "Where runs execute" })).toBeVisible();
  await expectFits(page, "Method");
  expect(problems).toEqual([]);
});

test("/coverage lists the run sets and creates one", async ({ page, baseURL }) => {
  const problems = watchProblems(page, baseURL);
  await signIn(page, baseURL);
  await mockApi(page, {
    ...publicApi,
    "GET /api/me": { json: meAs(false) },
    "GET /api/run-sets?limit=50&offset=0": {
      json: { items: [runSet(3, "Fixture pair", { finished: 2 })], total: 1, limit: 50, offset: 0 },
    },
    "GET /api/containers?limit=200&offset=0": {
      json: {
        items: [
          {
            id: 12,
            display_name: "reference-cms.aff4l",
            digest: "ab".repeat(32),
            size: 4096,
            origin: "built",
            signature_form: "cms",
            build_summary: null,
            created_at: "2026-11-27T07:00:00Z",
            expires_at: null,
          },
        ],
        total: 1,
        limit: 200,
        offset: 0,
      },
    },
    "POST /api/run-sets": { status: 201, json: runSet(9, "Pair A", { finished: 2 }) },
    "GET /api/run-sets/9": { json: runSet(9, "Pair A", { finished: 2 }) },
    [`GET /api/run-sets/9/matrix?${MATRIX_QUERY}`]: { json: matrix(9) },
    "GET /api/run-sets/9/share-links": { json: { links: [] } },
  });

  await page.goto("/method");
  await page.getByRole("banner").getByRole("link", { name: "Coverage", exact: true }).click();
  await expectShell(page, "Coverage");
  await expect(page.getByRole("link", { name: "Fixture pair" })).toHaveAttribute(
    "href",
    "/coverage/3?hash=sha256",
  );

  await page.getByLabel("Run set name").fill("Pair A");
  await page.getByLabel("Detached CMS source").selectOption("12");
  await expect(page.getByRole("checkbox", { name: "SHA-256 · Detached CMS" })).toBeChecked();
  await expect(page.getByRole("checkbox", { name: /Reference verifier 1\.0\.0/ })).toBeChecked();
  await expectFitsAt360(page);

  const created = page.waitForRequest(
    (request) => request.method() === "POST" && new URL(request.url()).pathname === "/api/run-sets",
  );
  await page.getByRole("button", { name: "Create run set" }).click();
  const request = await created;
  expect(request.headers()["x-csrf-token"]).toBe("e2e-csrf-token");
  expect(request.postDataJSON()).toEqual({
    name: "Pair A",
    sources: [{ signature_form: "cms", container_id: 12 }],
    profiles: [
      { hash_algorithm: "sha256", signature_form: "cms" },
      { hash_algorithm: "sha512", signature_form: "cms" },
    ],
    mutations: ["M1", "M2", "M3", "M4", "M5", "M6", "M7", "M8", "M9", "M10", "M11", "M12"],
    verifiers: ["reference"],
  });
  await expect(page).toHaveURL(/\/coverage\/9\?hash=sha256$/);
  await expect(page.getByRole("heading", { level: 1, name: "Coverage matrix" })).toBeVisible();
  expect(problems).toEqual([]);
});

test("/coverage/3 processes its queue, exports and shares the run set", async ({
  page,
  context,
  baseURL,
}) => {
  const problems = watchProblems(page, baseURL);
  const origin = new URL(baseURL ?? "").origin;
  await context.grantPermissions(["clipboard-read", "clipboard-write"], { origin });
  await signIn(page, baseURL);
  const finished = runSet(3, "Fixture pair", { finished: 2 });
  await mockApi(page, {
    ...publicApi,
    "GET /api/me": { json: meAs(false) },
    "GET /api/run-sets/3": { json: runSet(3, "Fixture pair", { finished: 1, queued: 1 }) },
    [`GET /api/run-sets/3/matrix?${MATRIX_QUERY}`]: { json: matrix(3) },
    "GET /api/run-sets/3/share-links": { json: { links: [] } },
    "POST /api/run-sets/3/process": {
      json: {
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
    },
    "POST /api/run-sets/3/share-links": {
      status: 201,
      json: {
        id: 8,
        run_set_id: 3,
        allow_rerun: true,
        active: true,
        created_at: "2026-11-27T09:00:00Z",
        revoked_at: null,
        token: TOKEN,
      },
    },
  });
  await page.route("**/api/run-sets/3/export.json", (route) =>
    route.fulfill({
      body: "{}",
      headers: {
        "Content-Type": "application/json",
        "Content-Disposition": 'attachment; filename="run-set-3.json"',
      },
    }),
  );

  const processed = page.waitForRequest((request) =>
    request.url().endsWith("/api/run-sets/3/process"),
  );
  await page.goto("/coverage/3");
  await expectShell(page, "Coverage matrix");
  expect((await processed).headers()["x-csrf-token"]).toBe("e2e-csrf-token");
  await expect(
    page.getByText("Every automated run that executes in the service has finished."),
  ).toBeVisible();
  await expect(
    page.getByRole("link", { name: "M1 × Reference verifier 1.0.0: Detected" }),
  ).toHaveAttribute("href", "/runs?hash=sha256&run_set=3&mutation=M1&verifier=reference&run=31");
  await expect(page.getByRole("radiogroup", { name: "Signature form" })).toBeVisible();
  await expect(
    page.getByRole("main").getByRole("radiogroup", { name: "Hash algorithm" }),
  ).toBeVisible();

  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export JSON" }).click();
  expect((await download).suggestedFilename()).toBe("run-set-3.json");

  await page.getByText("Allow re-run", { exact: true }).click();
  await page.getByRole("button", { name: "Create share link" }).click();
  const field = page.getByLabel("Share link", { exact: true });
  await expect(field).toHaveValue(`${origin}/share#${TOKEN}`);
  await page.getByRole("button", { name: "Copy link" }).click();
  await expect(page.getByText("Link copied.")).toBeVisible();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(
    `${origin}/share#${TOKEN}`,
  );

  await expectFits(page, "Coverage matrix");
  expect(problems).toEqual([]);
});

test("/coverage/rs-1 names an address without a run set", async ({ page, baseURL }) => {
  const problems = watchProblems(page, baseURL);
  await mockApi(page, publicApi);
  await page.goto("/coverage/rs-1");
  await expectShell(page, "Coverage matrix");
  await expect(page.getByText("No run set at this address.")).toBeVisible();
  // The radio is visually hidden inside its segment; the segment is what a person clicks.
  await page
    .getByRole("radiogroup", { name: "Signature form" })
    .getByText("Raw signature", { exact: true })
    .click();
  await expect(page.getByRole("radio", { name: "Raw signature" })).toBeChecked();
  await expect(page).toHaveURL(/\/coverage\/rs-1\?hash=sha256&signature=raw$/);
  await expectFits(page, "Coverage matrix");
  expect(problems).toEqual([]);
});

test("/share keeps the token in the fragment, sends it in a header and re-runs one run", async ({
  page,
  baseURL,
}) => {
  const problems = watchProblems(page, baseURL);
  await signIn(page, baseURL);
  const requested: { url: string; token: string | undefined }[] = [];
  page.on("request", (request) => {
    requested.push({ url: request.url(), token: request.headers()["x-share-token"] });
  });
  // Every /api/shared answer requires the token header; a request without it gets a 422.
  const shared = (json: unknown, status = 200): MockAnswer => ({
    status,
    json,
    headers: { "x-share-token": TOKEN },
  });
  // An earlier examiner's re-run of run 31: listed under Runs, never a matrix cell.
  const examinerRerun = { ...run31Row, id: 39, requested_by_owner: false, rerun_of_id: 31 };
  await mockApi(page, {
    ...publicApi,
    "GET /api/me": { json: meAs(false) },
    "GET /api/shared/run-set": shared({
      read_only: true,
      allow_rerun: true,
      run_set: runSet(3, "Fixture pair", { finished: 3 }),
    }),
    [`GET /api/shared/matrix?${MATRIX_QUERY}`]: shared(matrix(3)),
    "GET /api/shared/runs/31": shared(run31),
    "GET /api/shared/runs?limit=50&offset=0": shared({
      items: [examinerRerun, run31Row],
      total: 2,
      limit: 50,
      offset: 0,
    }),
    "POST /api/shared/runs/31/rerun": shared(
      {
        ...run31Row,
        id: 40,
        status: "queued",
        sandboxed: null,
        result: null,
        finished_at: null,
        requested_by_owner: false,
        rerun_of_id: 31,
      },
      201,
    ),
  });

  await page.goto(`/share#${TOKEN}`);
  await expectShell(page, "Shared run set");
  await expect(page).toHaveURL(new RegExp(`/share\\?hash=sha256#${TOKEN}$`));
  const runs = page.getByRole("table", { name: "Runs of the shared run set" });
  await expect(runs.getByRole("row").nth(1)).toContainText("Requested through a share link");
  await page.getByRole("link", { name: "M1 × Reference verifier 1.0.0: Detected" }).click();
  await expect(page).toHaveURL(new RegExp(`/share\\?hash=sha256&run=31#${TOKEN}$`));
  await expect(page.getByRole("region", { name: "Run 31" })).toBeVisible();
  const rerun = page.waitForRequest((request) =>
    request.url().endsWith("/api/shared/runs/31/rerun"),
  );
  await page.getByRole("button", { name: "Re-run" }).click();
  expect((await rerun).headers()["x-csrf-token"]).toBe("e2e-csrf-token");
  await expect(page.getByText(/Re-run queued as run 40\./)).toBeVisible();
  await expect(page.getByRole("button", { name: "Re-run" })).toHaveCount(0);

  expect(await page.locator("body").innerText()).not.toContain(TOKEN);
  // The token leaves the browser only in the X-Share-Token header of /api/shared requests.
  expect(requested.filter((request) => request.url.includes(TOKEN))).toEqual([]);
  const toShared = requested.filter((request) =>
    new URL(request.url).pathname.startsWith("/api/shared/"),
  );
  expect(toShared.length).toBeGreaterThanOrEqual(5);
  expect(toShared.every((request) => request.token === TOKEN)).toBe(true);
  expect(
    requested.some(
      (request) =>
        !new URL(request.url).pathname.startsWith("/api/shared/") && request.token !== undefined,
    ),
  ).toBe(false);
  await expectFits(page, "Shared run set");
  expect(problems).toEqual([]);
});

test("/account shows usage, exports the data and confirms the deletion in place", async ({
  page,
  baseURL,
}) => {
  const problems = watchProblems(page, baseURL);
  await signIn(page, baseURL);
  await mockApi(page, {
    ...publicApi,
    "GET /api/me": { json: meAs(false) },
    "GET /api/account": {
      json: {
        user: meAs(false).user,
        usage: {
          storage_bytes: Math.round(12.3 * MIB),
          // One container upload started and not completed: its full 25 MiB is reserved.
          storage_reserved_bytes: 25 * MIB,
          storage_bytes_limit: 200 * MIB,
          runs_today: 5,
          runs_per_day_limit: 200,
          queued_jobs: 2,
          queued_jobs_limit: 20,
          pending_runs: 0,
        },
      },
    },
    "DELETE /api/account": {
      json: {
        scheduled: true,
        message: "Account deletion scheduled. Every row and file is removed within 24 hours.",
      },
    },
  });
  await page.route("**/api/account/export", (route) =>
    route.fulfill({
      body: '{"data": {}}',
      headers: {
        "Content-Type": "application/json",
        "Content-Disposition": 'attachment; filename="coverage-lab-account.json"',
      },
    }),
  );

  await page.goto("/account");
  await expectShell(page, "Account");
  await expect(page.getByText("12.3", { exact: true })).toBeVisible();
  await expect(page.getByText("Limit 200.0 MB · 6% used")).toBeVisible();
  await expect(page.getByText("Reserved by pending uploads", { exact: true })).toBeVisible();
  await expect(page.getByText("25.0", { exact: true })).toBeVisible();
  await expect(page.getByText(/18% of the limit used or reserved$/)).toBeVisible();

  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export my data" }).click();
  expect((await download).suggestedFilename()).toBe("coverage-lab-account.json");

  // The confirmation pushes the content below it down; nothing floats above the page.
  const footer = page.getByRole("contentinfo");
  const footerTop = () =>
    footer.evaluate((element) => element.getBoundingClientRect().top + window.scrollY);
  const before = await footerTop();
  await page.getByRole("button", { name: "Delete my account" }).click();
  const step = page.getByRole("group", { name: "Delete your account and all its data?" });
  await expect(step).toBeFocused();
  await expect.poll(footerTop).toBeGreaterThan(before);
  expect(await step.evaluate((element) => getComputedStyle(element).position)).toBe("static");
  await expectFitsAt360(page);

  await step.getByRole("button", { name: "Delete my account" }).click();
  await expect(page.getByText("Sign in to see your account.")).toBeVisible();
  await expect(page.getByText(/Account deletion scheduled\./).last()).toBeVisible();
  expect(problems).toEqual([]);
});

test("/admin shows queue and adapter health, accounts and the audit log", async ({
  page,
  baseURL,
}) => {
  const problems = watchProblems(page, baseURL);
  await signIn(page, baseURL);
  const event = (id: number) => ({
    id,
    actor_id: 5,
    action: "export",
    target_type: "run_set",
    target_id: "3",
    details: { format: "csv" },
    created_at: "2026-11-27T08:30:00Z",
  });
  await mockApi(page, {
    ...publicApi,
    "GET /api/me": { json: meAs(true) },
    "GET /api/admin/queue": {
      json: {
        jobs: [{ queue: "run_set_3", status: "todo", count: 4 }],
        live_workers: 0,
        oldest_waiting_at: "2026-11-27T08:00:00Z",
        run_statuses: { queued: 4, running: 1, finished: 30 },
        failures: [],
      },
    },
    "GET /api/admin/verifiers": {
      json: {
        openssl: {
          available: true,
          version: "OpenSSL 3.0.18 30 Sep 2025",
          detail: "openssl version succeeded",
        },
        adapters: [],
        capability_tables: [],
      },
    },
    "GET /api/admin/users?limit=50&offset=0": {
      json: {
        items: [
          {
            user: { ...meAs(false).user, id: 5, display_name: "Bea Examiner" },
            usage: {
              storage_bytes: 0,
              storage_reserved_bytes: 0,
              storage_bytes_limit: 200 * MIB,
              runs_today: 0,
              runs_per_day_limit: 200,
              queued_jobs: 0,
              queued_jobs_limit: 20,
              pending_runs: 0,
            },
            deletion_pending: false,
          },
        ],
        total: 1,
        limit: 50,
        offset: 0,
      },
    },
    "GET /api/admin/audit?limit=50&offset=0": {
      json: { items: [event(120)], total: 60, limit: 50, offset: 0 },
    },
    "GET /api/admin/audit?limit=50&offset=50": {
      json: { items: [event(70)], total: 60, limit: 50, offset: 50 },
    },
    "GET /api/run-sets/1/import-plan": { json: { run_set_id: 1, items: [] } },
  });

  await page.goto("/admin");
  await expectShell(page, "Admin");
  await expect(page.getByText("OpenSSL command line in the api's runtime")).toBeVisible();
  await expect(page.getByText("Available", { exact: true })).toBeVisible();
  await expect(page.getByText("OpenSSL 3.0.18 30 Sep 2025")).toBeVisible();
  await expect(page.getByText("No failed jobs.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Suspend account of Bea Examiner" })).toBeVisible();
  await expect(page.getByText("Events 1–50 of 60")).toBeVisible();
  await page.getByRole("button", { name: "Show next page" }).last().click();
  await expect(page.getByText("Events 51–60 of 60")).toBeVisible();
  await expect(
    page.getByText("No runs wait for an imported manifest in this run set."),
  ).toBeVisible();
  await expectFits(page, "Admin");
  expect(problems).toEqual([]);
});
