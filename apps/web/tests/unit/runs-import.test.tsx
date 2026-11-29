/**
 * Importing manifests made outside the service (PRD F6, ADR 0006). API answers
 * and manifests are fixtures shaped like the api's schemas, not real runs.
 */
import { fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { RunSetOut } from "../../src/api/run-sets";
import { ImportPanel } from "../../src/components/runs/ImportPanel";
import { routeFetch } from "./api-fixtures";
import { json, renderWithProviders, requestPath } from "./render-with-providers";

const runSet: RunSetOut = {
  id: 3,
  name: "Fixture run set",
  is_demo: false,
  created_at: "2026-11-27T07:00:00Z",
  plan: {
    sources: [{ signature_form: "cms", container_id: 12, digest: "ab".repeat(32) }],
    profiles: [{ hash_algorithm: "sha256", signature_form: "cms" }],
    mutations: ["M1", "M12"],
    verifiers: [{ key: "aff4-forensic", version: "0.1.2", mode: "automated", in_service: false }],
    skipped: [],
  },
  run_count: 2,
  status_counts: { awaiting_import: 2 },
};

const plan = {
  run_set_id: 3,
  items: [
    {
      run_id: 60,
      verifier: "aff4-forensic",
      verifier_version: "0.1.2",
      profile: { hash_algorithm: "sha256", signature_form: "cms" },
      recipe: { mutation: "M1" },
      source_digest: "ab".repeat(32),
      mutated_digest: "cd".repeat(32),
    },
  ],
};

const manifests = [{ mutation: "M1", verifier: "aff4-forensic" }, { mutation: "M12" }];

let fetchMock: ReturnType<typeof routeFetch>;

function serve(routes: Record<string, unknown>) {
  fetchMock = routeFetch(routes);
  vi.stubGlobal("fetch", fetchMock);
}

function manifestsFile(text: string, size?: number): File {
  const file = new File([text], "manifests.json", { type: "application/json" });
  if (size !== undefined) Object.defineProperty(file, "size", { value: size });
  return file;
}

function upload(file: File) {
  fireEvent.change(screen.getByLabelText("Manifests file"), { target: { files: [file] } });
  fireEvent.click(screen.getByRole("button", { name: "Import manifests" }));
}

beforeEach(() => {
  document.cookie = "coverage_csrf=test-csrf-token; path=/";
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  document.cookie = "coverage_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/";
});

describe("ImportPanel", () => {
  it("explains the steps and the 4 MB limit", () => {
    serve({});
    renderWithProviders(<ImportPanel runSet={runSet} />);
    expect(
      screen.getByRole("heading", { name: "Import manifests for Fixture run set" }),
    ).toBeDefined();
    expect(screen.getByText(/2 runs of this run set wait for a manifest/)).toBeDefined();
    expect(
      screen.getByText(
        "uv run coverage-lab execute-plan plan.json sources --output manifests.json",
      ),
    ).toBeDefined();
    expect(
      screen.getByText(
        "The file is read in this browser and sent as JSON, so it must stay under 4.0 MB.",
      ),
    ).toBeDefined();
    expect(screen.getByRole("button", { name: "Download source (Detached CMS)" })).toBeDefined();
  });

  it("downloads the import plan and names the file in the command", async () => {
    serve({ "GET /api/run-sets/3/import-plan": plan });
    const click = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(() => undefined);
    // jsdom has no object URLs; this stand-in keeps everything else of URL.
    vi.stubGlobal(
      "URL",
      class extends URL {
        static override createObjectURL = vi.fn(() => "blob:fixture");
        static override revokeObjectURL = vi.fn();
      },
    );
    renderWithProviders(<ImportPanel runSet={runSet} />);
    fireEvent.click(screen.getByRole("button", { name: "Download import plan" }));
    await waitFor(() => {
      expect(click).toHaveBeenCalledTimes(1);
    });
    expect((click.mock.contexts[0] as HTMLAnchorElement).download).toBe(
      "import-plan-run-set-3.json",
    );
    expect(
      await screen.findByText(
        "uv run coverage-lab execute-plan import-plan-run-set-3.json sources --output manifests.json",
      ),
    ).toBeDefined();
    expect(screen.getByText(/lists 1 run\./)).toBeDefined();
  });

  it("reads manifests.json in the browser and sends it as JSON", async () => {
    serve({ "POST /api/run-sets/3/imports": { run_set_id: 3, imported: [] } });
    renderWithProviders(<ImportPanel runSet={runSet} />);
    upload(manifestsFile(JSON.stringify({ manifests })));
    expect(await screen.findByText(/^Imported 0 runs\./)).toBeDefined();
    const call = fetchMock.mock.calls.find(
      ([input, init]) =>
        init?.method === "POST" && requestPath(input) === "/api/run-sets/3/imports",
    );
    const body = call?.[1]?.body;
    if (typeof body !== "string") throw new Error("the import sent no JSON body");
    expect(JSON.parse(body)).toEqual({ manifests });
  });

  it("lists the reason for every manifest the api refused", async () => {
    serve({
      "POST /api/run-sets/3/imports": () =>
        json(
          {
            error: {
              code: "import_rejected",
              message: "Importing the manifests failed: 1 of 2 were refused, so none was stored.",
              details: {
                problems: [
                  {
                    index: 1,
                    reason: "no run of aff4-forensic for M12 under sha256/cms waits for an import",
                  },
                ],
              },
            },
          },
          422,
        ),
    });
    renderWithProviders(<ImportPanel runSet={runSet} />);
    upload(manifestsFile(JSON.stringify({ manifests })));

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("Importing the manifests failed.");
    expect(alert.textContent).toContain("1 of 2 were refused, so none was stored.");
    const refused = screen.getByRole("list", { name: "Refused manifests" });
    expect(refused.textContent).toBe(
      "manifests[1]: no run of aff4-forensic for M12 under sha256/cms waits for an import",
    );
  });

  it("refuses a file over 4 MB before reading it", () => {
    serve({});
    renderWithProviders(<ImportPanel runSet={runSet} />);
    upload(manifestsFile("{}", 4 * 1024 * 1024 + 1));
    expect(screen.getByText("The file is 4.1 MB; the limit is 4.0 MB.")).toBeDefined();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("says when the file is not what execute-plan writes", async () => {
    serve({});
    renderWithProviders(<ImportPanel runSet={runSet} />);
    upload(manifestsFile("not json"));
    expect((await screen.findByRole("alert")).textContent).toContain(
      "The file is not JSON. Choose the manifests file that execute-plan wrote.",
    );
    upload(manifestsFile(JSON.stringify({ runs: [] })));
    expect((await screen.findByRole("alert")).textContent).toContain(
      'The file has no "manifests" list.',
    );
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
