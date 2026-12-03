import { useQuery } from "@tanstack/react-query";
import { useId } from "react";
import { Link, useSearchParams } from "react-router";
import * as api from "../api/endpoints";
import { queryKeys, useCatalog } from "../api/queries";
import type { MutationId, SignatureForm } from "../api/types";
import { HASH_PARAM, useHashAlgorithm } from "../app/hash-algorithm";
import { CoverageMatrix } from "../components/coverage/CoverageMatrix";
import { DemoNotice, Page, PageSection } from "../components/page/Page";
import { ProfileControls, SIGNATURE_FORM_LABELS } from "../components/page/ProfileControls";
import { isNotFound } from "../components/page/SignInPrompt";
import { Button } from "../components/ui/Button";
import { CodeViewer } from "../components/ui/CodeViewer";
import { DisplayNumeral, DisplayRow } from "../components/ui/DisplayRow";
import { EngravedDivider } from "../components/ui/EngravedDivider";
import { StatusMark } from "../components/ui/StatusMark";
import { TonalNumeralStack } from "../components/ui/TonalNumeralStack";
import { EmptyState, LoadingState } from "../components/ui/states";
import { formatDigest } from "../lib/format";
import { HASH_ALGORITHM_LABELS } from "../lib/hash";
import { formatTimestamp } from "../lib/time";

const SIGNATURE_PARAM = "signature";
const RUN_PARAM = "run";

/** The five workflow pages in order, one plain sentence each (DESIGN.md "Layout"). */
const LAB_STEPS = [
  {
    to: "/containers",
    label: "Containers",
    text: "Build a reference container from the sample files, or upload one.",
  },
  {
    to: "/mutations",
    label: "Mutations",
    text: "Apply a mutation: one controlled change to one metadata element.",
  },
  {
    to: "/runs",
    label: "Runs",
    text: "The runs execute each chosen verifier on the mutated container.",
  },
  {
    to: "/coverage",
    label: "Coverage",
    text: "Read the coverage matrix: which verifier detected which mutation.",
  },
  {
    to: "/diff",
    label: "Diff",
    text: "Open a metadata diff to see what the mutation changed and its hash impact.",
  },
] as const;

/** Where to start: the five steps of the lab, each linking to its page. */
function LabSteps() {
  const { algorithm } = useHashAlgorithm();
  const headingId = useId();
  const search = `?${HASH_PARAM}=${algorithm}`;
  return (
    <section aria-labelledby={headingId} className="flex flex-col gap-sm">
      <h2 id={headingId} className="type-headline-md text-primary">
        How the lab works
      </h2>
      <ol className="grid gap-x-lg gap-y-md sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5">
        {LAB_STEPS.map((step, index) => (
          <li key={step.to} className="flex flex-col gap-xs">
            <span className="flex items-baseline gap-sm">
              <span aria-hidden="true" className="type-code-sm text-secondary">
                {index + 1}
              </span>
              <Link
                to={{ pathname: step.to, search }}
                className="type-label-md text-primary underline underline-offset-2"
              >
                {step.label}
              </Link>
            </span>
            <p className="type-body-sm text-secondary">{step.text}</p>
          </li>
        ))}
      </ol>
    </section>
  );
}

const SIGN_IN_ERRORS: Readonly<Record<string, string>> = {
  cancelled: "Sign-in was cancelled at the provider.",
  state_mismatch: "Sign-in check failed: the state did not match this browser.",
  provider_error: "The sign-in provider did not complete the request.",
  invalid_id_token: "The identity token from the provider did not verify.",
  account_deleted: "This account is scheduled for deletion and cannot sign in.",
  account_suspended: "This account is suspended. Contact the project owner.",
};

function parseSignature(raw: string | null): SignatureForm {
  return raw === "raw" ? "raw" : "cms";
}

function parseRunId(raw: string | null): number | null {
  if (raw === null || !/^\d+$/.test(raw)) return null;
  return Number(raw);
}

