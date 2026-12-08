import type { components } from "@coverage/api-types";
import { expect, test } from "@playwright/test";
import {
  SIGNED_IN_ME,
  chooseFile,
  expectFitsAt360,
  expectUsableWidth,
  mockApi,
  signIn,
  watchProblems,
} from "./helpers";

type Schemas = components["schemas"];

// Fixture answers in the generated API types; not real containers, digests or verifier output.
const container = (overrides: Partial<Schemas["ContainerOut"]> = {}): Schemas["ContainerOut"] => ({
  id: 12,
  display_name: "reference-a.aff4l",
  digest: "ab".repeat(32),
  size: 4096,
  origin: "built",
  signature_form: "cms",
  build_summary: null,
  created_at: "2026-11-27T08:00:00Z",
  expires_at: null,
  ...overrides,
});

const inspector: Schemas["InspectorOut"] = {
  notice: "Do not upload real case evidence.",
  container: container(),
  inspection: {
    digest: "ab".repeat(32),
    digest_bits: [],
    size: 4096,
    volume_arn: "aff4://fixture-volume",
    members: [
      {
        name: "information.turtle",
        role: "primary_metadata",
        size: 2048,
        compressed: true,
        sha256: "cd".repeat(32),
        turtle: true,
      },
    ],
  },
  verification: {
    valid: true,
    verifier: "reference",
    verifier_version: "0.1.0",
    spec_revision: "AFF4-L Standard v1.0-ALPHA, Revision 1",
    volume_arn: "aff4://fixture-volume",
    signature_forms: ["cms"],
    checks: [
      {
        kind: "primary_hash",
        member: "information.turtle",
        outcome: "match",
        label: "Match",
        detail: "The recorded SHA-256 equals the recomputed one.",
        algorithm: "sha256",
        recorded: "11".repeat(32),
        computed: "11".repeat(32),
        signature_form: null,
      },
    ],
    notes: [],
    verified_at: "2026-11-27T08:00:00Z",
    openssl_version: null,
  },
  sources: [
    {
      member: "information.turtle",
      role: "primary_metadata",
      text: "@prefix aff4: <http://aff4.org/Schema#> .\n",
      line_count: 1,
    },
  ],
};

const mutation: Schemas["MutationOut"] = {
  id: 5,
  catalog_id: "M3",
  title: "Edit a value in secondary metadata",
  source_container_id: 12,
  mutated_container_id: 13,
  profile: { hash_algorithm: "sha256", signature_form: "cms" },
  recipe: {},
  recipe_digest: "aa".repeat(32),
  changed_members: ["information.turtle.2"],
  created_at: "2026-11-27T08:10:00Z",
};

