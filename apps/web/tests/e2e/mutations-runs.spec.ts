/**
 * One path through the mutations page and one through the runs page, with
 * every api call answered by page.route (no backend). Answers are fixtures
 * shaped like the api's schemas: not real containers, digests or results.
 */
import { expect, test, type Page, type Route } from "@playwright/test";
import {
  SIGNED_IN_ME,
  chooseFile,
  expectFitsAt360,
  expectUsableWidth,
  mockApi,
  signIn,
  watchProblems,
} from "./helpers";

const PRODUCT = "AFF4-L Coverage Lab";
const REVISION = "AFF4-L Standard v1.0-ALPHA, Revision 1, September 2026";

const REFERENCE = {
  key: "reference",
  display_name: "Reference verifier",
  version: "1.0.0",
  mode: "automated",
};
const FACTUM = { key: "factum-rs", display_name: "factum-rs", version: "2.6.0", mode: "manual" };
const PROFILE = { hash_algorithm: "sha256", signature_form: "cms" };

function run(overrides: Record<string, unknown>) {
  return {
    id: 41,
    run_set_id: null,
    mutation_id: 7,
    catalog_id: "M1",
    verifier: REFERENCE,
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
    queued_at: "2026-11-27T08:00:00Z",
    started_at: "2026-11-27T08:00:01Z",
    finished_at: "2026-11-27T08:00:02Z",
    ...overrides,
  };
}

