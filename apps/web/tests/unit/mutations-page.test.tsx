/**
 * The mutation lab (PRD F5). API answers are fixtures in the generated schema
 * types: not real containers, digests or verifier output.
 */
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type {
  ApplicabilityOut,
  CatalogOut,
  FieldsOut,
  MutationCreated,
} from "../../src/api/mutations";
import type { VerifiersOut } from "../../src/api/run-sets";
import { HashAlgorithmProvider } from "../../src/app/hash-algorithm";
import { MutationsPage } from "../../src/pages/MutationsPage";
import { routeFetch, signedInMe, signedOut, signedOutMe } from "./api-fixtures";
import { containerFixture, json, renderWithProviders, requestPath } from "./render-with-providers";

const BUILT = "GET /api/containers?origin=built&limit=200&offset=0";
const UPLOADED = "GET /api/containers?origin=uploaded&limit=200&offset=0";
const CATALOG = "GET /api/catalog?hash_algorithm=sha256&signature_form=cms";
const APPLICABILITY =
  "GET /api/containers/12/applicability?hash_algorithm=sha256&signature_form=cms";

function containers(items: ReturnType<typeof containerFixture>[]) {
  return { items, total: items.length, limit: 200, offset: 0 };
}

const signed = containerFixture({
  id: 12,
  display_name: "reference-a.aff4l",
  origin: "built",
  signature_form: "cms",
  created_at: "2026-11-27T09:00:00Z",
});
const unsigned = containerFixture({ id: 7, display_name: "upload-test.aff4" });

