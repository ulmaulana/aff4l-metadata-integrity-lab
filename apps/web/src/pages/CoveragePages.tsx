import { Link, useParams, useSearchParams } from "react-router";
import { useHashAlgorithm } from "../app/hash-algorithm";
import { Page } from "../components/page/Page";
import { Button } from "../components/ui/Button";
import { SegmentedControl } from "../components/ui/SegmentedControl";
import { EmptyState } from "../components/ui/states";
import { HASH_ALGORITHM_LABELS } from "../lib/hash";

export type SignatureForm = "cms" | "raw";

/** URL search parameter that carries the signature form on the coverage page. */
export const SIGNATURE_PARAM = "signature";

const signatureOptions = [
  { value: "cms", label: "Detached CMS" },
  { value: "raw", label: "Raw signature" },
] as const satisfies readonly { value: SignatureForm; label: string }[];

function parseSignatureForm(value: string | null): SignatureForm {
  return value === "raw" ? "raw" : "cms";
}

/** /coverage without a run set: points to where run sets are opened. */
export function CoverageIndexPage() {
  return (
    <Page
      title="Coverage"
      description="Mutations as rows, verifiers as columns, one result per cell."
    >
      <EmptyState
        title="No run set selected."
        description="Open a run set from Runs to see its coverage matrix."
        action={
          <Button asChild variant="secondary">
            <Link to="/runs">Open runs</Link>
          </Button>
        }
      />
    </Page>
  );
}

/** Coverage matrix of one run set (PRD F8). */
export function CoverageMatrixPage() {
  const { runSetId = "" } = useParams();
  const { algorithm } = useHashAlgorithm();
  const [searchParams, setSearchParams] = useSearchParams();
  const signatureForm = parseSignatureForm(searchParams.get(SIGNATURE_PARAM));
  const signatureLabel = signatureOptions.find((option) => option.value === signatureForm)?.label;

  return (
    <Page
      eyebrow="Run set"
      title="Coverage matrix"
      description={
        <>
          Run set <code className="type-code-sm text-primary">{runSetId}</code> ·{" "}
          {HASH_ALGORITHM_LABELS[algorithm]} · {signatureLabel}
        </>
      }
      actions={
        <SegmentedControl
          label="Signature form"
          options={signatureOptions}
          value={signatureForm}
          onValueChange={(next) => {
            setSearchParams(
              (current) => {
                const params = new URLSearchParams(current);
                params.set(SIGNATURE_PARAM, next);
                return params;
              },
              { replace: true },
            );
          }}
        />
      }
    >
      <EmptyState
        title="No results in this run set yet."
        description="Run a mutation to fill the matrix. Each cell opens its run."
        action={
          <Button asChild variant="primary">
            <Link to="/mutations">Run mutation</Link>
          </Button>
        }
      />
    </Page>
  );
}
