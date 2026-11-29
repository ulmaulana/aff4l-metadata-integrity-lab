import { Link, useSearchParams } from "react-router";
import { ApiError } from "../api/client";
import {
  useHashImpact,
  useMutationChoices,
  useMutationDiff,
  useMutationMembers,
} from "../api/containers";
import type { DiffLineOut, MemberChangeOut, MemberRole, MutationOut } from "../api/types";
import { SessionGate } from "../components/account/SessionGate";
import { SignedOutState } from "../components/account/SignedOutState";
import { HashImpactList } from "../components/containers/HashImpactList";
import { Page, PageSection } from "../components/page/Page";
import { Button } from "../components/ui/Button";
import { DiffView, type DiffLine } from "../components/ui/DiffView";
import { SelectField } from "../components/ui/SelectField";
import { EmptyState, ErrorState, LoadingState } from "../components/ui/states";

const MUTATION_PARAM = "mutation";
const MEMBER_PARAM = "member";

function parseId(raw: string | null): number | null {
  if (raw === null || !/^[1-9]\d{0,15}$/.test(raw)) return null;
  const value = Number(raw);
  return Number.isSafeInteger(value) ? value : null;
}

const STATUS_WORDS: Readonly<Record<MemberChangeOut["status"], string>> = {
  unchanged: "unchanged",
  modified: "modified",
  added: "added",
  removed: "removed",
};

/** The API's line operations in the diff view's terms. */
export function toDiffLines(lines: DiffLineOut[]): DiffLine[] {
  return lines.map((line) => {
    const kind = line.op === "equal" ? "context" : line.op === "removed" ? "original" : "changed";
    return {
      kind,
      text: line.text,
      ...(line.source_line === null ? {} : { originalNumber: line.source_line }),
      ...(line.mutated_line === null ? {} : { changedNumber: line.mutated_line }),
    };
  });
}

/** Roles of the members the line diff compares (PRD F9); any other Turtle member counts too. */
const METADATA_ROLES: ReadonlySet<MemberRole> = new Set<MemberRole>([
  "primary_metadata",
  "secondary_metadata",
  "hash_file",
]);

/** A metadata member: the primary or a secondary store, a hash file, or another Turtle member. */
export function isMetadataMember(member: MemberChangeOut): boolean {
  return member.turtle || METADATA_ROLES.has(member.role);
}

/** The member to show first: the first changed metadata member, else the first metadata member. */
export function defaultMember(members: readonly MemberChangeOut[]): string | null {
  const metadata = members.filter(isMetadataMember);
  return (
    metadata.find((member) => member.status !== "unchanged")?.name ?? metadata[0]?.name ?? null
  );
}

function mutationLabel(mutation: MutationOut): string {
  return `${mutation.catalog_id} · ${mutation.title} · container ${String(mutation.source_container_id)} to ${String(mutation.mutated_container_id)}`;
}

function errorView(step: string, retryLabel: string, error: Error, retry: () => void) {
  return <ErrorState step={step} detail={error.message} retryLabel={retryLabel} onRetry={retry} />;
}

/** What a visitor reads here, and what a session that expired meanwhile shows. */
const VISITOR = {
  title: "Sign in to compare metadata.",
  description:
    "The diff shows line by line how a mutation changed a metadata member, and where the recorded and recomputed digests differ.",
  work: "Once signed in, you choose one of your mutations and compare its mutated container with the source container.",
  next: "/diff",
} as const;

