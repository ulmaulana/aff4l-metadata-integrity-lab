/**
 * Data hooks for containers (PRD F2, F3, F10) and for the metadata diff (F9).
 * Response types come from @coverage/api-types (src/api/types.ts); the API
 * guarantees those shapes, so each hook types the parsed JSON once here.
 */

import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
  type UseQueryResult,
} from "@tanstack/react-query";
import { apiFetch, openSignedDownload } from "./client";
import { queryKeys, withQuery } from "./query-keys";
import type {
  BuildContainerForm,
  ContainerOrigin,
  ContainerOut,
  ContainerPage,
  DiffOut,
  HashAlgorithmValue,
  HashImpactsOut,
  InspectorOut,
  KeyType,
  MemberComparisonOut,
  MutationPage,
  SamplesOut,
  SignatureChoice,
} from "./types";

const id = (value: number) => encodeURIComponent(String(value));

// --- containers -------------------------------------------------------------------------------

export interface ContainerListParams {
  origin: ContainerOrigin | null;
  limit: number;
  offset: number;
}

export function useContainers(params: ContainerListParams): UseQueryResult<ContainerPage> {
  return useQuery({
    queryKey: queryKeys.containers.list({ ...params }),
    queryFn: async ({ signal }) =>
      (await apiFetch(withQuery("/api/containers", { ...params }), { signal })) as ContainerPage,
    placeholderData: keepPreviousData,
  });
}

/** Members, every reference-verifier check and the Turtle sources of one container. */
export function useInspection(containerId: number | null): UseQueryResult<InspectorOut> {
  return useQuery({
    queryKey: queryKeys.containers.inspection(containerId ?? -1),
    queryFn: async ({ signal }) =>
      (await apiFetch(`/api/containers/${id(containerId ?? -1)}/inspection`, {
        signal,
      })) as InspectorOut,
    enabled: containerId !== null,
  });
}

/** The bundled sample files the builder uses when no files are given. */
export function useSamples(): UseQueryResult<SamplesOut> {
  return useQuery({
    queryKey: queryKeys.reference.samples(),
    queryFn: async ({ signal }) => (await apiFetch("/api/samples", { signal })) as SamplesOut,
    staleTime: Infinity,
  });
}

/** What the builder sends (POST /api/containers/build, multipart). */
export interface BuildRequest {
  name: string;
  /** Evidence files; empty means the bundled samples. */
  files: readonly File[];
  secondary: boolean;
  hashAlgorithms: readonly HashAlgorithmValue[];
  signature: SignatureChoice;
  keyType: KeyType;
  /** Uploaded signing material: both files or neither. The key is sent once, never stored. */
  chainPem: File | null;
  keyPem: File | null;
  keyPassword: string;
}

/** A multipart field name of the build endpoint, checked against the generated schema. */
const field = (name: keyof BuildContainerForm): string => name;

export function buildFormData(request: BuildRequest): FormData {
  const form = new FormData();
  for (const file of request.files) form.append(field("files"), file, file.name);
  form.set(field("secondary"), request.secondary ? "true" : "false");
  for (const algorithm of request.hashAlgorithms) form.append(field("hash_algorithms"), algorithm);
  form.set(field("signature"), request.signature);
  form.set(field("key_type"), request.keyType);
  if (request.chainPem !== null) {
    form.set(field("chain_pem"), request.chainPem, request.chainPem.name);
  }
  if (request.keyPem !== null) form.set(field("key_pem"), request.keyPem, request.keyPem.name);
  if (request.keyPassword !== "") form.set(field("key_password"), request.keyPassword);
  if (request.name.trim() !== "") form.set(field("name"), request.name.trim());
  return form;
}

/** Builds a reference container (PRD F2) and refreshes the container list. */
export function useBuildContainer() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (request: BuildRequest) =>
      (await apiFetch("/api/containers/build", {
        method: "POST",
        body: buildFormData(request),
      })) as ContainerOut,
    onSuccess: () => client.invalidateQueries({ queryKey: queryKeys.containers.all }),
  });
}

/**
 * Downloads one container (PRD F10) through a short-lived signed URL: a
 * relative /api/ path locally, a storage URL in production, anything else
 * refused (client.ts openSignedDownload). Returns the file name.
 */
export function downloadContainer(containerId: number): Promise<string> {
  return openSignedDownload(`/api/containers/${id(containerId)}/download`);
}

export function useDownloadContainer() {
  return useMutation({ mutationFn: downloadContainer });
}

// --- metadata diff (PRD F9) -------------------------------------------------------------------

/** Mutations to choose from on the diff page (shares its cache with the mutations page). */
export function useMutationChoices(): UseQueryResult<MutationPage> {
  const params = { limit: 200, offset: 0 };
  return useQuery({
    queryKey: queryKeys.mutations.list(params),
    queryFn: async ({ signal }) =>
      (await apiFetch(withQuery("/api/mutations", params), { signal })) as MutationPage,
  });
}

/** Byte-level comparison of every member of the source and the mutated container. */
export function useMutationMembers(mutationId: number | null): UseQueryResult<MemberComparisonOut> {
  return useQuery({
    queryKey: queryKeys.mutations.members(mutationId ?? -1),
    queryFn: async ({ signal }) =>
      (await apiFetch(`/api/mutations/${id(mutationId ?? -1)}/members`, {
        signal,
      })) as MemberComparisonOut,
    enabled: mutationId !== null,
  });
}

export function useMutationDiff(
  mutationId: number | null,
  member: string | null,
): UseQueryResult<DiffOut> {
  return useQuery({
    queryKey: queryKeys.mutations.diff(mutationId ?? -1, member ?? ""),
    queryFn: async ({ signal }) =>
      (await apiFetch(withQuery(`/api/mutations/${id(mutationId ?? -1)}/diff`, { member }), {
        signal,
      })) as DiffOut,
    enabled: mutationId !== null && member !== null,
  });
}

/** Recorded against recomputed digests in the source and the mutated container. */
export function useHashImpact(mutationId: number | null): UseQueryResult<HashImpactsOut> {
  return useQuery({
    queryKey: queryKeys.mutations.hashImpact(mutationId ?? -1),
    queryFn: async ({ signal }) =>
      (await apiFetch(`/api/mutations/${id(mutationId ?? -1)}/hash-impact`, {
        signal,
      })) as HashImpactsOut,
    enabled: mutationId !== null,
  });
}