function manifest(overrides: Record<string, unknown>) {
  return {
    manifest_version: 1,
    spec_revision: REVISION,
    mutation: "M1",
    recipe: { mutation: "M1", params: { member: "information.turtle", field_index: 0 } },
    recipe_digest: "aa".repeat(32),
    source_digest: "ab".repeat(32),
    container_digest: "cd".repeat(32),
    verifier: "reference",
    verifier_name: "Reference verifier",
    verifier_version: "1.0.0",
    mode: "automated",
    profile: PROFILE,
    capability_confirmed: true,
    support: "supported",
    verdict: "invalid",
    result: "detected",
    baseline_verdict: null,
    openssl_version: "OpenSSL 3.0.18 fixture",
    commands: [
      {
        argv: ["openssl", "cms", "-verify", "-binary", "-inform", "PEM"],
        exit_code: 4,
        output: "fixture: verification failure",
        output_truncated: false,
        duration_ms: 1800,
        timed_out: false,
        sandboxed: false,
      },
    ],
    exit_code: 4,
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

const container = {
  id: 12,
  display_name: "reference-a.aff4l",
  digest: "ab".repeat(32),
  size: 40960,
  origin: "built",
  signature_form: "cms",
  build_summary: null,
  created_at: "2026-11-27T07:00:00Z",
  expires_at: null,
};

const verifiers = {
  verifiers: [
    {
      ...REFERENCE,
      runs_in_service: true,
      capability_confirmed: true,
      capability_source: "packages/core/src/coverage_core/verifier.py",
      protections: {},
    },
    {
      ...FACTUM,
      runs_in_service: false,
      capability_confirmed: false,
      capability_source: "docs/verifiers/factum-rs-2.6.0.md",
      protections: {},
    },
  ],
};

const catalog = {
  profile: PROFILE,
  entries: [
    {
      id: "M1",
      title: "Edit a value in primary metadata",
      elements: ["information.turtle"],
      edits_value: true,
      baseline: false,
      covering: ["primary_hash.sha256", "signature.cms"],
    },
    {
      id: "M3",
      title: "Edit a value in secondary metadata",
      elements: ["information.turtle.2"],
      edits_value: true,
      baseline: false,
      covering: ["secondary_hash.sha256"],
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

const emptyPage = (limit: number) => ({ items: [], total: 0, limit, offset: 0 });
const pageOf = (items: unknown[]) => ({ items, total: items.length, limit: 50, offset: 0 });

/** Answers to the calls both pages make on arrival. */
const commonRoutes = {
  "GET /api/verifiers": { json: verifiers },
  "GET /api/catalog?hash_algorithm=sha256&signature_form=cms": { json: catalog },
  "GET /api/run-sets?limit=200&offset=0": { json: emptyPage(200) },
};

const mutationRoutes = {
  "GET /api/containers?origin=built&limit=200&offset=0": {
    json: { items: [container], total: 1, limit: 200, offset: 0 },
  },
  "GET /api/containers?origin=uploaded&limit=200&offset=0": { json: emptyPage(200) },
  "GET /api/containers/12/applicability?hash_algorithm=sha256&signature_form=cms": {
    json: {
      profile: PROFILE,
      items: [
        { mutation: "M1", applicable: true, reason: null },
        {
          mutation: "M3",
          applicable: false,
          reason: "the container has no secondary metadata store",
        },
        { mutation: "M12", applicable: true, reason: null },
      ],
    },
  },
  "GET /api/containers/12/fields?member=information.turtle": {
    json: {
      member: "information.turtle",
      fields: [
        {
          index: 0,
          line: 4,
          column: 30,
          subject: "aff4://fixture-volume",
          predicate: "http://aff4.org/Schema#originalFileName",
          value: "notes.txt",
          datatype: null,
          language: null,
          kind: "string",
        },
      ],
    },
  },
};

async function expectShell(page: Page, heading: string) {
  await expect(page.getByRole("heading", { level: 1, name: heading, exact: true })).toBeVisible();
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

/** Answers one route with a function of the request; other methods fall through. */
async function answer(
  page: Page,
  method: string,
  path: string,
  handle: (route: Route) => Promise<void>,
) {
  await page.route(
    (url) => url.pathname === path,
    async (route) => {
      if (route.request().method() === method) await handle(route);
      else await route.fallback();
    },
  );
}

test("/mutations: choose a mutation and a field, run it and see its runs", async ({
  page,
  baseURL,
}) => {
  const problems = watchProblems(page, baseURL);
  await signIn(page, baseURL);
  const created = {
    mutation: {
      id: 21,
      catalog_id: "M1",
      title: "Edit a value in primary metadata",
      source_container_id: 12,
      mutated_container_id: 22,
      profile: PROFILE,
      recipe: {},
      recipe_digest: "aa".repeat(32),
      changed_members: ["information.turtle"],
      created_at: "2026-11-27T09:10:00Z",
    },
    runs: [
      run({
        id: 70,
        mutation_id: 21,
        status: "queued",
        sandboxed: null,
        result: null,
        finished_at: null,
      }),
      run({
        id: 71,
        mutation_id: 21,
        verifier: FACTUM,
        status: "awaiting_manual",
        manual: true,
        sandboxed: null,
        result: null,
        capability_confirmed: false,
        finished_at: null,
      }),
    ],
  };
  await mockApi(page, {
    "GET /api/me": SIGNED_IN_ME,
    ...commonRoutes,
    ...mutationRoutes,
    "GET /api/runs?limit=50&offset=0": { json: pageOf([run({})]) },
    "GET /api/runs?mutation_id=21&limit=50&offset=0": { json: pageOf(created.runs) },
    // ADR 0006: the page processes the queued standalone run (one short batch).
    "POST /api/runs/process": {
      json: {
        busy: false,
        batch: {
          executed: 0,
          deferred_busy: 0,
          skipped: 0,
          recovered: 0,
          failed_after_cut_off: 0,
          stopped_by_budget: false,
          duration_ms: 12,
          queued_remaining: 1,
        },
      },
    },
  });
  let posted: unknown = null;
  await answer(page, "POST", "/api/mutations", async (route) => {
    posted = route.request().postDataJSON();
    await route.fulfill({ status: 201, json: created });
  });

  const processed = page.waitForRequest(
    (request) =>
      request.method() === "POST" && new URL(request.url()).pathname === "/api/runs/process",
  );

  // Arrive through the sidebar.
  await page.goto("/runs");
  await page.getByRole("banner").getByRole("link", { name: "Mutations", exact: true }).click();
  await expect(page).toHaveURL(/\/mutations\?hash=sha256$/);
  await expectShell(page, "Mutations");
  await expect(
    page.getByRole("main").getByRole("radiogroup", { name: "Hash algorithm" }),
  ).toBeVisible();
  await expect(page.getByRole("note")).toContainText("Do not upload real case evidence.");

  const m3 = page.getByRole("radio", { name: "M3 Edit a value in secondary metadata" });
  await expect(m3).toBeDisabled();
  await expect(
    page.getByText("Not applicable: the container has no secondary metadata store."),
  ).toBeVisible();
  await page.getByRole("radio", { name: "M1 Edit a value in primary metadata" }).check();

  const fields = page.getByRole("region", { name: "Fields of information.turtle" });
  await expect(fields).toContainText("http://aff4.org/Schema#originalFileName");
  await fields.getByRole("radio").check();
  await expectUsableWidth(page.getByLabel("New value"));
  await page.getByLabel("New value").fill("changed.txt");
  await page.getByRole("checkbox", { name: "factum-rs 2.6.0" }).check();
  await page.getByRole("button", { name: "Run mutation" }).click();

  await expect(
    page.getByRole("heading", { name: "Mutation 21: M1 Edit a value in primary metadata" }),
  ).toBeVisible();
  expect(posted).toEqual({
    source_container_id: 12,
    mutation: "M1",
    hash_algorithm: "sha256",
    signature_form: "cms",
    verifiers: ["reference", "factum-rs"],
    field_index: 0,
    new_value: "changed.txt",
  });
  const runs = page.getByRole("table", { name: "Created runs" });
  await expect(runs).toContainText("Queued");
  await expect(runs).toContainText("Awaiting manual result");
  expect((await processed).headers()["x-csrf-token"]).toBe("e2e-csrf-token");
  await expect(
    page.getByText(
      "Processing your queued runs outside run sets: the last batch ran 0 runs in 12 ms; 1 still queued.",
    ),
  ).toBeVisible();
  await expect(page.getByRole("link", { name: "Open runs" })).toHaveAttribute(
    "href",
    "/runs?mutation_id=21",
  );

  await expectFitsAt360(page);
  expect(problems).toEqual([]);
});

test("/runs: a run's manifest, then a manual result with its screenshot", async ({
  page,
  baseURL,
}) => {
  const problems = watchProblems(page, baseURL);
  await signIn(page, baseURL);
  const finished = run({});
  const waiting = run({
    id: 43,
    catalog_id: "M3",
    verifier: FACTUM,
    status: "awaiting_manual",
    manual: true,
    result: null,
    capability_confirmed: false,
    queued_at: null,
    started_at: null,
    finished_at: null,
  });
  const recorded = {
    ...waiting,
    status: "finished",
    result: "missed",
    finished_at: "2026-11-27T08:05:00Z",
  };
  let current: Record<string, unknown> = waiting;
  const requests: string[] = [];

  await mockApi(page, {
    "GET /api/me": SIGNED_IN_ME,
    ...commonRoutes,
    ...mutationRoutes,
    "GET /api/runs/41": { json: { ...finished, manifest: manifest({}), attachment: null } },
    // The runs a coverage matrix cell links to (run set, mutation, verifier).
    "GET /api/runs?verifier=reference&mutation=M1&run_set_id=5&limit=50&offset=0": {
      json: pageOf([finished]),
    },
    "POST /api/runs/43/evidence-uploads": {
      status: 201,
      json: {
        upload_id: 9,
        upload_url: "/api/storage/local/e2e-evidence-token",
        method: "PUT",
        headers: { "Content-Type": "image/png" },
        max_bytes: 5 * 1024 * 1024,
        expires_at: new Date(Date.now() + 15 * 60_000).toISOString(),
      },
    },
  });
  await answer(page, "GET", "/api/runs", async (route) => {
    const search = new URL(route.request().url()).search;
    if (search !== "?limit=50&offset=0") {
      await route.fallback();
      return;
    }
    await route.fulfill({ json: pageOf([current, finished]) });
  });
  await answer(page, "GET", "/api/runs/43", async (route) => {
    await route.fulfill({
      json: {
        ...current,
        manifest:
          current === waiting
            ? null
            : manifest({
                mutation: "M3",
                verifier: "factum-rs",
                verifier_name: "factum-rs",
                verifier_version: "2.6.0",
                mode: "manual",
                manual: true,
                verdict: "valid",
                result: "missed",
                support: "unknown",
                capability_confirmed: false,
                commands: [],
                openssl_version: null,
                exit_code: null,
                output: "Fixture note.",
              }),
        attachment:
          current === waiting
            ? null
            : {
                sha256: "ef".repeat(32),
                size: 2048,
                content_type: "image/png",
                created_at: "2026-11-27T08:05:00Z",
              },
      },
    });
  });
  await answer(page, "PUT", "/api/storage/local/e2e-evidence-token", async (route) => {
    requests.push(`PUT storage ${String(route.request().postDataBuffer()?.length)}`);
    await route.fulfill({ status: 204, body: "" });
  });
  await answer(page, "POST", "/api/runs/43/manual-result", async (route) => {
    requests.push(`POST manual-result ${JSON.stringify(route.request().postDataJSON())}`);
    current = recorded;
    await route.fulfill({ json: { ...recorded, manifest: null, attachment: null } });
  });

  await page.goto("/mutations");
  await page.getByRole("banner").getByRole("link", { name: "Runs", exact: true }).click();
  await expect(page).toHaveURL(/\/runs\?hash=sha256$/);
  await expectShell(page, "Runs");

  const table = page.getByRole("table", { name: "Runs" });
  await expect(table).toContainText("Awaiting manual result");
  await expect(table).toContainText("Manually recorded");
  await expect(page.getByRole("list", { name: "Finished runs in time order" })).toBeVisible();

  // The manifest of a finished run.
  await page
    .getByRole("button", { name: "Details for run 41, M1 on Reference verifier 1.0.0" })
    .click();
  await expect(page.getByText(REVISION, { exact: true })).toBeVisible();
  await expect(page.getByText("412 ms", { exact: true })).toBeVisible();
  await expect(page.getByText("openssl cms -verify -binary -inform PEM")).toBeVisible();

  // A manual result with a screenshot, through the two-step evidence upload.
  await page
    .getByRole("button", {
      name: "Details for run 43, M3 on factum-rs 2.6.0, manually recorded, capability unconfirmed",
    })
    .click();
  await expect(page.getByRole("heading", { name: "Record the manual result" })).toBeVisible();
  const verdict = page.getByRole("group", { name: "Verdict shown by the verifier" });
  await verdict.getByText("Valid", { exact: true }).click();
  await expect(verdict.getByRole("radio", { name: "Valid", exact: true })).toBeChecked();
  await expectUsableWidth(page.getByLabel("Verifier version shown"));
  await page.getByLabel("Verifier version shown").fill("2.6.0");
  await chooseFile(page, "Screenshot or log", "screen.png", 2048);
  await page.getByRole("button", { name: "Record result" }).click();

  await expect(page.getByRole("button", { name: "Download screenshot or log" })).toBeVisible();
  await expect(table).not.toContainText("Awaiting manual result");
  expect(requests).toEqual([
    "PUT storage 2048",
    'POST manual-result {"verdict":"valid","tool_version":"2.6.0","note":"","evidence_upload_id":9}',
  ]);

  // A coverage matrix cell opens its run (PRD F8): the row expands and takes the focus.
  await page.goto("/runs?run_set=5&mutation=M1&verifier=reference&run=41");
  const linked = page.getByRole("button", {
    name: "Details for run 41, M1 on Reference verifier 1.0.0",
  });
  await expect(linked).toHaveAttribute("aria-expanded", "true");
  await expect(linked).toBeFocused();
  await expect(page.getByText(REVISION, { exact: true })).toBeVisible();

  await expectFitsAt360(page);
  expect(problems).toEqual([]);
});

test("/runs: importing manifests lists the reason for each refused one", async ({
  page,
  baseURL,
}) => {
  const problems = watchProblems(page, baseURL);
  await signIn(page, baseURL);
  const runSet = {
    id: 3,
    name: "Fixture run set",
    is_demo: false,
    created_at: "2026-11-27T07:00:00Z",
    plan: {
      sources: [{ signature_form: "cms", container_id: 12, digest: "ab".repeat(32) }],
      profiles: [PROFILE],
      mutations: ["M1"],
      verifiers: [{ key: "aff4-forensic", version: "0.1.2", mode: "automated", in_service: false }],
      skipped: [],
    },
    run_count: 1,
    status_counts: { awaiting_import: 1 },
  };
  await mockApi(page, {
    "GET /api/me": SIGNED_IN_ME,
    ...commonRoutes,
    "GET /api/run-sets?limit=200&offset=0": {
      json: { items: [runSet], total: 1, limit: 200, offset: 0 },
    },
    "GET /api/runs?run_set_id=3&limit=50&offset=0": {
      json: pageOf([
        run({
          id: 60,
          run_set_id: 3,
          verifier: {
            key: "aff4-forensic",
            display_name: "aff4-forensic",
            version: "0.1.2",
            mode: "automated",
          },
          status: "awaiting_import",
          result: null,
          capability_confirmed: false,
          finished_at: null,
        }),
      ]),
    },
    "POST /api/run-sets/3/imports": {
      status: 422,
      json: {
        error: {
          code: "import_rejected",
          message: "Importing the manifests failed: 1 of 1 were refused, so none was stored.",
          details: {
            problems: [{ index: 0, reason: "the mutated container digest does not match" }],
          },
        },
      },
    },
  });

  await page.goto("/runs?run_set=3");
  await expect(
    page.getByRole("heading", { name: "Import manifests for Fixture run set" }),
  ).toBeVisible();
  await expect(
    page.getByText("uv run coverage-lab execute-plan plan.json sources --output manifests.json"),
  ).toBeVisible();
  await page.getByLabel("Manifests file").evaluate((element) => {
    const input = element as HTMLInputElement;
    const transfer = new DataTransfer();
    const text = JSON.stringify({ manifests: [{ mutation: "M1", verifier: "aff4-forensic" }] });
    transfer.items.add(new File([text], "manifests.json", { type: "application/json" }));
    input.files = transfer.files;
    input.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await page.getByRole("button", { name: "Import manifests" }).click();

  await expect(page.getByRole("alert")).toContainText("Importing the manifests failed.");
  await expect(page.getByRole("list", { name: "Refused manifests" })).toHaveText(
    "manifests[0]: the mutated container digest does not match",
  );
  await expectFitsAt360(page);
  // The only console message is the browser's note about the refused request.
  expect(problems).toEqual([
    "console: Failed to load resource: the server responded with a status of 422 (Unprocessable Entity)",
  ]);
});
