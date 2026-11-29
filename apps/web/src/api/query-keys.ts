/**
 * TanStack Query keys for every API resource, in one place so hooks in
 * different files share cache entries and invalidate each other correctly.
 * Each domain starts with a stable root key; invalidating the root refreshes
 * everything below it.
 */

/** Query parameters as they appear in a key; undefined values are left out by the hooks. */
export type KeyParams = Readonly<Record<string, string | number | boolean | null | undefined>>;

export const queryKeys = {
  me: ["me"] as const,
  account: {
    all: ["account"] as const,
    detail: () => ["account", "detail"] as const,
  },
  reference: {
    catalog: (params: KeyParams = {}) => ["reference", "catalog", params] as const,
    verifiers: () => ["reference", "verifiers"] as const,
    samples: () => ["reference", "samples"] as const,
  },
  containers: {
    all: ["containers"] as const,
    list: (params: KeyParams) => ["containers", "list", params] as const,
    detail: (id: number) => ["containers", "detail", id] as const,
    inspection: (id: number) => ["containers", "inspection", id] as const,
    fields: (id: number, member: string) => ["containers", "fields", id, member] as const,
    applicability: (id: number, params: KeyParams) =>
      ["containers", "applicability", id, params] as const,
  },
  mutations: {
    all: ["mutations"] as const,
    list: (params: KeyParams) => ["mutations", "list", params] as const,
    detail: (id: number) => ["mutations", "detail", id] as const,
    members: (id: number) => ["mutations", "members", id] as const,
    diff: (id: number, member: string) => ["mutations", "diff", id, member] as const,
    hashImpact: (id: number) => ["mutations", "hash-impact", id] as const,
  },
  runs: {
    all: ["runs"] as const,
    list: (params: KeyParams) => ["runs", "list", params] as const,
    detail: (id: number) => ["runs", "detail", id] as const,
  },
  runSets: {
    all: ["run-sets"] as const,
    list: (params: KeyParams) => ["run-sets", "list", params] as const,
    detail: (id: number) => ["run-sets", "detail", id] as const,
    /** Every list page, for invalidation. */
    lists: () => ["run-sets", "list"] as const,
    matrix: (id: number, params: KeyParams) => ["run-sets", "matrix", id, params] as const,
    /** Every profile's matrix of one run set, for invalidation. */
    matrices: (id: number) => ["run-sets", "matrix", id] as const,
    shareLinks: (id: number) => ["run-sets", "share-links", id] as const,
    importPlan: (id: number) => ["run-sets", "import-plan", id] as const,
  },
  shared: {
    all: ["shared"] as const,
    runSet: (token: string) => ["shared", "run-set", token] as const,
    matrix: (token: string, params: KeyParams) => ["shared", "matrix", token, params] as const,
    /** Every profile's matrix of one shared run set, for invalidation. */
    matrices: (token: string) => ["shared", "matrix", token] as const,
    runs: (token: string, params: KeyParams) => ["shared", "runs", token, params] as const,
    /** Every filtered run list of one shared run set, for invalidation. */
    runLists: (token: string) => ["shared", "runs", token] as const,
    run: (token: string, runId: number | null) => ["shared", "run", token, runId] as const,
  },
  demo: {
    all: ["demo"] as const,
    runSet: () => ["demo", "run-set"] as const,
    matrix: (params: KeyParams) => ["demo", "matrix", params] as const,
    run: (runId: number | null) => ["demo", "run", runId] as const,
  },
  admin: {
    all: ["admin"] as const,
    queue: () => ["admin", "queue"] as const,
    verifiers: () => ["admin", "verifiers"] as const,
    users: (params: KeyParams) => ["admin", "users", params] as const,
    /** Every page of the user list, for invalidation. */
    userLists: () => ["admin", "users"] as const,
    audit: (params: KeyParams) => ["admin", "audit", params] as const,
    /** Every page of the audit log, for invalidation. */
    auditLists: () => ["admin", "audit"] as const,
  },
} as const;

/**
 * Builds `path?query` from parameters, skipping undefined and null values.
 * Array values repeat the key (`a=1&a=2`).
 */
export function withQuery(
  path: string,
  params: Readonly<
    Record<string, string | number | boolean | null | undefined | readonly string[]>
  >,
): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null) continue;
    if (Array.isArray(value)) {
      for (const item of value as readonly string[]) search.append(key, item);
    } else {
      search.set(key, String(value));
    }
  }
  const query = search.toString();
  return query === "" ? path : `${path}?${query}`;
}
