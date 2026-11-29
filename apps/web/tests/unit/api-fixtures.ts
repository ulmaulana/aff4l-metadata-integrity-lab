/**
 * API answers for page tests, in the generated schema types. Fixture values:
 * not real containers, digests or verifier output.
 */
import { vi } from "vitest";
import type { MeOut } from "../../src/api/account";
import type {
  DiffOut,
  HashImpactsOut,
  InspectorOut,
  MemberComparisonOut,
  MutationOut,
} from "../../src/api/types";
import { containerFixture, json, requestPath } from "./render-with-providers";

/**
 * Answers fetch calls by "METHOD /path?query" with JSON, or with the Response a function
 * returns; anything else is a 404 in the API's format.
 */
export function routeFetch(
  routes: Record<string, unknown>,
): ReturnType<typeof vi.fn<typeof fetch>> {
  return vi.fn<typeof fetch>((input, init) => {
    const key = `${(init?.method ?? "GET").toUpperCase()} ${requestPath(input)}`;
    if (key in routes) {
      const answer = routes[key];
      return Promise.resolve(
        typeof answer === "function" ? (answer as () => Response)() : json(answer),
      );
    }
    return Promise.resolve(json({ error: { code: "not_found", message: "Not found." } }, 404));
  });
}

/** The API's answer to a signed-out request. */
export const signedOut = (): Response =>
  json(
    { error: { code: "sign_in_required", message: "Sign in to continue.", details: null } },
    401,
  );

/** GET /api/me for a signed-in researcher (fixture account). */
export const signedInMe: MeOut = {
  signed_in: true,
  user: {
    id: 1,
    username: "ada",
    display_name: "Ada Researcher",
    is_admin: false,
    suspended: false,
    created_at: "2026-11-01T08:00:00Z",
  },
};

/** GET /api/me for a visitor. */
export const signedOutMe: MeOut = { signed_in: false, user: null };

export const inspectorFixture: InspectorOut = {
  notice: "Do not upload real case evidence.",
  container: containerFixture({ id: 12, display_name: "reference-a.aff4l", origin: "built" }),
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
      {
        name: "information.turtle.hashes",
        role: "hash_file",
        size: 300,
        compressed: false,
        sha256: "ef".repeat(32),
        turtle: true,
      },
    ],
  },
  verification: {
    valid: false,
    verifier: "reference",
    verifier_version: "0.1.0",
    spec_revision: "AFF4-L Standard v1.0-ALPHA, Revision 1",
    volume_arn: "aff4://fixture-volume",
    signature_forms: [],
    checks: [
      {
        kind: "primary_hash",
        member: "information.turtle",
        outcome: "mismatch",
        label: "Mismatch",
        detail: "The recorded SHA-256 differs from the recomputed one.",
        algorithm: "sha256",
        recorded: "11".repeat(32),
        computed: "22".repeat(32),
        signature_form: null,
      },
      {
        kind: "signature",
        member: "information.turtle.sig",
        outcome: "absent",
        label: "Not signed",
        detail: "The container has no signature.",
        algorithm: null,
        recorded: null,
        computed: null,
        signature_form: null,
      },
    ],
    notes: ["Fixture note."],
    verified_at: "2026-11-27T08:00:00Z",
    openssl_version: "OpenSSL 3.0.18",
  },
  sources: [
    {
      member: "information.turtle",
      role: "primary_metadata",
      text: "@prefix aff4: <http://aff4.org/Schema#> .\n<aff4://fixture> a aff4:Image .\n",
      line_count: 2,
    },
    {
      member: "information.turtle.hashes",
      role: "hash_file",
      text: '<aff4://fixture> aff4:hash "11" .\n',
      line_count: 1,
    },
  ],
};

export const mutationFixture: MutationOut = {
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

export const membersFixture: MemberComparisonOut = {
  mutation_id: 5,
  members: [
    {
      name: "information.turtle",
      status: "unchanged",
      role: "primary_metadata",
      turtle: true,
      source_size: 2048,
      mutated_size: 2048,
      source_sha256: "cd".repeat(32),
      mutated_sha256: "cd".repeat(32),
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
  ],
};

export const diffFixture: DiffOut = {
  mutation_id: 5,
  member: "information.turtle.2",
  lines: [
    {
      op: "equal",
      source_line: 1,
      mutated_line: 1,
      text: "@prefix aff4: <http://aff4.org/Schema#> .",
    },
    { op: "removed", source_line: 2, mutated_line: null, text: '<aff4://fixture> aff4:name "a" .' },
    { op: "added", source_line: null, mutated_line: 2, text: '<aff4://fixture> aff4:name "b" .' },
  ],
};

const RECORDED = "f0".repeat(32);
const RECOMPUTED = `0f${"f0".repeat(31)}`;

export const hashImpactFixture: HashImpactsOut = {
  mutation_id: 5,
  source: [
    {
      member: "information.turtle",
      recorded_in: "information.turtle.hashes",
      algorithm: "sha256",
      recorded: RECORDED,
      recomputed: RECORDED,
      match: true,
      recorded_bits: [],
      recomputed_bits: [],
      differing_bits: [],
      differing_count: 0,
    },
  ],
  mutated: [
    {
      member: "information.turtle",
      recorded_in: "information.turtle.hashes",
      algorithm: "sha256",
      recorded: RECORDED,
      recomputed: RECOMPUTED,
      match: false,
      recorded_bits: [],
      recomputed_bits: [],
      differing_bits: [0, 1, 2, 3, 4, 5, 6, 7],
      differing_count: 8,
    },
  ],
};
