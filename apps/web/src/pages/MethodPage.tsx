import { SPECIFICATION_REVISION } from "../components/app-shell/AppShell";
import { Page, PageSection } from "../components/page/Page";
import { DataTable, dataTableColumnHelper } from "../components/ui/DataTable";
import { StatusMark } from "../components/ui/StatusMark";
import type { BaselineVerdict, RunResult } from "../lib/status";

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

/** How the experiment works; readable without signing in. */
export function MethodPage() {
  return (
    <Page
      title="Method"
      description="Build a reference container, change one metadata element, run each verifier on the changed container and record what it reports."
    >
      <PageSection title="Specification under test">
        <p className="type-body-md text-primary">{SPECIFICATION_REVISION}.</p>
      </PageSection>
      <PageSection title="Profiles">
        <p className="max-w-[72ch] type-body-md text-secondary">
          A coverage matrix is measured for one profile: one metadata hash algorithm (SHA-256 or
          SHA-512) and one signature form (detached CMS or raw signature). Both are chosen in the
          header of the pages they change: the hash algorithm and the signature form above each
          matrix, and the hash algorithm on the mutations page.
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
      <PageSection title="Mutation catalog">
        <DataTable
          caption="Mutation catalog, one mutation per mutated container"
          captionHidden
          columns={catalogColumns}
          data={catalog}
          getRowId={(entry) => entry.id}
        />
      </PageSection>
    </Page>
  );
}
