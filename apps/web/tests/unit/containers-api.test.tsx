import { QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  buildFormData,
  useBuildContainer,
  useContainers,
  useDownloadContainer,
  useHashImpact,
  useInspection,
  useMutationDiff,
  useMutationMembers,
  type BuildRequest,
} from "../../src/api/containers";
import { queryKeys, withQuery } from "../../src/api/query-keys";
import { containerFixture, json, requestPath, testQueryClient } from "./render-with-providers";

const fetchMock = vi.fn<typeof fetch>();

function wrapper() {
  const client = testQueryClient();
  return {
    client,
    wrapper: ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    ),
  };
}

function paths(): string[] {
  return fetchMock.mock.calls.map(([input]) => requestPath(input));
}

const baseRequest: BuildRequest = {
  name: "",
  files: [],
  secondary: true,
  hashAlgorithms: ["sha256", "sha512"],
  signature: "cms",
  keyType: "rsa-2048",
  chainPem: null,
  keyPem: null,
  keyPassword: "",
};

beforeEach(() => {
  vi.stubGlobal("fetch", fetchMock);
  document.cookie = "coverage_csrf=csrf-token; path=/";
});

afterEach(() => {
  vi.unstubAllGlobals();
  fetchMock.mockReset();
  document.cookie = "coverage_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/";
});

describe("withQuery", () => {
  it("skips empty values and repeats array keys", () => {
    expect(withQuery("/api/x", { a: 1, b: null, c: undefined, d: ["p", "q"], e: false })).toBe(
      "/api/x?a=1&d=p&d=q&e=false",
    );
    expect(withQuery("/api/x", {})).toBe("/api/x");
  });
});

