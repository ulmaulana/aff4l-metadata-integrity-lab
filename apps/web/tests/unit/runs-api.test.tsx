/** Helpers of the runs module and the runs components. Values are fixtures. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  ManualResultFailure,
  evidenceContentType,
  evidenceProblem,
  recordManualResult,
  runsPath,
  type ManifestOut,
  type RunOut,
} from "../../src/api/runs";
import { failedStep } from "../../src/components/runs/RunDetail";
import {
  hasFilters,
  parseRunFilters,
  writeRunFilters,
} from "../../src/components/runs/RunFilterBar";
import { readManifestsFile } from "../../src/api/run-sets";
import { profileLabel } from "../../src/components/run-sets/profile";
import {
  runFlags,
  runName,
  runStatusWord,
  sandboxWord,
} from "../../src/components/runs/run-format";
import { formatDuration } from "../../src/lib/format";
import { routeFetch } from "./api-fixtures";
import { json } from "./render-with-providers";

const run: RunOut = {
  id: 43,
  run_set_id: null,
  mutation_id: 7,
  catalog_id: "M3",
  verifier: { key: "factum-rs", display_name: "factum-rs", version: "2.6.0", mode: "manual" },
  profile: { hash_algorithm: "sha512", signature_form: "raw" },
  status: "finished",
  manual: true,
  imported: false,
  sandboxed: false,
  result: "missed",
  baseline_verdict: null,
  capability_confirmed: false,
  requested_by_owner: true,
  rerun_of_id: null,
  created_at: "2026-11-27T08:00:00Z",
  queued_at: null,
  started_at: null,
  finished_at: "2026-11-27T08:05:00Z",
};

function manifest(overrides: Partial<ManifestOut>): ManifestOut {
  return {
    manifest_version: 1,
    spec_revision: "AFF4-L Standard v1.0-ALPHA, Revision 1, September 2026",
    mutation: "M1",
    recipe: {},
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
    verdict: "error",
    result: "error",
    baseline_verdict: null,
    openssl_version: null,
    commands: [],
    exit_code: null,
    output: "",
    output_truncated: false,
    duration_ms: 5,
    sandboxed: false,
    manual: false,
    signature_forms: [],
    checks: [],
    details: {},
    error: "Fixture: RuntimeError: the adapter failed.",
    started_at: "2026-11-27T08:00:01Z",
    finished_at: "2026-11-27T08:00:02Z",
    ...overrides,
  };
}

describe("run formatting", () => {
  it("writes durations with a space before the unit", () => {
    expect(formatDuration(0)).toBe("0 ms");
    expect(formatDuration(412)).toBe("412 ms");
    expect(formatDuration(1800)).toBe("1.8 s");
    expect(formatDuration(60_000)).toBe("60.0 s");
    expect(() => formatDuration(-1)).toThrow(RangeError);
  });

  it("names a run with its flags for assistive technology", () => {
    expect(runFlags(run)).toEqual(["Manually recorded", "Capability unconfirmed"]);
    expect(runName(run)).toBe(
      "run 43, M3 on factum-rs 2.6.0, manually recorded, capability unconfirmed",
    );
    expect(profileLabel(run.profile)).toBe("SHA-512 · Raw signature");
  });

  it("always has a word for a run's state", () => {
    expect(runStatusWord(run)).toBe("Missed");
    expect(runStatusWord({ ...run, result: null, baseline_verdict: "invalid" })).toBe("Invalid");
    expect(runStatusWord({ ...run, status: "awaiting_manual", result: null })).toBe(
      "Awaiting manual result",
    );
  });

  it("names the failed step of a run that ended in Error", () => {
    expect(failedStep(manifest({}))).toEqual({
      step: "Run of Reference verifier 1.0.0",
      exitCode: undefined,
      detail: "Fixture: RuntimeError: the adapter failed.",
    });
    const timedOut = failedStep(
      manifest({
        error: null,
        commands: [
          {
            argv: ["C:\\tools\\openssl.exe", "cms"],
            exit_code: null,
            output: "",
            output_truncated: false,
            duration_ms: 60_000,
            timed_out: true,
            sandboxed: false,
          },
        ],
      }),
    );
    expect(timedOut).toEqual({
      step: "Command openssl.exe cms",
      exitCode: undefined,
      detail: "The command timed out.",
    });
  });
});

describe("run filters", () => {
  it("builds the list path from the filters, leaving unset ones out", () => {
    expect(runsPath({}, 50, 0)).toBe("/api/runs?limit=50&offset=0");
    expect(runsPath({ result: "missed", verifier: "reference", runSetId: 3 }, 50, 100)).toBe(
      "/api/runs?result=missed&verifier=reference&run_set_id=3&limit=50&offset=100",
    );
  });

  it("reads filters from the URL and ignores unknown values", () => {
    expect(
      parseRunFilters(
        new URLSearchParams("result=missed&mutation=M12&run_set=3&verifier=aff4-forensic"),
      ),
    ).toEqual({
      result: "missed",
      verifier: "aff4-forensic",
      mutation: "M12",
      runSetId: 3,
      mutationId: undefined,
    });
    const ignored = parseRunFilters(
      new URLSearchParams("result=valid&mutation=M13&run_set=0&mutation_id=-1&verifier=a%20b"),
    );
    expect(hasFilters(ignored)).toBe(false);
  });

  it("writes filters into the URL and keeps the hash algorithm", () => {
    const written = writeRunFilters(new URLSearchParams("hash=sha512&result=missed"), {
      mutationId: 21,
    });
    expect(written.toString()).toBe("hash=sha512&mutation_id=21");
  });

  it("filters baseline runs by their verdict (valid, invalid, error)", () => {
    expect(runsPath({ baselineVerdict: "invalid", mutation: "M12" }, 50, 0)).toBe(
      "/api/runs?baseline_verdict=invalid&mutation=M12&limit=50&offset=0",
    );
    expect(parseRunFilters(new URLSearchParams("baseline=error")).baselineVerdict).toBe("error");
    expect(parseRunFilters(new URLSearchParams("baseline=missed")).baselineVerdict).toBeUndefined();
    expect(
      writeRunFilters(new URLSearchParams("hash=sha256"), { baselineVerdict: "valid" }).toString(),
    ).toBe("hash=sha256&baseline=valid");
  });
});

describe("run flags", () => {
  it("flags an examiner's re-run through a share link", () => {
    const rerun = { ...run, requested_by_owner: false, rerun_of_id: 31 };
    expect(runFlags(rerun)).toContain("Requested through a share link");
    expect(runName(rerun)).toContain("requested through a share link");
  });

  it("says whether the manifest records a sandbox, and nothing before there is one", () => {
    expect(sandboxWord(run)).toBe("Not sandboxed");
    expect(sandboxWord({ sandboxed: null })).toBeNull();
    expect(sandboxWord({ sandboxed: true })).toBe("Sandboxed");
  });
});

describe("manual result evidence", () => {
  it("accepts PNG, JPEG and plain text, by type or by extension", () => {
    expect(evidenceContentType({ name: "a.png", type: "image/png" })).toBe("image/png");
    expect(evidenceContentType({ name: "a.jpeg", type: "" })).toBe("image/jpeg");
    expect(evidenceContentType({ name: "verifier.log", type: "" })).toBe("text/plain");
    expect(evidenceContentType({ name: "a.pdf", type: "application/pdf" })).toBeNull();
    expect(evidenceContentType({ name: "a.bin", type: "" })).toBeNull();
    expect(evidenceProblem(new File([], "empty.txt", { type: "text/plain" }))).toBe(
      "The file is empty.",
    );
  });
});

describe("recordManualResult", () => {
  let fetchMock: ReturnType<typeof routeFetch>;

  beforeEach(() => {
    document.cookie = "coverage_csrf=test-csrf-token; path=/";
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    document.cookie = "coverage_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/";
  });

  it("names the prepare step when the api refuses the upload", async () => {
    fetchMock = routeFetch({
      "POST /api/runs/43/evidence-uploads": () =>
        json(
          {
            error: {
              code: "too_many_uploads",
              message: "Starting the upload failed: 5 uploads are already open.",
              details: null,
            },
          },
          409,
        ),
    });
    vi.stubGlobal("fetch", fetchMock);
    const steps: string[] = [];
    const attempt = recordManualResult(
      43,
      {
        verdict: "invalid",
        toolVersion: "2.6.0",
        note: "",
        evidence: new File(["fixture log"], "verifier.log", { type: "" }),
      },
      { onStep: (step) => steps.push(step) },
    );
    await expect(attempt).rejects.toEqual(
      new ManualResultFailure("prepare", "Starting the upload failed: 5 uploads are already open."),
    );
    expect(steps).toEqual(["prepare"]);
    const body = fetchMock.mock.calls[0]?.[1]?.body;
    if (typeof body !== "string") throw new Error("the upload start sent no JSON body");
    expect(JSON.parse(body)).toEqual({
      file_name: "verifier.log",
      size: 11,
      content_type: "text/plain",
    });
  });

  it("asks for a sign-in when the CSRF cookie is missing", async () => {
    document.cookie = "coverage_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/";
    vi.stubGlobal("fetch", routeFetch({}));
    await expect(
      recordManualResult(43, { verdict: "valid", toolVersion: "1", note: "", evidence: null }),
    ).rejects.toMatchObject({ step: "record", message: "Sign in to record results." });
  });
});

describe("readManifestsFile", () => {
  it("reads the file execute-plan writes", async () => {
    const file = new File([JSON.stringify({ manifests: [{ mutation: "M1" }] })], "manifests.json");
    await expect(readManifestsFile(file)).resolves.toEqual([{ mutation: "M1" }]);
  });

  it("refuses an empty or oversized file", async () => {
    await expect(readManifestsFile(new File([], "manifests.json"))).rejects.toThrow(
      "The file is empty.",
    );
    const large = new File(["{}"], "manifests.json");
    Object.defineProperty(large, "size", { value: 5 * 1024 * 1024 });
    await expect(readManifestsFile(large)).rejects.toThrow(
      "The file is 5.0 MB; the limit is 4.0 MB.",
    );
  });
});
