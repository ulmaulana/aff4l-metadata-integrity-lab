/** Helpers of the mutations module and the mutation lab labels. Values are fixtures. */
import { afterEach, describe, expect, it, vi } from "vitest";
import { catalogTitles, fetchMutationSources, fieldMember } from "../../src/api/mutations";
import {
  protectionLabel,
  reasonSentence,
  verifierModeDescription,
} from "../../src/components/mutations/labels";
import { routeFetch } from "./api-fixtures";
import { containerFixture } from "./render-with-providers";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("mutation helpers", () => {
  it("lists the Turtle member of value-editing mutations only", () => {
    expect(fieldMember({ id: "M1", elements: ["information.turtle"] })).toBe("information.turtle");
    expect(
      fieldMember({ id: "M4", elements: ["information.turtle.2", "information.turtle"] }),
    ).toBe("information.turtle.2");
    expect(fieldMember({ id: "M5", elements: ["information.turtle.hashes"] })).toBeNull();
    expect(fieldMember({ id: "M12", elements: [] })).toBeNull();
  });

  it("maps catalog titles by mutation id", () => {
    expect(
      catalogTitles({
        entries: [
          {
            id: "M6",
            title: "Remove the hash file",
            elements: [],
            edits_value: false,
            baseline: false,
            covering: [],
          },
        ],
      }),
    ).toEqual({ M6: "Remove the hash file" });
    expect(catalogTitles(undefined)).toEqual({});
  });

  it("offers built and uploaded containers as sources, newest first", async () => {
    const fetchMock = routeFetch({
      "GET /api/containers?origin=built&limit=200&offset=0": {
        items: [containerFixture({ id: 1, origin: "built", created_at: "2026-11-27T08:00:00Z" })],
        total: 1,
        limit: 200,
        offset: 0,
      },
      "GET /api/containers?origin=uploaded&limit=200&offset=0": {
        items: [containerFixture({ id: 2, created_at: "2026-11-27T09:00:00Z" })],
        total: 1,
        limit: 200,
        offset: 0,
      },
    });
    vi.stubGlobal("fetch", fetchMock);
    const sources = await fetchMutationSources();
    expect(sources.map((source) => source.id)).toEqual([2, 1]);
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });
});

describe("mutation lab labels", () => {
  it("names each protection that can cover an element", () => {
    expect(protectionLabel("primary_hash.sha512")).toBe("Primary metadata hash, SHA-512");
    expect(protectionLabel("signature.raw")).toBe("Signature, raw");
    expect(protectionLabel("stream_hash")).toBe("Evidence stream hash");
    expect(protectionLabel("something.new")).toBe("something.new");
  });

  it("says how each verifier's runs are made", () => {
    expect(verifierModeDescription({ mode: "automated", runs_in_service: true })).toBe(
      "Automated: runs in the service.",
    );
    expect(verifierModeDescription({ mode: "manual", runs_in_service: false })).toContain(
      "until you record",
    );
    expect(verifierModeDescription({ mode: "automated", runs_in_service: false })).toContain(
      "imported from the command-line tool",
    );
  });

  it("ends the api's reason as a sentence", () => {
    expect(reasonSentence("the container has no hash file")).toBe(
      "the container has no hash file.",
    );
    expect(reasonSentence("done.")).toBe("done.");
    expect(reasonSentence(null)).toBe("no reason was given.");
  });
});