function DiffBody() {
  const [searchParams, setSearchParams] = useSearchParams();
  const mutationId = parseId(searchParams.get(MUTATION_PARAM));
  const choices = useMutationChoices();
  const members = useMutationMembers(mutationId);
  const chosenMember = searchParams.get(MEMBER_PARAM);
  // Only metadata members have a line diff; evidence and signature bytes do not.
  const memberList = (members.data?.members ?? []).filter(isMetadataMember);
  const member =
    chosenMember !== null && memberList.some((item) => item.name === chosenMember)
      ? chosenMember
      : defaultMember(memberList);
  const diff = useMutationDiff(mutationId, member);
  const impact = useHashImpact(mutationId);

  const update = (changes: Record<string, string | null>) => {
    setSearchParams((current) => {
      const next = new URLSearchParams(current);
      for (const [key, value] of Object.entries(changes)) {
        if (value === null) next.delete(key);
        else next.set(key, value);
      }
      return next;
    });
  };

  if (choices.isPending) return <LoadingState label="Loading mutations" />;
  if (choices.isError) {
    if (choices.error instanceof ApiError && choices.error.status === 401) {
      return <SignedOutState {...VISITOR} />;
    }
    return errorView(
      "Loading mutations",
      "Load mutations",
      choices.error,
      () => void choices.refetch(),
    );
  }
  if (choices.data.items.length === 0) {
    return (
      <EmptyState
        title="No mutations yet."
        description="Apply a mutation to a container to compare its metadata with the source here."
        action={
          <Button asChild variant="secondary">
            <Link to="/mutations">Open mutations</Link>
          </Button>
        }
      />
    );
  }

  const mutationOptions = [
    { value: "", label: "Choose a mutation" },
    ...choices.data.items.map((item) => ({ value: String(item.id), label: mutationLabel(item) })),
  ];

  return (
    <>
      <div className="flex flex-col gap-md sm:flex-row sm:items-start">
        <SelectField
          label="Mutation"
          options={mutationOptions}
          value={mutationId === null ? "" : String(mutationId)}
          onChange={(event) => {
            const value = event.currentTarget.value;
            update({ [MUTATION_PARAM]: value === "" ? null : value, [MEMBER_PARAM]: null });
          }}
          className="w-full sm:max-w-[40rem]"
        />
        {mutationId !== null && memberList.length > 0 ? (
          <SelectField
            label="Member"
            options={memberList.map((item) => ({
              value: item.name,
              label: `${item.name} (${STATUS_WORDS[item.status]})`,
            }))}
            value={member ?? ""}
            onChange={(event) => {
              update({ [MEMBER_PARAM]: event.currentTarget.value });
            }}
            className="w-full sm:max-w-[24rem]"
          />
        ) : null}
      </div>

      {mutationId === null ? (
        <EmptyState
          title="No mutation selected."
          description="Choose a mutation to compare its metadata with the source container."
        />
      ) : (
        <>
          <PageSection title="Line diff">
            {members.isPending || (member !== null && diff.isPending) ? (
              <LoadingState label="Loading the diff" />
            ) : members.isError ? (
              errorView(
                "Loading the members",
                "Load members",
                members.error,
                () => void members.refetch(),
              )
            ) : diff.isError ? (
              errorView("Loading the diff", "Load diff", diff.error, () => void diff.refetch())
            ) : diff.data === undefined ? (
              <EmptyState
                title="No metadata member to compare."
                description="Neither container has a metadata member: no information.turtle, secondary store, hash file or other Turtle member."
              />
            ) : (
              <DiffView title={diff.data.member} lines={toDiffLines(diff.data.lines)} />
            )}
          </PageSection>
          <PageSection title="Hash impact">
            {impact.isPending ? (
              <LoadingState label="Loading the hash impact" />
            ) : impact.isError ? (
              errorView(
                "Loading the hash impact",
                "Load hash impact",
                impact.error,
                () => void impact.refetch(),
              )
            ) : (
              <div className="flex flex-col gap-lg">
                <div className="flex flex-col gap-sm">
                  <h3 className="type-label-md text-secondary">Mutated container</h3>
                  <HashImpactList label="Mutated container" impacts={impact.data.mutated} />
                </div>
                <div className="flex flex-col gap-sm">
                  <h3 className="type-label-md text-secondary">Source container</h3>
                  <HashImpactList label="Source container" impacts={impact.data.source} />
                </div>
              </div>
            )}
          </PageSection>
        </>
      )}
    </>
  );
}

/** Metadata diff between a mutation's source and mutated container (PRD F9). */
export function DiffPage() {
  return (
    <Page
      title="Metadata diff"
      description="Line diff of a metadata member between the source and the mutated container, with the hash impact as dot grids."
    >
      <SessionGate
        signInTitle={VISITOR.title}
        signInDescription={VISITOR.description}
        signInWork={VISITOR.work}
        next={VISITOR.next}
      >
        {() => <DiffBody />}
      </SessionGate>
    </Page>
  );
}
