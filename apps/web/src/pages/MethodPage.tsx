import { useVerifiers } from "../api/run-sets";
import { SPECIFICATION_REVISION } from "../components/app-shell/AppShell";
import { Page, PageSection } from "../components/page/Page";
import { CapabilityTables } from "../components/run-sets/CapabilityTables";
import { DataTable, dataTableColumnHelper } from "../components/ui/DataTable";
import { ErrorState, LoadingState } from "../components/ui/states";
import { StatusMark } from "../components/ui/StatusMark";
import type { BaselineVerdict, RunResult } from "../lib/status";
import { describeApiError } from "../api/client";

interface CatalogEntry {
  id: string;
  mutation: string;
  element: string;
}

/** The mutation catalog of PRD F5. */
const catalog: CatalogEntry[] = [
  { id: "M1", mutation: "Edit a value in primary metadata", element: "information.turtle" },
  {
    id: "M2",
    mutation: "Edit primary metadata and recompute the hash file",
    element: "information.turtle, .hashes",
  },
  { id: "M3", mutation: "Edit a value in secondary metadata", element: "information.turtle.2" },
  {
    id: "M4",
    mutation: "Edit secondary metadata and update its recorded digest",
    element: ".2, information.turtle",
  },
  { id: "M5", mutation: "Edit a digest in the hash file", element: "information.turtle.hashes" },
  { id: "M6", mutation: "Remove the hash file", element: "information.turtle.hashes" },
  { id: "M7", mutation: "Remove the signature file", element: "information.turtle.sig" },
  {
    id: "M8",
    mutation: "Replace the signature with one from another key",
    element: "information.turtle.sig",
  },
  { id: "M9", mutation: "Replace the certificate chain", element: "information.turtle.cer" },
  {
    id: "M10",
    mutation: "Downgrade: remove SHA-512, keep SHA-256",
    element: "information.turtle.hashes",
  },
  { id: "M11", mutation: "Edit an evidence file (control)", element: "evidence member" },
  { id: "M12", mutation: "No change (baseline)", element: "none" },
];

const column = dataTableColumnHelper<CatalogEntry>();
const catalogColumns = column.columns([
  column.accessor("id", { header: "Id" }),
  column.accessor("mutation", { header: "Mutation" }),
  column.accessor("element", { header: "Element", meta: { mono: true } }),
]);

const results: { result: RunResult; meaning: string }[] = [
  {
    result: "detected",
    meaning: "The verifier reported the container, or the mutated element, as invalid.",
  },
  {
    result: "missed",
    meaning: "The verifier reported the container as valid although it was mutated.",
  },
  {
    result: "error",
    meaning: "The verifier crashed, timed out or produced output the adapter cannot parse.",
  },
  {
    result: "not_supported",
    meaning: "The verifier does not implement the protection that covers this element.",
  },
];

const verdicts: { verdict: BaselineVerdict; meaning: string }[] = [
  {
    verdict: "valid",
    meaning: "The verifier reported the unchanged container as valid. Its other runs count.",
  },
  {
    verdict: "invalid",
    meaning:
      "The verifier reported the unchanged container as invalid. Its other runs do not count.",
  },
  { verdict: "error", meaning: "The baseline run failed. The verifier's other runs do not count." },
];

/** The declared capability table of every verifier the service knows (GET /api/verifiers). */
function VerifierCapabilities() {
  const verifiers = useVerifiers();
  if (verifiers.isPending) return <LoadingState label="Loading the capability tables." />;
  if (verifiers.isError) {
    return (
      <ErrorState
        step="Loading the capability tables"
        detail={describeApiError(verifiers.error)}
        retryLabel="Reload capability tables"
        onRetry={() => {
          void verifiers.refetch();
        }}
      />
    );
  }
  return (
    <CapabilityTables
      entries={verifiers.data.verifiers.map((verifier) => ({
        key: verifier.key,
        displayName: verifier.display_name,
        version: verifier.version,
        mode: verifier.mode,
        confirmed: verifier.capability_confirmed,
        source: verifier.capability_source,
        protections: verifier.protections,
      }))}
    />
  );
}

