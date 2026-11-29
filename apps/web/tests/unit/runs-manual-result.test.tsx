/**
 * Recording a manual result (PRD F6): download the mutated container, record
 * the verdict, the verifier version, a note and a screenshot or log through
 * the two-step evidence upload. API answers are fixtures, not real results.
 */
import { fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ManifestOut, RunDetailOut, RunOut } from "../../src/api/runs";
import { RunDetail } from "../../src/components/runs/RunDetail";
import { routeFetch } from "./api-fixtures";
import { FakeXhr } from "./fake-xhr";
import { json, renderWithProviders, requestPath } from "./render-with-providers";

const FACTUM = {
  key: "factum-rs",
  display_name: "factum-rs",
  version: "2.6.0",
  mode: "manual",
} as const;

const waitingRun: RunOut = {
  id: 43,
  run_set_id: null,
  mutation_id: 7,
  catalog_id: "M3",
  verifier: FACTUM,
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
  created_at: "2026-11-27T08:00:00Z",
  queued_at: null,
  started_at: null,
  finished_at: null,
};

const recordedManifest: ManifestOut = {
  manifest_version: 1,
  spec_revision: "AFF4-L Standard v1.0-ALPHA, Revision 1, September 2026",
  mutation: "M3",
  recipe: {},
  recipe_digest: "aa".repeat(32),
  source_digest: "ab".repeat(32),
  container_digest: "cd".repeat(32),
  verifier: "factum-rs",
  verifier_name: "factum-rs",
  verifier_version: "2.6.0",
  mode: "manual",
  profile: { hash_algorithm: "sha256", signature_form: "cms" },
  capability_confirmed: false,
  support: "unknown",
  verdict: "valid",
  result: "missed",
  baseline_verdict: null,
  openssl_version: null,
  commands: [],
  exit_code: null,
  output: "Fixture note.",
  output_truncated: false,
  duration_ms: 0,
  sandboxed: false,
  manual: true,
  signature_forms: [],
  checks: [],
  details: {},
  error: null,
  started_at: "2026-11-27T08:05:00Z",
  finished_at: "2026-11-27T08:05:00Z",
};

const waitingDetail: RunDetailOut = { ...waitingRun, manifest: null, attachment: null };
const recordedDetail: RunDetailOut = {
  ...waitingRun,
  status: "finished",
  sandboxed: false,
  result: "missed",
  finished_at: "2026-11-27T08:05:00Z",
  manifest: recordedManifest,
  attachment: {
    sha256: "ef".repeat(32),
    size: 2048,
    content_type: "image/png",
    created_at: "2026-11-27T08:05:00Z",
  },
};

const ticket = {
  upload_id: 9,
  upload_url: "/api/storage/local/fixture-upload-token",
  method: "PUT",
  headers: { "Content-Type": "image/png" },
  max_bytes: 5 * 1024 * 1024,
  expires_at: "2999-01-01T00:00:00Z",
};

let fetchMock: ReturnType<typeof routeFetch>;

/** Serves the run as waiting until a manual result is recorded, then as `recorded`. */
function serve(routes: Record<string, unknown>, recorded: RunDetailOut = recordedDetail) {
  let current = waitingDetail;
  fetchMock = routeFetch({
    "GET /api/runs/43": () => json(current),
    "POST /api/runs/43/manual-result": () => {
      current = recorded;
      return json(recorded);
    },
    ...routes,
  });
  vi.stubGlobal("fetch", fetchMock);
}

function bodyOf(method: string, path: string): unknown {
  const call = fetchMock.mock.calls.find(
    ([input, init]) =>
      (init?.method ?? "GET").toUpperCase() === method && requestPath(input) === path,
  );
  if (call === undefined) throw new Error(`${method} ${path} was not called`);
  const body = call[1]?.body;
  return typeof body === "string" ? (JSON.parse(body) as unknown) : body;
}

function fileOf(name: string, type: string, size: number): File {
  const file = new File([new Uint8Array([0x89, 0x50, 0x4e, 0x47])], name, { type });
  Object.defineProperty(file, "size", { value: size });
  return file;
}

async function renderWaiting() {
  renderWithProviders(<RunDetail run={waitingRun} />);
  await screen.findByRole("heading", { name: "Record the manual result" });
}