describe("container hooks", () => {
  it("lists containers with origin and paging in the query", async () => {
    fetchMock.mockResolvedValue(
      json({ items: [containerFixture()], total: 1, limit: 25, offset: 0 }),
    );
    const { wrapper: Wrapper } = wrapper();
    const { result } = renderHook(() => useContainers({ origin: "built", limit: 25, offset: 50 }), {
      wrapper: Wrapper,
    });
    await waitFor(() => {
      expect(result.current.isSuccess).toBe(true);
    });
    expect(paths()).toEqual(["/api/containers?origin=built&limit=25&offset=50"]);
    expect(result.current.data?.items[0]?.display_name).toBe("upload-test.aff4");
  });

  it("leaves the origin out when all origins are listed", async () => {
    fetchMock.mockResolvedValue(json({ items: [], total: 0, limit: 25, offset: 0 }));
    const { wrapper: Wrapper } = wrapper();
    renderHook(() => useContainers({ origin: null, limit: 25, offset: 0 }), { wrapper: Wrapper });
    await waitFor(() => {
      expect(paths()).toEqual(["/api/containers?limit=25&offset=0"]);
    });
  });

  it("loads an inspection only when there is a container id", async () => {
    fetchMock.mockResolvedValue(json({}));
    const { wrapper: Wrapper } = wrapper();
    const { rerender, result } = renderHook(({ id }: { id: number | null }) => useInspection(id), {
      wrapper: Wrapper,
      initialProps: { id: null as number | null },
    });
    expect(result.current.fetchStatus).toBe("idle");
    expect(fetchMock).not.toHaveBeenCalled();
    rerender({ id: 12 });
    await waitFor(() => {
      expect(paths()).toEqual(["/api/containers/12/inspection"]);
    });
  });

  it("builds with the API's multipart field names and refreshes the list", async () => {
    fetchMock.mockResolvedValue(json(containerFixture({ origin: "built" }), 201));
    const { client, wrapper: Wrapper } = wrapper();
    const invalidate = vi.spyOn(client, "invalidateQueries");
    const { result } = renderHook(() => useBuildContainer(), { wrapper: Wrapper });

    act(() => {
      result.current.mutate({ ...baseRequest, name: " Reference A " });
    });
    await waitFor(() => {
      expect(result.current.isSuccess).toBe(true);
    });

    const [input, init] = fetchMock.mock.calls[0] ?? [];
    expect(input === undefined ? "" : requestPath(input)).toBe("/api/containers/build");
    expect(init?.method).toBe("POST");
    expect(new Headers(init?.headers).get("X-CSRF-Token")).toBe("csrf-token");
    const form = init?.body as FormData;
    expect(form.getAll("hash_algorithms")).toEqual(["sha256", "sha512"]);
    expect(form.get("signature")).toBe("cms");
    expect(form.get("secondary")).toBe("true");
    expect(form.get("name")).toBe("Reference A");
    expect(form.has("files")).toBe(false);
    expect(invalidate).toHaveBeenCalledWith({ queryKey: queryKeys.containers.all });
  });

  it("sends uploaded files and signing material only when given", () => {
    const evidence = new File(["evidence"], "notes.txt");
    const chain = new File(["chain"], "chain.pem");
    const key = new File(["key"], "key.pem");
    const form = buildFormData({
      ...baseRequest,
      files: [evidence],
      secondary: false,
      hashAlgorithms: ["sha512"],
      signature: "raw",
      chainPem: chain,
      keyPem: key,
      keyPassword: "secret",
    });
    expect((form.getAll("files")[0] as File).name).toBe("notes.txt");
    expect(form.get("secondary")).toBe("false");
    expect(form.getAll("hash_algorithms")).toEqual(["sha512"]);
    expect((form.get("chain_pem") as File).name).toBe("chain.pem");
    expect((form.get("key_pem") as File).name).toBe("key.pem");
    expect(form.get("key_password")).toBe("secret");
    expect(form.has("name")).toBe(false);
  });

  it("opens a same-origin download URL and refuses one on another origin", async () => {
    fetchMock
      .mockResolvedValueOnce(
        json({
          url: "/api/storage/local/token-123456",
          method: "GET",
          file_name: "container-7.aff4l",
          expires_at: "2026-11-27T08:05:00Z",
        }),
      )
      .mockResolvedValueOnce(
        json({
          url: "https://evil.example/file",
          method: "GET",
          file_name: "container-7.aff4l",
          expires_at: "2026-11-27T08:05:00Z",
        }),
      );
    // The browser follows a link to the signed URL (client.ts openSignedDownload).
    const clicked: { href: string; download: string }[] = [];
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      clicked.push({ href: this.href, download: this.download });
    });
    const { wrapper: Wrapper } = wrapper();
    const { result } = renderHook(() => useDownloadContainer(), { wrapper: Wrapper });

    await act(async () => {
      await expect(result.current.mutateAsync(7)).resolves.toBe("container-7.aff4l");
    });
    expect(paths()).toEqual(["/api/containers/7/download"]);
    expect(clicked).toEqual([
      {
        href: `${window.location.origin}/api/storage/local/token-123456`,
        download: "container-7.aff4l",
      },
    ]);

    await act(async () => {
      await expect(result.current.mutateAsync(7)).rejects.toBeInstanceOf(TypeError);
    });
    expect(clicked).toHaveLength(1);
    click.mockRestore();
  });
});

describe("diff hooks", () => {
  it("asks for members, the diff of one member and the hash impact of a mutation", async () => {
    fetchMock.mockImplementation(() => Promise.resolve(json({})));
    const { wrapper: Wrapper } = wrapper();
    renderHook(
      () => {
        useMutationMembers(5);
        useMutationDiff(5, "information.turtle.2");
        useHashImpact(5);
      },
      { wrapper: Wrapper },
    );
    await waitFor(() => {
      expect(paths().sort()).toEqual([
        "/api/mutations/5/diff?member=information.turtle.2",
        "/api/mutations/5/hash-impact",
        "/api/mutations/5/members",
      ]);
    });
  });

  it("waits for a member before asking for the diff", () => {
    const { wrapper: Wrapper } = wrapper();
    const { result } = renderHook(() => useMutationDiff(5, null), { wrapper: Wrapper });
    expect(result.current.fetchStatus).toBe("idle");
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