test("containers page: list, upload through the signed URL, build", async ({ page, baseURL }) => {
  const problems = watchProblems(page, baseURL);
  await signIn(page, baseURL);
  const seen = await mockApi(page, {
    "GET /api/me": SIGNED_IN_ME,
    // The method page lists the verifiers; this test only passes through it.
    "GET /api/verifiers": { json: { verifiers: [] } },
    "GET /api/containers?limit=25&offset=0": {
      json: { items: [container()], total: 1, limit: 25, offset: 0 },
    },
    "GET /api/samples": {
      json: { files: [{ name: "report.txt", size: 2048, sha256: "aa".repeat(32) }] },
    },
    "POST /api/containers/uploads": {
      status: 201,
      json: {
        upload_id: 31,
        upload_url: "/api/storage/local/e2e-upload-token",
        method: "PUT",
        headers: { "Content-Type": "application/zip" },
        max_bytes: 25 * 1024 * 1024,
        expires_at: new Date(Date.now() + 600_000).toISOString(),
      },
    },
    "PUT /api/storage/local/e2e-upload-token": { status: 200, json: {} },
    "POST /api/containers/uploads/31/complete": {
      status: 201,
      json: container({ id: 41, display_name: "upload-test.aff4", origin: "uploaded" }),
    },
    "POST /api/containers/build": {
      status: 201,
      json: container({ id: 42, display_name: "reference-b" }),
    },
  });

  await page.goto("/method");
  await page.getByRole("banner").getByRole("link", { name: "Containers", exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Containers" })).toBeVisible();
  await expect(page.getByRole("note")).toContainText("Do not upload real case evidence.");
  await expect(page.getByRole("link", { name: "reference-a.aff4l" })).toHaveAttribute(
    "href",
    "/containers/12",
  );

  await chooseFile(page, "Container file", "upload-test.aff4", 2048);
  await page.getByRole("button", { name: "Add container" }).click();
  await expect(page.getByRole("link", { name: "upload-test.aff4" })).toHaveAttribute(
    "href",
    "/containers/41",
  );

  // The native radio is visually hidden inside its segment; people click the segment.
  await page
    .getByRole("radiogroup", { name: "How to add a container" })
    .getByText("Build a reference container")
    .click();
  await expect(page.getByText("report.txt")).toBeVisible();
  await expectUsableWidth(page.getByLabel("Name (optional)"));
  await page.getByLabel("Name (optional)").fill("reference-b");
  await page.getByRole("button", { name: "Build container" }).click();
  await expect(page.getByRole("link", { name: "reference-b" })).toHaveAttribute(
    "href",
    "/containers/42",
  );

  expect(seen).toContain("PUT /api/storage/local/e2e-upload-token");
  expect(seen).toContain("POST /api/containers/build");
  await expectFitsAt360(page);
  expect(problems).toEqual([]);
});

test("containers page: a rejected upload names the step and the api's reason", async ({
  page,
  baseURL,
}) => {
  await signIn(page, baseURL);
  await mockApi(page, {
    "GET /api/me": SIGNED_IN_ME,
    "GET /api/containers?limit=25&offset=0": {
      json: { items: [], total: 0, limit: 25, offset: 0 },
    },
    "POST /api/containers/uploads": {
      status: 201,
      json: {
        upload_id: 32,
        upload_url: "/api/storage/local/e2e-bad-token",
        method: "PUT",
        headers: {},
        max_bytes: 25 * 1024 * 1024,
        expires_at: new Date(Date.now() + 600_000).toISOString(),
      },
    },
    "PUT /api/storage/local/e2e-bad-token": { status: 200, json: {} },
    "POST /api/containers/uploads/32/complete": {
      status: 422,
      json: {
        error: {
          code: "container_rejected",
          message: "Reading the container failed: the file is not a ZIP archive.",
          details: { reason: "not_zip" },
        },
      },
    },
  });

  await page.goto("/containers");
  await expect(page.getByText("No containers yet.")).toBeVisible();
  await chooseFile(page, "Container file", "not-a-container.aff4", 64);
  await page.getByRole("button", { name: "Add container" }).click();
  const alert = page.getByRole("alert");
  await expect(alert).toContainText("Checking the container failed.");
  await expect(alert).toContainText("Reading the container failed: the file is not a ZIP archive.");
  await expect(page.getByRole("button", { name: "Re-run upload" })).toBeVisible();
});

test("inspector: digest grid, checks, members, Turtle source and download", async ({
  page,
  baseURL,
}) => {
  const problems = watchProblems(page, baseURL);
  await mockApi(page, {
    "GET /api/me": SIGNED_IN_ME,
    "GET /api/containers/12/inspection": { json: inspector },
    "GET /api/containers/12/download": {
      json: {
        url: "/api/storage/local/e2e-download-token",
        method: "GET",
        file_name: "container-12-abababababab.aff4l",
        expires_at: new Date(Date.now() + 300_000).toISOString(),
      },
    },
  });
  await page.route("**/api/storage/local/e2e-download-token", (route) =>
    route.fulfill({
      status: 200,
      headers: {
        "Content-Type": "application/zip",
        "Content-Disposition": 'attachment; filename="container-12-abababababab.aff4l"',
      },
      body: "fixture download, not a container",
    }),
  );

  await page.goto("/containers/12");
  await expect(page.getByRole("heading", { level: 1, name: "reference-a.aff4l" })).toBeVisible();
  await expect(page.getByRole("note")).toContainText("Do not upload real case evidence.");
  await expect(
    page.getByRole("img", { name: /Container digest: SHA-256 digest drawn as a 16 by 16 grid/ }),
  ).toBeVisible();
  await expect(page.getByRole("list", { name: "Checks" }).getByText("Match")).toBeVisible();
  await expect(page.getByRole("table", { name: "Members" })).toContainText("Primary metadata");
  await expect(page.getByRole("region", { name: "information.turtle source" })).toBeVisible();

  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download container" }).click();
  expect((await download).suggestedFilename()).toBe("container-12-abababababab.aff4l");

  await expectFitsAt360(page);
  expect(problems).toEqual([]);
});

test("diff: choose a mutation, read the line diff and the hash impact", async ({
  page,
  baseURL,
}) => {
  const problems = watchProblems(page, baseURL);
  const recorded = "f0".repeat(32);
  const recomputed = `0f${"f0".repeat(31)}`;
  await mockApi(page, {
    "GET /api/me": SIGNED_IN_ME,
    // The method page lists the verifiers; this test only passes through it.
    "GET /api/verifiers": { json: { verifiers: [] } },
    "GET /api/mutations?limit=200&offset=0": {
      json: { items: [mutation], total: 1, limit: 200, offset: 0 },
    },
    "GET /api/mutations/5/members": {
      json: {
        mutation_id: 5,
        members: [
          {
            name: "information.turtle.sig",
            status: "modified",
            role: "signature",
            turtle: false,
            source_size: 1200,
            mutated_size: 1201,
            source_sha256: "03".repeat(32),
            mutated_sha256: "04".repeat(32),
          },
          {
            name: "information.turtle.2",
            status: "modified",
            role: "secondary_metadata",
            turtle: true,
            source_size: 512,
            mutated_size: 513,
            source_sha256: "01".repeat(32),
            mutated_sha256: "02".repeat(32),
          },
        ],
      },
    },
    "GET /api/mutations/5/diff?member=information.turtle.2": {
      json: {
        mutation_id: 5,
        member: "information.turtle.2",
        lines: [
          { op: "removed", source_line: 2, mutated_line: null, text: '<aff4://f> aff4:name "a" .' },
          { op: "added", source_line: null, mutated_line: 2, text: '<aff4://f> aff4:name "b" .' },
        ],
      },
    },
    "GET /api/mutations/5/hash-impact": {
      json: {
        mutation_id: 5,
        source: [],
        mutated: [
          {
            member: "information.turtle",
            recorded_in: "information.turtle.hashes",
            algorithm: "sha256",
            recorded,
            recomputed,
            match: false,
            recorded_bits: [],
            recomputed_bits: [],
            differing_bits: [0, 1, 2, 3, 4, 5, 6, 7],
            differing_count: 8,
          },
        ],
      },
    },
  });

  await page.goto("/method");
  await page.getByRole("banner").getByRole("link", { name: "Diff", exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Metadata diff" })).toBeVisible();
  await page.getByLabel("Mutation").selectOption("5");
  await expect(page).toHaveURL(/mutation=5/);

  const diff = page.getByRole("region", { name: "Diff of information.turtle.2" });
  await expect(diff).toContainText('aff4:name "b"');
  // The signature changed first, but only metadata members have a line diff.
  await expect(page.getByLabel("Member").locator("option")).toHaveText([
    "information.turtle.2 (modified)",
  ]);
  const mutated = page.getByRole("list", { name: "Mutated container" });
  await expect(mutated.getByText("Mismatch", { exact: true })).toBeVisible();
  await expect(mutated.getByText("Mismatch: 8 differing bits")).toBeVisible();
  await expect(mutated.getByRole("img")).toHaveCount(2);

  await expectFitsAt360(page);
  expect(problems).toEqual([]);
});