function fill(version: string) {
  fireEvent.click(screen.getByRole("radio", { name: "Valid" }));
  fireEvent.change(screen.getByLabelText("Verifier version shown"), {
    target: { value: version },
  });
}

/** The evidence PUT to the signed URL, sent with XMLHttpRequest for its upload progress. */
async function nextXhr(): Promise<FakeXhr> {
  await waitFor(() => {
    expect(FakeXhr.instances).toHaveLength(1);
  });
  const request = FakeXhr.instances[0];
  if (request === undefined) throw new Error("no upload request");
  return request;
}

beforeEach(() => {
  document.cookie = "coverage_csrf=test-csrf-token; path=/";
  vi.stubGlobal("XMLHttpRequest", FakeXhr);
  FakeXhr.reset();
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  document.cookie = "coverage_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/";
});

describe("ManualResultForm", () => {
  it("says what is missing before anything is sent", async () => {
    serve({});
    await renderWaiting();
    expect(screen.getByText(/This verifier is run by hand/)).toBeDefined();
    fireEvent.click(screen.getByRole("button", { name: "Record result" }));
    expect(screen.getByText("Choose the verdict the verifier showed.")).toBeDefined();
    expect(screen.getByText("Enter the version the verifier showed.")).toBeDefined();
    expect(screen.getByLabelText("Verifier version shown").getAttribute("aria-invalid")).toBe(
      "true",
    );
    expect(fetchMock.mock.calls.filter(([, init]) => init?.method === "POST")).toHaveLength(0);
  });

  it("refuses evidence over 5 MB or of another type in the browser", async () => {
    serve({});
    await renderWaiting();
    const input = screen.getByLabelText("Screenshot or log");
    fireEvent.change(input, {
      target: { files: [fileOf("shot.png", "image/png", 6 * 1024 * 1024)] },
    });
    expect(screen.getByText("The file is 6.0 MB; the limit is 5.0 MB.")).toBeDefined();
    fireEvent.change(input, { target: { files: [fileOf("report.pdf", "application/pdf", 100)] } });
    expect(screen.getByText("Attach a PNG or JPEG screenshot or a plain text log.")).toBeDefined();
  });

  it("uploads the evidence through the signed URL, then records the result", async () => {
    serve({
      "POST /api/runs/43/evidence-uploads": () => json(ticket, 201),
    });
    await renderWaiting();
    fill(" 2.6.0 ");
    fireEvent.change(screen.getByLabelText("Note"), { target: { value: "Fixture note." } });
    const evidence = fileOf("shot.png", "image/png", 2048);
    fireEvent.change(screen.getByLabelText("Screenshot or log"), {
      target: { files: [evidence] },
    });
    fireEvent.click(screen.getByRole("button", { name: "Record result" }));

    // The file goes straight to the signed URL, with the ticket's headers and progress.
    const put = await nextXhr();
    expect(put.method).toBe("PUT");
    expect(put.url).toBe(`${window.location.origin}/api/storage/local/fixture-upload-token`);
    expect(put.headers).toEqual({ "Content-Type": "image/png" });
    expect(put.body).toBe(evidence);
    put.progress(1024, 2048);
    expect(
      (await screen.findByRole<HTMLProgressElement>("progressbar", { name: "Upload progress" }))
        .value,
    ).toBe(1024);
    expect(screen.getByText("1.0 KB of 2.0 KB sent (50%)")).toBeDefined();
    expect(
      fetchMock.mock.calls.some(([input]) => requestPath(input).includes("manual-result")),
    ).toBe(false);
    put.respond(204);

    // The detail now shows the recorded result, marked as manually recorded.
    expect(await screen.findByText("Missed")).toBeDefined();
    expect(screen.getByRole("list", { name: "Flags" }).textContent).toContain("Manually recorded");
    expect(screen.getByRole("button", { name: "Download screenshot or log" })).toBeDefined();
    expect(bodyOf("POST", "/api/runs/43/evidence-uploads")).toEqual({
      file_name: "shot.png",
      size: 2048,
      content_type: "image/png",
    });
    expect(bodyOf("POST", "/api/runs/43/manual-result")).toEqual({
      verdict: "valid",
      tool_version: "2.6.0",
      note: "Fixture note.",
      evidence_upload_id: 9,
    });
  });

  it("records a result without evidence in one request", async () => {
    serve({}, { ...recordedDetail, attachment: null });
    await renderWaiting();
    fill("2.6.0");
    fireEvent.click(screen.getByRole("button", { name: "Record result" }));
    expect(await screen.findByText("Missed")).toBeDefined();
    expect(bodyOf("POST", "/api/runs/43/manual-result")).toEqual({
      verdict: "valid",
      tool_version: "2.6.0",
      note: "",
      evidence_upload_id: null,
    });
    expect(fetchMock.mock.calls.some(([input]) => requestPath(input).includes("evidence"))).toBe(
      false,
    );
  });

  it("names the step that failed and offers to record again", async () => {
    serve({
      "POST /api/runs/43/evidence-uploads": () => json(ticket, 201),
    });
    await renderWaiting();
    fill("2.6.0");
    fireEvent.change(screen.getByLabelText("Screenshot or log"), {
      target: { files: [fileOf("shot.png", "image/png", 2048)] },
    });
    fireEvent.click(screen.getByRole("button", { name: "Record result" }));
    (await nextXhr()).respond(500);

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("Sending the screenshot or log failed.");
    expect(alert.textContent).toContain("The storage answered HTTP 500.");
    expect(screen.getAllByRole("button", { name: "Record result" })).toHaveLength(2);
  });

  it("shows the api's reason when it refuses the result", async () => {
    serve({
      "POST /api/runs/43/manual-result": () =>
        json(
          {
            error: {
              code: "run_state",
              message: "This run is not waiting for a manual result.",
              details: null,
            },
          },
          409,
        ),
    });
    await renderWaiting();
    fill("2.6.0");
    fireEvent.click(screen.getByRole("button", { name: "Record result" }));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("Recording the result failed.");
    expect(alert.textContent).toContain("This run is not waiting for a manual result.");
  });

  it("downloads the mutated container through a signed URL", async () => {
    const click = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(() => undefined);
    serve({
      "GET /api/mutations/7": {
        id: 7,
        catalog_id: "M3",
        title: "Edit a value in secondary metadata",
        source_container_id: 12,
        mutated_container_id: 13,
        profile: { hash_algorithm: "sha256", signature_form: "cms" },
        recipe: {},
        recipe_digest: "aa".repeat(32),
        changed_members: ["information.turtle.2"],
        created_at: "2026-11-27T08:00:00Z",
      },
      "GET /api/containers/13/download": {
        url: "/api/storage/local/fixture-download-token",
        method: "GET",
        file_name: "container-13-cdcdcdcdcdcd.aff4l",
        expires_at: "2999-01-01T00:00:00Z",
      },
    });
    await renderWaiting();
    fireEvent.click(screen.getByRole("button", { name: "Download mutated container" }));
    await waitFor(() => {
      expect(click).toHaveBeenCalledTimes(1);
    });
    const anchor = click.mock.contexts[0] as HTMLAnchorElement;
    expect(anchor.href).toBe(`${window.location.origin}/api/storage/local/fixture-download-token`);
    expect(anchor.download).toBe("container-13-cdcdcdcdcdcd.aff4l");
  });

  it("refuses a download link to another origin", async () => {
    const click = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(() => undefined);
    serve({
      "GET /api/mutations/7": {
        id: 7,
        catalog_id: "M3",
        title: "Edit a value in secondary metadata",
        source_container_id: 12,
        mutated_container_id: 13,
        profile: { hash_algorithm: "sha256", signature_form: "cms" },
        recipe: {},
        recipe_digest: "aa".repeat(32),
        changed_members: [],
        created_at: "2026-11-27T08:00:00Z",
      },
      "GET /api/containers/13/download": {
        url: "https://elsewhere.example/file",
        method: "GET",
        file_name: "container-13.aff4l",
        expires_at: "2999-01-01T00:00:00Z",
      },
    });
    await renderWaiting();
    fireEvent.click(screen.getByRole("button", { name: "Download mutated container" }));
    expect((await screen.findByRole("alert")).textContent).toContain(
      "Downloading the mutated container failed",
    );
    expect(click).not.toHaveBeenCalled();
  });
});