/** How the experiment works; readable without signing in. */
export function MethodPage() {
  return (
    <Page
      title="Method"
      description="Build a reference container, change one metadata element, run each verifier on the changed container and record what it reports."
    >
      <PageSection title="Specification under test">
        <p className="type-body-md text-primary">{SPECIFICATION_REVISION}.</p>
        <p className="max-w-[72ch] type-body-md text-secondary">
          The draft protects container metadata in two ways: a metadata integrity hash in
          information.turtle.hashes, SHA-256 or SHA-512, and an optional X.509 signature in
          information.turtle.sig with its chain in information.turtle.cer. It does not require a
          reader to check either. The lab measures which readers do.
        </p>
      </PageSection>
      <PageSection title="What is mutated">
        <p className="max-w-[72ch] type-body-md text-secondary">
          A reference container is built to follow the draft and is reported Valid by the reference
          verifier. Each mutation changes exactly one element of a copy of it: a value in a metadata
          store, a digest, the hash file, the signature or the certificate chain. The same recipe on
          the same source always yields a byte-identical mutated container. M11 changes an evidence
          file as a control; M12 changes nothing.
        </p>
        <DataTable
          caption="Mutation catalog, one mutation per mutated container"
          captionHidden
          columns={catalogColumns}
          data={catalog}
          getRowId={(entry) => entry.id}
        />
      </PageSection>
      <PageSection title="Profiles">
        <p className="max-w-[72ch] type-body-md text-secondary">
          A coverage matrix is measured for one profile: one metadata hash algorithm (SHA-256 or
          SHA-512) and one signature form. The draft does not fix the content of
          information.turtle.sig, so the lab tests both a detached CMS signature and a raw
          signature, and every run records which form it used. Both are chosen in the header of the
          pages they change: the hash algorithm and the signature form above each matrix, the hash
          algorithm also on the mutations page.
        </p>
      </PageSection>
      <PageSection title="Results">
        <ul className="flex flex-col gap-md">
          {results.map(({ result, meaning }) => (
            <li key={result} className="flex flex-col gap-xs sm:flex-row sm:items-center sm:gap-lg">
              <StatusMark result={result} className="sm:w-40" />
              <span className="type-body-md text-secondary">{meaning}</span>
            </li>
          ))}
        </ul>
      </PageSection>
      <PageSection title="Baseline (M12)">
        <p className="type-body-md text-secondary">
          The unchanged container is run first. It records a verdict instead of a result and is
          excluded from coverage fractions.
        </p>
        <ul className="flex flex-col gap-md">
          {verdicts.map(({ verdict, meaning }) => (
            <li
              key={verdict}
              className="flex flex-col gap-xs sm:flex-row sm:items-center sm:gap-lg"
            >
              <StatusMark baseline={verdict} className="sm:w-40" />
              <span className="type-body-md text-secondary">{meaning}</span>
            </li>
          ))}
        </ul>
      </PageSection>
      <PageSection title="Coverage">
        <p className="type-body-md text-secondary">
          Coverage for a verifier is detected divided by supported, shown as a fraction and never as
          a ranking. Supported means every run except Not supported, which is decided by a
          documented capability table per verifier version.
        </p>
      </PageSection>
      <PageSection title="Capability tables">
        <p className="max-w-[72ch] type-body-md text-secondary">
          Not supported is decided by a documented capability table per verifier version, never by
          reading a verifier&apos;s output. A table stays unconfirmed until a direct test of that
          version settles it; cells measured under an unconfirmed table carry a flag.
        </p>
        <VerifierCapabilities />
      </PageSection>
      <PageSection title="Manual and imported runs">
        <p className="max-w-[72ch] type-body-md text-secondary">
          Verifiers with a graphical interface only are manual: the lab hands over the mutated
          container, and the person running the verifier records the verdict, the tool version and a
          screenshot or log. Verifiers that cannot run in the service are run with the command-line
          tool elsewhere, and their manifests are imported only when the recipe, source and mutated
          container digests match the run set&apos;s own mutation. Manual and imported results are
          marked as such everywhere they appear.
        </p>
      </PageSection>
      <PageSection title="Where runs execute">
        <p className="max-w-[72ch] type-body-md text-secondary">
          Automated runs execute inside the api, in short batches taken from a queue in PostgreSQL.
          Only the reference verifier and the OpenSSL command line run there, with an argument list,
          a 60 second timeout, a minimal environment and a fresh temporary directory. There is no
          network isolation and no separate user, so every manifest records that the run was not
          sandboxed. Third-party verifiers are never patched or wrapped in a way that changes their
          verdict.
        </p>
      </PageSection>
    </Page>
  );
}
