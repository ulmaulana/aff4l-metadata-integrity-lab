/**
 * Mutation lab (PRD F5): the source containers, applicability, editable
 * fields and the request that creates a mutation with one run per chosen
 * verifier. The catalog and the verifiers are the reference-data hooks of
 * run-sets.ts (useMutationCatalog, useVerifiers), so every page shares them.
 *
 * Every shape comes from the API's OpenAPI schema through @coverage/api-types.
 */

import type { components } from "@coverage/api-types";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { queryKeys, withQuery } from "./query-keys";
import { invalidateRuns } from "./runs";
import { getJson, sendJson } from "./client";

type Schemas = components["schemas"];

export type HashAlgorithm = Schemas["HashAlgorithm"];
export type SignatureForm = Schemas["SignatureForm"];
export type MutationId = Schemas["MutationId"];
export type ProfileOut = Schemas["ProfileOut"];
export type CatalogOut = Schemas["CatalogOut"];
export type CatalogEntryOut = Schemas["CatalogEntryOut"];
export type ApplicabilityOut = Schemas["ApplicabilityOut"];
export type ApplicabilityItemOut = Schemas["ApplicabilityItemOut"];
export type FieldsOut = Schemas["FieldsOut"];
export type FieldOut = Schemas["FieldOut"];
export type VerifierOut = Schemas["VerifierOut"];
export type ContainerOut = Schemas["ContainerOut"];
export type ContainerPage = Schemas["ContainerPage"];
export type MutationCreate = Schemas["MutationCreate"];
export type MutationCreated = Schemas["MutationCreated"];

/** Mutations whose value the user picks in a Turtle member (F5). M5 edits a digest, M11 a byte. */
export const FIELD_EDITS: readonly MutationId[] = ["M1", "M2", "M3", "M4"];
export const DIGEST_EDIT: MutationId = "M5";
export const EVIDENCE_EDIT: MutationId = "M11";

/** Value of a new literal: at most 4096 characters (apps/api schemas.MutationCreate). */
export const NEW_VALUE_MAX_LENGTH = 4096;
/** At most 10 verifiers per mutation (apps/api schemas.MutationCreate). */
export const MAX_VERIFIERS = 10;
/** Containers per origin listed as sources (the api's page limit). */
export const SOURCE_LIMIT = 200;

/**
 * The Turtle member whose literals a value-editing mutation targets: the
 * first element the catalog lists for it (information.turtle for M1 and M2,
 * information.turtle.2 for M3 and M4).
 */
export function fieldMember(entry: Pick<CatalogEntryOut, "id" | "elements">): string | null {
  if (!FIELD_EDITS.includes(entry.id)) return null;
  return entry.elements[0] ?? null;
}

/** Mutation titles by id, for labels outside the catalog list. */
export function catalogTitles(
  catalog: Pick<CatalogOut, "entries"> | undefined,
): Partial<Record<MutationId, string>> {
  return Object.fromEntries((catalog?.entries ?? []).map((entry) => [entry.id, entry.title]));
}

/**
 * Containers a mutation can start from: the ones the account built or
 * uploaded (mutated containers are results, not sources), newest first.
 */
export async function fetchMutationSources(signal?: AbortSignal): Promise<ContainerOut[]> {
  const pages = await Promise.all(
    (["built", "uploaded"] as const).map((origin) =>
      getJson<ContainerPage>(
        withQuery("/api/containers", { origin, limit: SOURCE_LIMIT, offset: 0 }),
        signal,
      ),
    ),
  );
  return pages
    .flatMap((page) => page.items)
    .sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at) || b.id - a.id);
}

export function useMutationSources() {
  return useQuery({
    queryKey: queryKeys.containers.list({ origin: "built,uploaded", limit: SOURCE_LIMIT }),
    queryFn: ({ signal }) => fetchMutationSources(signal),
  });
}

export function useApplicability(containerId: number | null, profile: ProfileOut) {
  return useQuery({
    queryKey: queryKeys.containers.applicability(containerId ?? -1, { ...profile }),
    queryFn: ({ signal }) =>
      getJson<ApplicabilityOut>(
        withQuery(`/api/containers/${String(containerId ?? -1)}/applicability`, { ...profile }),
        signal,
      ),
    enabled: containerId !== null,
  });
}

export function useEditableFields(containerId: number | null, member: string | null) {
  return useQuery({
    queryKey: queryKeys.containers.fields(containerId ?? -1, member ?? ""),
    queryFn: ({ signal }) =>
      getJson<FieldsOut>(
        withQuery(`/api/containers/${String(containerId ?? -1)}/fields`, { member }),
        signal,
      ),
    enabled: containerId !== null && member !== null,
  });
}

export function createMutation(body: MutationCreate): Promise<MutationCreated> {
  return sendJson<MutationCreated>("POST", "/api/mutations", body);
}

export function useCreateMutation() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: createMutation,
    onSuccess: async () => {
      await Promise.all([
        invalidateRuns(client),
        client.invalidateQueries({ queryKey: queryKeys.mutations.all }),
        // The mutated container is a new container and counts against the quota.
        client.invalidateQueries({ queryKey: queryKeys.containers.all }),
        client.invalidateQueries({ queryKey: queryKeys.account.all }),
      ]);
    },
  });
}
