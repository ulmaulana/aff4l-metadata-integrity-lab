import type { PlanOut } from "../../api/run-sets";
import { formatDigest } from "../../lib/format";
import { SIGNATURE_FORM_LABELS, profileLabel } from "./profile";

const MODE_LABELS = {
  automated: "automated",
  manual: "manual",
} as const;

/** What the run set was created with: sources, profiles, mutations and verifiers. */
export function PlanSummary({ plan }: { plan: PlanOut }) {
  return (
    <dl className="grid grid-cols-1 gap-y-sm sm:grid-cols-[max-content_minmax(0,1fr)] sm:gap-x-lg">
      <dt className="type-label-sm text-secondary">Sources</dt>
      <dd className="flex flex-col gap-xs">
        {plan.sources.map((source) => (
          <span key={source.signature_form} className="type-body-sm text-primary">
            {SIGNATURE_FORM_LABELS[source.signature_form]}: container {source.container_id},{" "}
            <code className="type-code-sm break-words">{formatDigest(source.digest)}</code>
          </span>
        ))}
      </dd>
      <dt className="type-label-sm text-secondary">Profiles</dt>
      <dd className="type-body-sm text-primary">{plan.profiles.map(profileLabel).join(", ")}</dd>
      <dt className="type-label-sm text-secondary">Mutations</dt>
      <dd className="type-body-sm text-primary">{plan.mutations.join(", ")}</dd>
      <dt className="type-label-sm text-secondary">Verifiers</dt>
      <dd className="flex flex-col gap-xs">
        {plan.verifiers.map((verifier) => (
          <span key={verifier.key} className="type-body-sm text-primary">
            {verifier.key} {verifier.version} ({MODE_LABELS[verifier.mode]}
            {verifier.in_service ? ", runs in the service" : ""})
          </span>
        ))}
      </dd>
    </dl>
  );
}
