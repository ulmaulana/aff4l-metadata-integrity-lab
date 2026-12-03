import { useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router";
import * as api from "../api/endpoints";
import { queryKeys } from "../api/queries";
import type { DiffLineOut, MemberChangeOut } from "../api/types";
import { Page, PageSection } from "../components/page/Page";
import { QueryError, isUnauthorized } from "../components/page/SignInPrompt";
import { Button } from "../components/ui/Button";
import { DataTable, dataTableColumnHelper } from "../components/ui/DataTable";
import { DiffView, type DiffLine } from "../components/ui/DiffView";
import { DigestGrid } from "../components/ui/DigestGrid";
import { SelectField } from "../components/ui/SelectField";
import { EmptyState, LoadingState } from "../components/ui/states";
import { formatDigest, formatSize } from "../lib/format";
import { isDigestOf, type HashAlgorithm } from "../lib/hash";

function toDiffLines(lines: readonly DiffLineOut[]): DiffLine[] {
  return lines.map((line) => ({
    kind: line.op === "equal" ? "context" : line.op === "removed" ? "original" : "changed",
    text: line.text,
    ...(line.source_line === null ? {} : { originalNumber: line.source_line }),
    ...(line.mutated_line === null ? {} : { changedNumber: line.mutated_line }),
  }));
}

function asAlgorithm(raw: string): HashAlgorithm | null {
  const lower = raw.toLowerCase();
  if (lower === "sha256" || lower === "sha-256") return "sha256";
  if (lower === "sha512" || lower === "sha-512") return "sha512";
  return null;
}

const memberHelper = dataTableColumnHelper<MemberChangeOut>();

const memberColumns = memberHelper.columns([
  memberHelper.accessor("name", { header: "Member", meta: { mono: true } }),
  memberHelper.accessor("status", { header: "Change" }),
  memberHelper.accessor("source_size", {
    header: "Source size",
    meta: { align: "end" },
    cell: (info) => {
      const value = info.getValue();
      return value === null ? "—" : formatSize(value);
    },
  }),
  memberHelper.accessor("mutated_size", {
    header: "Mutated size",
    meta: { align: "end" },
    cell: (info) => {
      const value = info.getValue();
      return value === null ? "—" : formatSize(value);
    },
  }),
  memberHelper.accessor("mutated_sha256", {
    header: "Mutated SHA-256",
    meta: { mono: true },
    cell: (info) => {
      const value = info.getValue();
      return value === null ? "Removed" : formatDigest(value.slice(0, 16));
    },
  }),
]);

/** Metadata diff between a source and a mutated container (PRD F9). */
export function DiffPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const mutationParam = searchParams.get("mutation") ?? "";
  const memberParam = searchParams.get("member") ?? "";
  const mutationId = /^\d+$/.test(mutationParam) ? Number(mutationParam) : null;

  const mutations = useQuery({
    queryKey: queryKeys.mutations(),
    queryFn: ({ signal }) => api.listMutations({ limit: 100 }, signal),
    retry: false,
  });

  const members = useQuery({
    queryKey: queryKeys.mutationMembers(mutationId ?? 0),
    queryFn: ({ signal }) => api.compareMutationMembers(mutationId ?? 0, signal),
    enabled: mutationId !== null,
    retry: false,
  });

  const hashImpact = useQuery({
    queryKey: queryKeys.mutationHashImpact(mutationId ?? 0),
    queryFn: ({ signal }) => api.getMutationHashImpact(mutationId ?? 0, signal),
    enabled: mutationId !== null,
    retry: false,
  });

  const availableMembers = members.data?.members ?? [];
  const defaultMember =
    availableMembers.find((m) => m.status !== "unchanged")?.name ??
    availableMembers.find((m) => m.name === "information.turtle")?.name ??
    availableMembers[0]?.name ??
    "";
  const selectedMember = memberParam !== "" ? memberParam : defaultMember;

  const diff = useQuery({
    queryKey: queryKeys.mutationDiff(mutationId ?? 0, selectedMember),
    queryFn: ({ signal }) => api.getMutationDiff(mutationId ?? 0, selectedMember, signal),
    enabled: mutationId !== null && selectedMember !== "",
    retry: false,
  });

  const setParam = (key: string, value: string) => {
    setSearchParams(
      (current) => {
        const next = new URLSearchParams(current);
        if (value === "") next.delete(key);
        else next.set(key, value);
        return next;
      },
      { replace: true },
    );
  };

  const signedOut = mutations.isError && isUnauthorized(mutations.error);

  return (
    <Page
      title="Metadata diff"
      description="Line diff of a metadata member between the source and the mutated container, with the hash impact as dot grids."
    >
      {signedOut || mutations.data?.items.length === 0 ? (
        <EmptyState
          title="No mutation selected."
          description="Open a mutation to compare its metadata with the source container."
          action={
            <Button asChild variant="secondary">
              <Link to="/mutations">Open mutations</Link>
            </Button>
          }
        />
      ) : (
        <>
          <div className="grid max-w-192 grid-cols-1 gap-md md:grid-cols-2">
            <SelectField
              label="Mutation"
              value={mutationParam}
              onChange={(event) => {
                setSearchParams(
                  (current) => {
                    const next = new URLSearchParams(current);
                    if (event.currentTarget.value === "") next.delete("mutation");
                    else next.set("mutation", event.currentTarget.value);
                    next.delete("member");
                    return next;
                  },
                  { replace: true },
                );
              }}
            >
              <option value="">Select a mutation</option>
              {(mutations.data?.items ?? []).map((item) => (
                <option key={item.id} value={String(item.id)}>
                  #{item.id} · {item.catalog_id}: {item.title}
                </option>
              ))}
            </SelectField>

            {availableMembers.length > 0 ? (
              <SelectField
                label="Member"
                value={selectedMember}
                onChange={(event) => {
                  setParam("member", event.currentTarget.value);
                }}
              >
                {availableMembers.map((member) => (
                  <option key={member.name} value={member.name}>
                    {member.name} ({member.status})
                  </option>
                ))}
              </SelectField>
            ) : null}
          </div>

          {mutationId === null ? (
            <EmptyState
              title="No mutation selected."
              description="Open a mutation to compare its metadata with the source container."
              action={
                <Button asChild variant="secondary">
                  <Link to="/mutations">Open mutations</Link>
                </Button>
              }
            />
          ) : members.isPending ? (
            <LoadingState label="Comparing containers." />
          ) : members.isError ? (
            <QueryError
              step="Comparing containers"
              error={members.error}
              onRetry={() => {
                void members.refetch();
              }}
            />
          ) : (
            <>
              <PageSection title="Changed members">
                <DataTable
                  caption="Byte-level member comparison"
                  columns={memberColumns}
                  data={availableMembers}
                  getRowId={(row) => row.name}
                />
              </PageSection>

              <PageSection title="Line diff">
                {selectedMember === "" ? (
                  <EmptyState
                    title="No member diff to show."
                    description="Select a metadata member to inspect its line changes."
                  />
                ) : diff.isPending ? (
                  <LoadingState label="Loading line diff." />
                ) : diff.isError ? (
                  <QueryError
                    step="Loading line diff"
                    error={diff.error}
                    onRetry={() => {
                      void diff.refetch();
                    }}
                  />
                ) : (
                  <DiffView title={diff.data.member} lines={toDiffLines(diff.data.lines)} />
                )}
              </PageSection>

              <PageSection title="Hash impact">
                {hashImpact.isPending ? (
                  <LoadingState label="Computing hash impact." />
                ) : hashImpact.isError ? (
                  <QueryError
                    step="Computing hash impact"
                    error={hashImpact.error}
                    onRetry={() => {
                      void hashImpact.refetch();
                    }}
                  />
                ) : hashImpact.data.mutated.length === 0 ? (
                  <EmptyState
                    title="No recorded digests in the mutated container."
                    description="The hash file was removed or holds no digests to compare."
                  />
                ) : (
                  <div className="flex flex-col gap-xl">
                    {hashImpact.data.mutated.map((item, index) => {
                      const alg = asAlgorithm(item.algorithm);
                      const recordedValid = alg !== null && isDigestOf(item.recorded, alg);
                      const recomputedValid =
                        alg !== null &&
                        item.recomputed !== null &&
                        isDigestOf(item.recomputed, alg);
                      return (
                        <div
                          key={`${item.member}-${item.algorithm}-${String(index)}`}
                          className="flex flex-col gap-md"
                        >
                          <p className="type-label-md text-primary">
                            {item.member} (recorded in {item.recorded_in}) ·{" "}
                            {item.match ? "Match" : "Mismatch"}
                          </p>
                          {alg !== null &&
                          recordedValid &&
                          recomputedValid &&
                          item.recomputed !== null ? (
                            <div className="flex flex-wrap gap-xl">
                              <DigestGrid
                                digest={item.recorded}
                                algorithm={alg}
                                label="Recorded digest"
                              />
                              <DigestGrid
                                digest={item.recomputed}
                                algorithm={alg}
                                label="Recomputed digest"
                                compareWith={item.recorded}
                              />
                            </div>
                          ) : (
                            <p className="type-code-sm break-words text-secondary">
                              Recorded: {item.recorded} · Recomputed: {item.recomputed ?? "missing"}
                            </p>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </PageSection>
            </>
          )}
        </>
      )}
    </Page>
  );
}
