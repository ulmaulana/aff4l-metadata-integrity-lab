import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  CONTAINER_UPLOAD_LIMIT,
  PENDING_UPLOADS_NOTE,
  UploadFailure,
  parseUploadTicket,
  uploadContainer,
} from "../../src/api/uploads";
import { FakeXhr } from "./fake-xhr";
import { resolveSignedUrl } from "../../src/api/client";

const STORAGE = "https://abcdefgh.supabase.co";
const fetchMock = vi.fn<typeof fetch>();

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function ticket(overrides: Record<string, unknown> = {}) {
  return {
    upload_id: "u-1",
    upload_url: "/api/storage/uploads/u-1",
    method: "PUT",
    headers: { "Content-Type": "application/octet-stream", "x-upsert": "false" },
    max_bytes: CONTAINER_UPLOAD_LIMIT,
    expires_at: new Date(Date.now() + 60_000).toISOString(),
    ...overrides,
  };
}

// Fixture answer of the complete step; not a real container.
const recorded = {
  id: 7,
  display_name: "upload-test.aff4",
  digest: "ab".repeat(32),
  size: 2048,
};

function fileOfSize(size: number, name = "upload-test.aff4"): File {
  const file = new File([new Uint8Array(Math.min(size, 16))], name);
  Object.defineProperty(file, "size", { value: size });
  return file;
}

function requestedPaths(): string[] {
  return fetchMock.mock.calls.map(([input]) =>
    typeof input === "string" ? input : input instanceof URL ? input.pathname : input.url,
  );
}

async function nextXhr(): Promise<FakeXhr> {
  await vi.waitFor(() => {
    expect(FakeXhr.instances).toHaveLength(1);
  });
  const request = FakeXhr.instances[0];
  if (request === undefined) throw new Error("no upload request");
  return request;
}

beforeEach(() => {
  vi.stubGlobal("fetch", fetchMock);
  vi.stubGlobal("XMLHttpRequest", FakeXhr);
  FakeXhr.reset();
  document.cookie = "coverage_csrf=csrf-token; path=/";
});

afterEach(() => {
  vi.unstubAllGlobals();
  fetchMock.mockReset();
  document.cookie = "coverage_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/";
});

describe("resolveSignedUrl", () => {
  it("accepts this origin under /api/ and the configured storage origin", () => {
    expect(resolveSignedUrl("/api/storage/uploads/u-1", "").href).toBe(
      `${window.location.origin}/api/storage/uploads/u-1`,
    );
    expect(
      resolveSignedUrl(`${STORAGE}/storage/v1/object/upload/sign/x?token=t`, STORAGE).origin,
    ).toBe(STORAGE);
  });

  it.each([
    [`${STORAGE}/storage/v1/object/upload/sign/x`, ""],
    ["https://evil.example/upload", STORAGE],
    ["/\\evil.example/upload", STORAGE],
    ["/not-api/upload", STORAGE],
    ["http://abcdefgh.supabase.co/upload", "http://abcdefgh.supabase.co"],
    ["https://user:pw@abcdefgh.supabase.co/upload", STORAGE],
  ])("rejects %j with storage origin %j", (raw, storage) => {
    expect(() => resolveSignedUrl(raw, storage)).toThrow(TypeError);
  });
});

describe("parseUploadTicket", () => {
  it("reads a valid ticket", () => {
    const parsed = parseUploadTicket(ticket({ upload_id: 42, method: "put" }), "");
    expect(parsed.uploadId).toBe("42");
    expect(parsed.method).toBe("PUT");
    expect(parsed.headers).toEqual({
      "Content-Type": "application/octet-stream",
      "x-upsert": "false",
    });
    expect(parsed.maxBytes).toBe(CONTAINER_UPLOAD_LIMIT);
  });

  it.each([
    [{ upload_id: "" }],
    [{ upload_url: 5 }],
    [{ method: "DELETE" }],
    [{ headers: { "Content-Type": 1 } }],
    [{ headers: ["a"] }],
    [{ max_bytes: 0 }],
    [{ max_bytes: 1.5 }],
    [{ expires_at: "soon" }],
  ])("rejects a ticket with %j", (overrides) => {
    expect(() => parseUploadTicket(ticket(overrides), "")).toThrow(TypeError);
  });
});

