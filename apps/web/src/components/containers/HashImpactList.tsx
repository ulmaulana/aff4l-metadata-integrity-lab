import type { HashImpactOut } from "../../api/types";
import { cn } from "../../lib/cn";
import { formatDigest } from "../../lib/format";
import { HASH_ALGORITHM_LABELS, isDigestOf, parseHashAlgorithm } from "../../lib/hash";
import { DigestGrid } from "../ui/DigestGrid";
import { EngravedDivider } from "../ui/EngravedDivider";

function MatchWord({ match }: { match: boolean }) {
  return (
    <span
      data-match={match}
      className={cn(
        "inline-flex h-7 items-center px-sm type-label-md text-primary",
        match ? "bg-on-primary" : "bg-tertiary",
      )}
    >
      {match ? "Match" : "Mismatch"}
    </span>
  );
}

function ImpactItem({ impact }: { impact: HashImpactOut }) {
  const algorithm = parseHashAlgorithm(impact.algorithm.toLowerCase());
  const algorithmLabel = algorithm === null ? impact.algorithm : HASH_ALGORITHM_LABELS[algorithm];
  const recordedDrawable = algorithm !== null && isDigestOf(impact.recorded, algorithm);
  const recomputed = impact.recomputed;

  return (
    <div className="flex flex-col gap-md py-md">
      <div className="flex flex-wrap items-start justify-between gap-md">
        <div className="flex min-w-0 flex-col gap-xs">
          <code className="type-code-sm break-words text-primary">{impact.member}</code>
          <span className="type-label-sm text-secondary">
            {algorithmLabel} recorded in <span className="type-code-sm">{impact.recorded_in}</span>
          </span>
        </div>
        <MatchWord match={impact.match} />
      </div>
      {recomputed === null ? (
        <p className="type-body-sm text-secondary">
          Not recomputed: {impact.member} is not in the container.
        </p>
      ) : null}
      {algorithm !== null && recordedDrawable ? (
        <div className="grid gap-lg sm:grid-cols-2">
          <DigestGrid
            digest={impact.recorded}
            algorithm={algorithm}
            label={`Recorded in ${impact.recorded_in}`}
          />
          {recomputed !== null && isDigestOf(recomputed, algorithm) ? (
            <DigestGrid
              digest={recomputed}
              algorithm={algorithm}
              label={`Recomputed from ${impact.member}`}
              compareWith={impact.recorded}
            />
          ) : null}
        </div>
      ) : (
        <div className="flex flex-col gap-xs">
          <p className="type-body-sm text-secondary">
            The recorded value is not a {algorithmLabel} digest, so it has no bit grid.
          </p>
          <code className="type-code-sm break-words text-primary">{impact.recorded}</code>
          {recomputed === null ? null : (
            <code className="type-code-sm break-words text-primary">
              {formatDigest(recomputed)}
            </code>
          )}
        </div>
      )}
    </div>
  );
}

/** Recorded against recomputed digests (PRD F9), with the differing bits drawn in signal. */
export function HashImpactList({ label, impacts }: { label: string; impacts: HashImpactOut[] }) {
  if (impacts.length === 0) {
    return <p className="type-body-sm text-secondary">No recorded digests in this container.</p>;
  }
  return (
    <ul aria-label={label} className="flex flex-col">
      {impacts.map((impact, index) => (
        <li key={`${impact.member}-${impact.algorithm}-${impact.recorded_in}`}>
          <ImpactItem impact={impact} />
          {index < impacts.length - 1 ? <EngravedDivider /> : null}
        </li>
      ))}
    </ul>
  );
}