/** Public entry: the demonstration run set, readable without signing in (PRD F11). */
export function HomePage() {
  const { algorithm } = useHashAlgorithm();
  const [searchParams, setSearchParams] = useSearchParams();
  const signatureForm = parseSignature(searchParams.get(SIGNATURE_PARAM));
  const selectedRunId = parseRunId(searchParams.get(RUN_PARAM));
  const signInError = searchParams.get("sign_in_error");
  const signatureLabel = SIGNATURE_FORM_LABELS[signatureForm];

  const demo = useQuery({
    queryKey: queryKeys.demoRunSet,
    queryFn: ({ signal }) => api.getDemoRunSet(signal),
    retry: false,
  });

  const hasDemo = demo.data?.run_set !== undefined;

  const matrix = useQuery({
    queryKey: queryKeys.demoMatrix(algorithm, signatureForm),
    queryFn: ({ signal }) => api.getDemoMatrix(algorithm, signatureForm, signal),
    enabled: hasDemo,
    retry: false,
  });

  const catalog = useCatalog(algorithm, signatureForm);

  const selectedRun = useQuery({
    queryKey: ["demo", "run", selectedRunId],
    queryFn: ({ signal }) => api.getDemoRun(selectedRunId ?? 0, signal),
    enabled: hasDemo && selectedRunId !== null,
    retry: false,
  });

  const titles: Partial<Record<MutationId, string>> = {};
  for (const entry of catalog.data?.entries ?? []) {
    titles[entry.id] = entry.title;
  }

  const missedTotal =
    matrix.data === undefined
      ? 0
      : matrix.data.column_summaries
          .filter((summary) => summary.counts)
          .reduce((sum, summary) => sum + summary.missed, 0);

  return (
    <Page
      eyebrow="Demonstration data"
      title="Demonstration run set"
      description={`Which verifier detects which metadata mutation in an AFF4-L v1.0 Alpha container. Showing ${HASH_ALGORITHM_LABELS[algorithm]} metadata hashes · ${signatureLabel}.`}
      actions={
        <ProfileControls
          signature={{
            value: signatureForm,
            onValueChange: (next) => {
              setSearchParams(
                (current) => {
                  const params = new URLSearchParams(current);
                  params.set(SIGNATURE_PARAM, next);
                  return params;
                },
                { replace: true },
              );
            },
          }}
        />
      }
    >
      {signInError !== null && SIGN_IN_ERRORS[signInError] !== undefined ? (
        <p
          role="alert"
          className="border-l-2 border-l-primary bg-on-primary px-md py-sm type-body-sm text-primary"
        >
          {SIGN_IN_ERRORS[signInError]}
        </p>
      ) : null}

      <LabSteps />
      <DemoNotice />

      {demo.isPending ? (
        <LoadingState label="Loading demonstration run set." />
      ) : !hasDemo || demo.data === undefined || (demo.isError && isNotFound(demo.error)) ? (
        <EmptyState
          title="No demonstration runs yet."
          description="The coverage matrix of the demonstration run set appears here once it has been built from the bundled sample files."
          action={
            <Button asChild variant="secondary">
              <Link to="/method">Read the method</Link>
            </Button>
          }
        />
      ) : matrix.isPending || matrix.data === undefined ? (
        <LoadingState label="Loading demonstration coverage matrix." />
      ) : (
        <>
          <div className="flex flex-wrap items-start justify-between gap-xl">
            <div className="flex min-w-0 flex-1 flex-col gap-md">
              <DisplayRow
                label="Run set"
                name={demo.data.run_set.name}
                value={<DisplayNumeral>{demo.data.run_set.run_count}</DisplayNumeral>}
                unit="runs"
              />
              <EngravedDivider />
              <div className="flex flex-wrap gap-sm">
                <Button asChild variant="secondary">
                  <a href="/api/demo/export.csv" download>
                    Export CSV
                  </a>
                </Button>
                <Button asChild variant="secondary">
                  <a href="/api/demo/export.json" download>
                    Export JSON
                  </a>
                </Button>
                <Button asChild variant="secondary">
                  <Link to="/method">Read the method</Link>
                </Button>
              </div>
            </div>
            <TonalNumeralStack
              label="Demonstration coverage summary"
              context={{ value: matrix.data.supported_total, unit: "supported" }}
              middle={{ value: matrix.data.detected_total, unit: "detected" }}
              verdict={{ value: missedTotal, unit: "missed" }}
            />
          </div>

          <EngravedDivider />

          <CoverageMatrix
            caption={`Demonstration coverage matrix, ${HASH_ALGORITHM_LABELS[algorithm]}, ${signatureLabel}`}
            matrix={matrix.data}
            verifiers={demo.data.run_set.plan.verifiers}
            mutationTitles={titles}
            selectedRunId={selectedRunId}
            runHref={(runId) => {
              const params = new URLSearchParams(searchParams);
              params.set(RUN_PARAM, String(runId));
              return `/?${params.toString()}`;
            }}
          />

          {selectedRunId !== null ? (
            <PageSection title={`Run ${String(selectedRunId)}`}>
              {selectedRun.isPending ? (
                <LoadingState label="Loading run manifest." />
              ) : selectedRun.data === undefined ? (
                <EmptyState
                  title="Run not found."
                  description="Choose another cell in the coverage matrix to inspect its manifest."
                />
              ) : (
                <div className="flex flex-col gap-md">
                  <div className="flex flex-wrap items-center gap-lg">
                    {selectedRun.data.baseline_verdict !== null ? (
                      <StatusMark baseline={selectedRun.data.baseline_verdict} />
                    ) : selectedRun.data.result !== null ? (
                      <StatusMark result={selectedRun.data.result} />
                    ) : null}
                    <span className="type-label-md text-primary">
                      {selectedRun.data.catalog_id} · {selectedRun.data.verifier.display_name}{" "}
                      {selectedRun.data.verifier.version}
                    </span>
                    {selectedRun.data.finished_at === null ? null : (
                      <span className="type-code-sm text-secondary">
                        {formatTimestamp(selectedRun.data.finished_at)}
                      </span>
                    )}
                    {selectedRun.data.imported ? (
                      <span className="type-label-sm text-secondary">Imported</span>
                    ) : null}
                    {selectedRun.data.manual ? (
                      <span className="type-label-sm text-secondary">Manually recorded</span>
                    ) : null}
                  </div>
                  {selectedRun.data.manifest === null ? null : (
                    <div className="flex flex-col gap-sm">
                      <p className="type-body-sm text-secondary">
                        Specification: {selectedRun.data.manifest.spec_revision} · Container digest{" "}
                        <code className="type-code-sm text-primary">
                          {formatDigest(selectedRun.data.manifest.container_digest)}
                        </code>{" "}
                        · Duration {selectedRun.data.manifest.duration_ms} ms · Sandboxed:{" "}
                        {selectedRun.data.manifest.sandboxed ? "yes" : "no"}
                        {selectedRun.data.manifest.openssl_version === null
                          ? ""
                          : ` · ${selectedRun.data.manifest.openssl_version}`}
                      </p>
                      <CodeViewer title="Verifier output" code={selectedRun.data.manifest.output} />
                    </div>
                  )}
                </div>
              )}
            </PageSection>
          ) : null}
        </>
      )}
    </Page>
  );
}