describe("uploadContainer", () => {
  it("prepares, sends with the ticket's method and headers only, then completes", async () => {
    fetchMock.mockResolvedValueOnce(json(ticket())).mockResolvedValueOnce(json(recorded, 201));
    const steps: string[] = [];
    const progress: [number, number][] = [];

    const done = uploadContainer(fileOfSize(2048), {
      storageOrigin: "",
      onStep: (step) => steps.push(step),
      onProgress: ({ sent, total }) => progress.push([sent, total]),
    });
    const request = await nextXhr();
    expect(request.method).toBe("PUT");
    expect(request.url).toBe(`${window.location.origin}/api/storage/uploads/u-1`);
    expect(request.headers).toEqual({
      "Content-Type": "application/octet-stream",
      "x-upsert": "false",
    });
    expect(request.headers).not.toHaveProperty("X-CSRF-Token");
    request.progress(1024, 2048);
    request.respond(200);

    await expect(done).resolves.toEqual(recorded);
    expect(steps).toEqual(["prepare", "send", "check"]);
    expect(progress).toEqual([
      [0, 2048],
      [1024, 2048],
      [2048, 2048],
    ]);
    expect(requestedPaths()).toEqual([
      "/api/containers/uploads",
      "/api/containers/uploads/u-1/complete",
    ]);
    const [, startInit] = fetchMock.mock.calls[0] ?? [];
    expect(startInit?.method).toBe("POST");
    expect(new Headers(startInit?.headers).get("X-CSRF-Token")).toBe("csrf-token");
    // UploadStart: the file name is for display only, the size is checked against the quota.
    expect(startInit?.body).toBe('{"file_name":"upload-test.aff4","size":2048}');
  });

  it("sends to the storage origin when the build allows it", async () => {
    const signed = `${STORAGE}/storage/v1/object/upload/sign/containers/u-1?token=t`;
    fetchMock
      .mockResolvedValueOnce(json(ticket({ upload_url: signed })))
      .mockResolvedValueOnce(json(recorded));
    const done = uploadContainer(fileOfSize(2048), { storageOrigin: STORAGE });
    const request = await nextXhr();
    expect(request.url).toBe(signed);
    request.respond(200);
    await expect(done).resolves.toMatchObject({ id: 7 });
  });

  it("refuses a file over 25 MB before contacting the api", async () => {
    const error = await uploadContainer(fileOfSize(CONTAINER_UPLOAD_LIMIT + 1)).catch(
      (caught: unknown) => caught,
    );
    expect(error).toBeInstanceOf(UploadFailure);
    expect((error as UploadFailure).step).toBe("prepare");
    expect((error as UploadFailure).message).toBe("The file is 25.1 MB; the limit is 25.0 MB.");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("refuses an empty file", async () => {
    await expect(uploadContainer(fileOfSize(0))).rejects.toThrow("The file is empty.");
  });

  it("respects a smaller limit from the api", async () => {
    fetchMock.mockResolvedValueOnce(json(ticket({ max_bytes: 5 * 1024 * 1024 })));
    const error = (await uploadContainer(fileOfSize(6 * 1024 * 1024), { storageOrigin: "" }).catch(
      (caught: unknown) => caught,
    )) as UploadFailure;
    expect(error.step).toBe("prepare");
    expect(error.message).toBe("The file is 6.0 MB; the limit is 5.0 MB.");
    expect(FakeXhr.instances).toHaveLength(0);
  });

  it("refuses a ticket whose URL leaves the allowed origins", async () => {
    fetchMock.mockResolvedValueOnce(json(ticket({ upload_url: "https://evil.example/u" })));
    const error = (await uploadContainer(fileOfSize(2048), { storageOrigin: STORAGE }).catch(
      (caught: unknown) => caught,
    )) as UploadFailure;
    expect(error.step).toBe("prepare");
    expect(FakeXhr.instances).toHaveLength(0);
  });

  it("names the send step when the storage refuses the file", async () => {
    fetchMock.mockResolvedValueOnce(json(ticket()));
    const done = uploadContainer(fileOfSize(2048), { storageOrigin: "" }).catch(
      (caught: unknown) => caught,
    );
    (await nextXhr()).respond(403);
    const error = (await done) as UploadFailure;
    expect(error.step).toBe("send");
    expect(error.message).toBe("The storage answered HTTP 403.");
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("passes on the api's rejection of the container", async () => {
    fetchMock.mockResolvedValueOnce(json(ticket())).mockResolvedValueOnce(
      json(
        {
          error: {
            code: "container_rejected",
            message: "Reading the container failed: the container has more than 2,000 members.",
            details: { reason: "too_many_members" },
          },
        },
        422,
      ),
    );
    const done = uploadContainer(fileOfSize(2048), { storageOrigin: "" }).catch(
      (caught: unknown) => caught,
    );
    (await nextXhr()).respond(200);
    const error = (await done) as UploadFailure;
    expect(error.step).toBe("check");
    expect(error.message).toBe(
      "Reading the container failed: the container has more than 2,000 members.",
    );
  });

  it("explains at the start that pending uploads count against the storage quota", async () => {
    // The api's quota refusal; its numbers include the reservations of started uploads.
    fetchMock.mockResolvedValueOnce(
      json(
        {
          error: {
            code: "quota_exceeded",
            message:
              "Storage quota reached: this needs 25.0 MiB and 5.0 MiB of 200.0 MiB remain. Delete containers to free space.",
            details: { kind: "storage", limit: 200 * 1024 * 1024, used: 0, requested: 0 },
          },
        },
        409,
      ),
    );
    const error = (await uploadContainer(fileOfSize(2048), { storageOrigin: "" }).catch(
      (caught: unknown) => caught,
    )) as UploadFailure;
    expect(error.step).toBe("prepare");
    expect(error.message).toBe(
      "Storage quota reached: this needs 25.0 MiB and 5.0 MiB of 200.0 MiB remain. Delete containers to free space. " +
        PENDING_UPLOADS_NOTE,
    );
    expect(PENDING_UPLOADS_NOTE).toBe(
      "Uploads that were started but not completed count against the storage quota too: each reserves its full limit (25.0 MB for a container, 5.0 MB for a screenshot or log) until its upload link expires.",
    );
    expect(FakeXhr.instances).toHaveLength(0);
  });

  it("asks a signed-out visitor to sign in", async () => {
    document.cookie = "coverage_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/";
    const error = (await uploadContainer(fileOfSize(2048)).catch(
      (caught: unknown) => caught,
    )) as UploadFailure;
    expect(error.step).toBe("prepare");
    expect(error.message).toBe("Sign in to upload files.");
  });

  it("aborts the transfer when the signal fires", async () => {
    fetchMock.mockResolvedValueOnce(json(ticket()));
    const controller = new AbortController();
    const done = uploadContainer(fileOfSize(2048), {
      storageOrigin: "",
      signal: controller.signal,
    }).catch((caught: unknown) => caught);
    const request = await nextXhr();
    controller.abort();
    const error = await done;
    expect(request.aborted).toBe(true);
    expect(error).toBeInstanceOf(DOMException);
    expect((error as DOMException).name).toBe("AbortError");
  });
});
