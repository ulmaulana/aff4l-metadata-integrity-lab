/** Shared TanStack Query keys and common hooks. */

import { useQuery } from "@tanstack/react-query";
import type { HashAlgorithm } from "../lib/hash";
import * as api from "./endpoints";
import type { SignatureForm } from "./types";

export const queryKeys = {
  me: ["me"] as const,
  providers: ["auth", "providers"] as const,
  account: ["account"] as const,
  catalog: (hash: HashAlgorithm, signature: SignatureForm) => ["catalog", hash, signature] as const,
  verifiers: ["verifiers"] as const,
  samples: ["samples"] as const,
  containers: (origin?: string) => ["containers", origin ?? "all"] as const,
  container: (id: number) => ["container", id] as const,
  containerInspection: (id: number) => ["container", id, "inspection"] as const,
  containerFields: (id: number, member: string) => ["container", id, "fields", member] as const,
  containerApplicability: (id: number, hash: HashAlgorithm, sig: SignatureForm) =>
    ["container", id, "applicability", hash, sig] as const,
  mutations: (sourceId?: number) => ["mutations", sourceId ?? "all"] as const,
  mutation: (id: number) => ["mutation", id] as const,
  mutationMembers: (id: number) => ["mutation", id, "members"] as const,
  mutationDiff: (id: number, member: string) => ["mutation", id, "diff", member] as const,
  mutationHashImpact: (id: number) => ["mutation", id, "hash-impact"] as const,
  runs: (filters: Record<string, unknown>) => ["runs", filters] as const,
  run: (id: number) => ["run", id] as const,
  runSets: ["run-sets"] as const,
  runSet: (id: number) => ["run-set", id] as const,
  runSetMatrix: (id: number, hash: HashAlgorithm, sig: SignatureForm) =>
    ["run-set", id, "matrix", hash, sig] as const,
  shareLinks: (runSetId: number) => ["run-set", runSetId, "share-links"] as const,
  runSetImportPlan: (runSetId: number) => ["run-set", runSetId, "import-plan"] as const,
  sharedRunSet: (token: string) => ["shared", token, "run-set"] as const,
  sharedMatrix: (token: string, hash: HashAlgorithm, sig: SignatureForm) =>
    ["shared", token, "matrix", hash, sig] as const,
  sharedRuns: (token: string) => ["shared", token, "runs"] as const,
  demoRunSet: ["demo", "run-set"] as const,
  demoMatrix: (hash: HashAlgorithm, sig: SignatureForm) => ["demo", "matrix", hash, sig] as const,
  demoRuns: ["demo", "runs"] as const,
  adminQueue: ["admin", "queue"] as const,
  adminVerifiers: ["admin", "verifiers"] as const,
  adminUsers: ["admin", "users"] as const,
  adminAudit: (action?: string) => ["admin", "audit", action ?? "all"] as const,
  adminDemoImportPlan: ["admin", "demo", "import-plan"] as const,
};

export function useMe() {
  return useQuery({
    queryKey: queryKeys.me,
    queryFn: ({ signal }) => api.getMe(signal),
    staleTime: 30_000,
  });
}

export function useCatalog(hash: HashAlgorithm = "sha256", signature: SignatureForm = "cms") {
  return useQuery({
    queryKey: queryKeys.catalog(hash, signature),
    queryFn: ({ signal }) => api.listMutationCatalog(hash, signature, signal),
    staleTime: 5 * 60_000,
  });
}

export function useVerifiers() {
  return useQuery({
    queryKey: queryKeys.verifiers,
    queryFn: ({ signal }) => api.listVerifiers(signal),
    staleTime: 5 * 60_000,
  });
}