function catalog(hash: "sha256" | "sha512", form: "cms" | "raw"): CatalogOut {
  const primary = `primary_hash.${hash}`;
  const signature = `signature.${form}`;
  return {
    profile: { hash_algorithm: hash, signature_form: form },
    entries: [
      {
        id: "M1",
        title: "Edit a value in primary metadata",
        elements: ["information.turtle"],
        edits_value: true,
        baseline: false,
        covering: [primary, signature],
      },
      {
        id: "M3",
        title: "Edit a value in secondary metadata",
        elements: ["information.turtle.2"],
        edits_value: true,
        baseline: false,
        covering: [`secondary_hash.${hash}`],
      },
      {
        id: "M5",
        title: "Edit a digest in the hash file",
        elements: ["information.turtle.hashes"],
        edits_value: true,
        baseline: false,
        covering: [primary],
      },
      {
        id: "M11",
        title: "Edit an evidence file (control)",
        elements: ["evidence member"],
        edits_value: true,
        baseline: false,
        covering: ["stream_hash"],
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
}

const applicability: ApplicabilityOut = {
  profile: { hash_algorithm: "sha256", signature_form: "cms" },
  items: [
    { mutation: "M1", applicable: true, reason: null },
    { mutation: "M3", applicable: false, reason: "the container has no secondary metadata store" },
    { mutation: "M5", applicable: true, reason: null },
    { mutation: "M11", applicable: true, reason: null },
    { mutation: "M12", applicable: true, reason: null },
  ],
};

const verifiers: VerifiersOut = {
  verifiers: [
    {
      key: "reference",
      display_name: "Reference verifier",
      version: "1.0.0",
      mode: "automated",
      runs_in_service: true,
      capability_confirmed: true,
      capability_source: "packages/core/src/coverage_core/verifier.py",
      protections: {},
    },
    {
      key: "factum-rs",
      display_name: "factum-rs",
      version: "2.6.0",
      mode: "manual",
      runs_in_service: false,
      capability_confirmed: false,
      capability_source: "docs/verifiers/factum-rs-2.6.0.md",
      protections: {},
    },
    {
      key: "aff4-forensic",
      display_name: "aff4-forensic",
      version: "0.1.2",
      mode: "automated",
      runs_in_service: false,
      capability_confirmed: false,
      capability_source: "docs/verifiers/aff4-forensic-0.1.2.md",
      protections: {},
    },
  ],
};

const fields: FieldsOut = {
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
    {
      index: 1,
      line: 5,
      column: 22,
      subject: "aff4://fixture-volume",
      predicate: "http://aff4.org/Schema#size",
      value: "120",
      datatype: "http://www.w3.org/2001/XMLSchema#long",
      language: null,
      kind: "integer",
    },
  ],
};

const created: MutationCreated = {
  mutation: {
    id: 21,
    catalog_id: "M1",
    title: "Edit a value in primary metadata",
    source_container_id: 12,
    mutated_container_id: 22,
    profile: { hash_algorithm: "sha256", signature_form: "cms" },
    recipe: {},
    recipe_digest: "aa".repeat(32),
    changed_members: ["information.turtle"],
    created_at: "2026-11-27T09:10:00Z",
  },
  runs: [
    {
      id: 70,
      run_set_id: null,
      mutation_id: 21,
      catalog_id: "M1",
      verifier: { key: "factum-rs", display_name: "factum-rs", version: "2.6.0", mode: "manual" },
      profile: { hash_algorithm: "sha256", signature_form: "cms" },
      status: "awaiting_manual",
      manual: true,
      imported: false,
      sandboxed: null,
      result: null,
      baseline_verdict: null,
      capability_confirmed: false,
      requested_by_owner: true,
      rerun_of_id: null,
      created_at: "2026-11-27T09:10:00Z",
      queued_at: null,
      started_at: null,
      finished_at: null,
    },
  ],
};

let fetchMock: ReturnType<typeof routeFetch>;

function serve(routes: Record<string, unknown> = {}) {
  fetchMock = routeFetch({
    "GET /api/me": signedInMe,
    [BUILT]: containers([signed]),
    [UPLOADED]: containers([unsigned]),
    "GET /api/verifiers": verifiers,
    "GET /api/run-sets?limit=200&offset=0": { items: [], total: 0, limit: 200, offset: 0 },
    [CATALOG]: catalog("sha256", "cms"),
    [APPLICABILITY]: applicability,
    "GET /api/containers/12/fields?member=information.turtle": fields,
    ...routes,
  });
  vi.stubGlobal("fetch", fetchMock);
}

function calls(method: string, path: string) {
  return fetchMock.mock.calls.filter(
    ([input, init]) =>
      (init?.method ?? "GET").toUpperCase() === method && requestPath(input) === path,
  );
}

function postedBody(): unknown {
  const call = calls("POST", "/api/mutations")[0];
  if (call === undefined) throw new Error("POST /api/mutations was not called");
  const body = call[1]?.body;
  if (typeof body !== "string") throw new Error("POST /api/mutations sent no JSON body");
  return JSON.parse(body) as unknown;
}

function renderPage(path = "/mutations") {
  return renderWithProviders(
    <HashAlgorithmProvider>
      <MutationsPage />
    </HashAlgorithmProvider>,
    { path },
  );
}

async function chooseMutation(name: RegExp) {
  const radio = await screen.findByRole("radio", { name });
  await waitFor(() => {
    expect(radio.hasAttribute("disabled")).toBe(false);
  });
  fireEvent.click(radio);
}

const runMutation = () => {
  fireEvent.click(screen.getByRole("button", { name: "Run mutation" }));
};

beforeEach(() => {
  document.cookie = "coverage_csrf=test-csrf-token; path=/";
});

afterEach(() => {
  vi.unstubAllGlobals();
  document.cookie = "coverage_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/";
});

describe("MutationsPage", () => {
  it("shows a visitor what a mutation is, and asks the API for nothing but the session", async () => {
    serve({ "GET /api/me": signedOutMe });
    renderPage();
    const section = await screen.findByRole("region", { name: "Sign in to run mutations." });
    expect(
      within(section).getByText(/one controlled change to one metadata element/),
    ).toBeDefined();
    expect(within(section).getByText(/pick one of your containers/)).toBeDefined();
    expect(within(section).getByRole("link", { name: "Sign in" }).getAttribute("href")).toBe(
      "/sign-in?next=%2Fmutations",
    );
    expect(
      within(section).getByRole("link", { name: "Open the demonstration" }).getAttribute("href"),
    ).toBe("/");
    expect(screen.getByRole("note").textContent).toContain("Do not upload real case evidence.");
    expect(fetchMock.mock.calls.map(([input]) => requestPath(input))).toEqual(["/api/me"]);
  });

  it("shows the same state when the session expires while the page is open", async () => {
    serve({ [BUILT]: signedOut, [UPLOADED]: signedOut });
    renderPage();
    const section = await screen.findByRole("region", { name: "Sign in to run mutations." });
    expect(within(section).getByRole("link", { name: "Sign in" }).getAttribute("href")).toBe(
      "/sign-in?next=%2Fmutations",
    );
  });

  it("puts the hash algorithm in the page header under its visible label", async () => {
    serve();
    renderPage();
    const group = screen.getByRole("radiogroup", { name: "Hash algorithm" });
    expect(screen.getByText("Hash algorithm").id).toBe(group.getAttribute("aria-labelledby"));
    expect(within(group).getByRole<HTMLInputElement>("radio", { name: "SHA-256" }).checked).toBe(
      true,
    );
    // In the header: before the engraved line that ends it.
    const headerLine = screen.getAllByTestId("engraved-divider")[0];
    if (headerLine === undefined) throw new Error("The page has no engraved line");
    expect(group.compareDocumentPosition(headerLine) & Node.DOCUMENT_POSITION_FOLLOWING).toBe(
      Node.DOCUMENT_POSITION_FOLLOWING,
    );
    expect(screen.queryByRole("radiogroup", { name: "Signature form" })).toBeNull();
    await screen.findByRole("radio", { name: /^M1 / });
  });

  it("says a mutation needs a container and offers to add one", async () => {
    serve({ [BUILT]: containers([]), [UPLOADED]: containers([]) });
    renderPage();
    expect(await screen.findByText("No containers yet.")).toBeDefined();
    expect(screen.getByRole("link", { name: "Add container" }).getAttribute("href")).toBe(
      "/containers",
    );
  });

  it("lists the catalog with its protections and why a mutation does not apply", async () => {
    serve();
    renderPage();
    const m1 = await screen.findByRole("radio", { name: /^M1 Edit a value in primary metadata/ });
    expect(m1.closest("label")?.textContent).toContain(
      "Covered by: Primary metadata hash, SHA-256; Signature, detached CMS.",
    );
    const m3 = screen.getByRole("radio", { name: /^M3 Edit a value in secondary metadata/ });
    await waitFor(() => {
      expect(m3.hasAttribute("disabled")).toBe(true);
    });
    expect(m3.closest("label")?.textContent).toContain(
      "Not applicable: the container has no secondary metadata store.",
    );
    expect(
      screen.getByRole("radio", { name: /^M12 No change/ }).closest("label")?.textContent,
    ).toContain("Baseline: records a verdict, not counted in coverage.");
    // Newest source first; its digest in groups of four.
    expect(screen.getByLabelText<HTMLSelectElement>("Source container").value).toBe("12");
    expect(screen.getByText(/^abab abab/).className).toContain("type-code-sm");
  });

  it("takes the hash algorithm from the page header and the signature form from the source", async () => {
    serve({
      "GET /api/catalog?hash_algorithm=sha512&signature_form=cms": catalog("sha512", "cms"),
      "GET /api/catalog?hash_algorithm=sha512&signature_form=raw": catalog("sha512", "raw"),
      [UPLOADED]: containers([containerFixture({ id: 7, signature_form: "raw" })]),
      "GET /api/containers/7/applicability?hash_algorithm=sha512&signature_form=raw": {
        ...applicability,
        profile: { hash_algorithm: "sha512", signature_form: "raw" },
      },
    });
    renderPage("/mutations?hash=sha512");
    const m1 = await screen.findByRole("radio", { name: /^M1 / });
    expect(m1.closest("label")?.textContent).toContain("Primary metadata hash, SHA-512");

    fireEvent.change(screen.getByLabelText("Source container"), { target: { value: "7" } });
    await waitFor(() => {
      expect(
        calls("GET", "/api/containers/7/applicability?hash_algorithm=sha512&signature_form=raw"),
      ).toHaveLength(1);
    });
    expect(
      (await screen.findByRole("radio", { name: /^M1 / })).closest("label")?.textContent,
    ).toContain("Signature, raw");
  });

  it("edits a field, runs the chosen verifiers and shows the created runs", async () => {
    serve({
      "POST /api/mutations": () => json(created, 201),
      "GET /api/runs?mutation_id=21&limit=50&offset=0": {
        items: created.runs,
        total: 1,
        limit: 50,
        offset: 0,
      },
    });
    renderPage();
    await chooseMutation(/^M1 /);

    const fieldList = await screen.findByRole("region", { name: "Fields of information.turtle" });
    const [field] = within(fieldList).getAllByRole("radio");
    if (field === undefined) throw new Error("no field to choose");
    expect(field.closest("label")?.textContent).toContain(
      "http://aff4.org/Schema#originalFileName",
    );
    expect(field.closest("label")?.textContent).toContain("notes.txt");
    fireEvent.click(field);
    fireEvent.change(screen.getByLabelText("New value"), { target: { value: "changed.txt" } });

    // Automated verifiers that run in the service are chosen by default.
    expect(
      screen.getByRole<HTMLInputElement>("checkbox", { name: /Reference verifier/ }).checked,
    ).toBe(true);
    expect(screen.getByText(/the run waits for a manifest imported/)).toBeDefined();
    fireEvent.click(screen.getByRole("checkbox", { name: /factum-rs/ }));
    runMutation();

    expect(
      await screen.findByRole("heading", {
        name: "Mutation 21: M1 Edit a value in primary metadata",
      }),
    ).toBeDefined();
    expect(postedBody()).toEqual({
      source_container_id: 12,
      mutation: "M1",
      hash_algorithm: "sha256",
      signature_form: "cms",
      verifiers: ["reference", "factum-rs"],
      field_index: 0,
      new_value: "changed.txt",
    });
    const table = screen.getByRole("table", { name: "Created runs" });
    expect(table.textContent).toContain("Awaiting manual result");
    expect(table.textContent).toContain("Manually recorded");
    expect(screen.getByRole("link", { name: "Open runs" }).getAttribute("href")).toBe(
      "/runs?mutation_id=21",
    );
  });

  it("says what is missing before anything is sent", async () => {
    serve();
    renderPage();
    await screen.findByRole("radio", { name: /^M1 / });
    runMutation();
    expect(screen.getByText("Choose a mutation.")).toBeDefined();

    await chooseMutation(/^M1 /);
    await screen.findByRole("region", { name: "Fields of information.turtle" });
    fireEvent.click(screen.getByRole("checkbox", { name: /Reference verifier/ }));
    runMutation();
    expect(screen.getByText("Choose the field to edit.")).toBeDefined();
    expect(screen.getByText("Choose at least one verifier.")).toBeDefined();
    expect(calls("POST", "/api/mutations")).toHaveLength(0);
  });

  it("shows the api's message when it refuses the mutation", async () => {
    serve({
      "POST /api/mutations": () =>
        json(
          {
            error: {
              code: "mutation_invalid",
              message: "Preparing the mutation failed: the new value equals the current value.",
              details: null,
            },
          },
          422,
        ),
    });
    renderPage();
    await chooseMutation(/^M1 /);
    const [field] = within(
      await screen.findByRole("region", { name: "Fields of information.turtle" }),
    ).getAllByRole("radio");
    if (field === undefined) throw new Error("no field to choose");
    fireEvent.click(field);
    runMutation();
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("The mutation did not run.");
    expect(alert.textContent).toContain(
      "Preparing the mutation failed: the new value equals the current value.",
    );
  });

  it("checks a new digest and sends it with the profile's algorithm", async () => {
    serve({ "POST /api/mutations": () => json({ ...created, runs: [] }, 201) });
    renderPage();
    await chooseMutation(/^M5 /);
    const digest = screen.getByLabelText("New SHA-256 digest");
    fireEvent.change(digest, { target: { value: "xyz" } });
    runMutation();
    expect(
      screen.getByText("Enter 64 lowercase hex characters, or leave the field empty."),
    ).toBeDefined();

    fireEvent.change(digest, { target: { value: "0f".repeat(32) } });
    runMutation();
    await screen.findByRole("heading", { name: /^Mutation 21/ });
    expect(postedBody()).toMatchObject({
      mutation: "M5",
      algorithm: "sha256",
      new_value: "0f".repeat(32),
    });
  });

  it("sends the byte offset and XOR mask of an evidence edit", async () => {
    serve({ "POST /api/mutations": () => json({ ...created, runs: [] }, 201) });
    renderPage();
    await chooseMutation(/^M11 /);
    fireEvent.change(screen.getByLabelText("XOR mask"), { target: { value: "256" } });
    runMutation();
    expect(
      screen.getByText("Enter a whole number from 1 to 255, or leave the field empty."),
    ).toBeDefined();

    fireEvent.change(screen.getByLabelText("Byte offset"), { target: { value: "3" } });
    fireEvent.change(screen.getByLabelText("XOR mask"), { target: { value: "255" } });
    runMutation();
    await screen.findByRole("heading", { name: /^Mutation 21/ });
    expect(postedBody()).toMatchObject({ mutation: "M11", offset: 3, xor_mask: 255 });
    expect(screen.getByText("No verifier was chosen, so no run was created.")).toBeDefined();
  });
});
