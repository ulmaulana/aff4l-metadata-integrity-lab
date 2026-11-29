import type { UseQueryResult } from "@tanstack/react-query";
import { useId } from "react";
import {
  sameProfile,
  type CatalogOut,
  type MatrixOut,
  type Profile,
  type SkippedOut,
} from "../../api/run-sets";
import type { MutationId } from "../../api/types";
import { padCount } from "../../lib/format";
import { CoverageMatrix } from "../coverage/CoverageMatrix";
import { DisplayNumeral, DisplayRow } from "../ui/DisplayRow";
import { EngravedDivider } from "../ui/EngravedDivider";
import { EmptyState, ErrorState, LoadingState } from "../ui/states";
import { matrixCaption, profileLabel } from "./profile";
import { describeApiError } from "../../api/client";

/** Mutation titles by id from the catalog, for the matrix row headers. */
export function catalogTitles(
  catalog: CatalogOut | undefined,
): Partial<Record<MutationId, string>> {
  return Object.fromEntries((catalog?.entries ?? []).map((entry) => [entry.id, entry.title]));
}

export interface MatrixViewProps {
  matrix: UseQueryResult<MatrixOut>;
  profile: Profile;
  mutationTitles: Readonly<Partial<Record<MutationId, string>>>;
  /** Mutations the API did not apply to this profile's source (run set plan). */
  skipped: readonly SkippedOut[];
  runHref?: (runId: number) => string;
  selectedRunId?: number | null;
}

/**
 * The coverage matrix of one profile with its loud total on the right. Every
 * number is the API's: the browser renders the server's summaries as given.
 */
export function MatrixView({
  matrix,
  profile,
  mutationTitles,
  skipped,
  runHref,
  selectedRunId = null,
}: MatrixViewProps) {
  const skippedId = useId();
  const skippedHere = skipped.filter((item) => sameProfile(item.profile, profile));

  if (matrix.isPending) return <LoadingState label="Loading the coverage matrix." />;
  if (matrix.isError) {
    return (
      <ErrorState
        step="Loading the coverage matrix"
        detail={describeApiError(matrix.error)}
        retryLabel="Reload matrix"
        onRetry={() => {
          void matrix.refetch();
        }}
      />
    );
  }

  const data = matrix.data;
  if (data.columns.length === 0 || data.rows.length === 0) {
    return (
      <EmptyState
        title="No runs in this profile yet."
        description="Results appear here as the queue processes each run. Each cell opens its run."
      />
    );
  }

  return (
    <div className="flex min-w-0 flex-col gap-lg">
      <DisplayRow
        label="Counted verifiers only; the baseline M12 is never counted"
        name={`Coverage, ${profileLabel(profile)}`}
        value={
          <DisplayNumeral>
            {padCount(data.detected_total)} / {padCount(data.supported_total)}
          </DisplayNumeral>
        }
        unit="detected / supported"
      />
      <EngravedDivider />
      <CoverageMatrix
        caption={matrixCaption(profile)}
        matrix={data}
        mutationTitles={mutationTitles}
        {...(runHref === undefined ? {} : { runHref })}
        selectedRunId={selectedRunId}
      />
      {skippedHere.length === 0 ? null : (
        <div className="flex flex-col gap-xs">
          <p id={skippedId} className="type-label-md text-primary">
            Not applied to this profile&apos;s source
          </p>
          <ul aria-labelledby={skippedId} className="flex flex-col gap-xs">
            {skippedHere.map((item) => (
              <li key={item.mutation} className="type-body-sm text-secondary">
                <span className="type-label-md text-primary">{item.mutation}</span>: {item.reason}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
