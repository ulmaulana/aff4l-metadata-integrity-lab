import type { CheckOut, Outcome, VerificationOut } from "../../api/types";
import { cn } from "../../lib/cn";
import { formatDigest } from "../../lib/format";
import { parseHashAlgorithm, HASH_ALGORITHM_LABELS } from "../../lib/hash";
import { formatTimestamp } from "../../lib/time";
import { EngravedDivider } from "../ui/EngravedDivider";
import { CHECK_KIND_LABELS } from "./labels";

/** Signal only for Mismatch and Invalid (DESIGN.md); the word is always shown. */
const outcomeStyles: Readonly<Record<Outcome, string>> = {
  match: "bg-on-primary text-primary",
  valid: "bg-on-primary text-primary",
  mismatch: "bg-tertiary text-primary",
  invalid: "bg-tertiary text-primary",
  absent: "text-secondary",
};

function OutcomeWord({ check }: { check: CheckOut }) {
  return (
    <span
      data-outcome={check.outcome}
      className={cn(
        "inline-flex h-7 items-center px-sm type-label-md",
        outcomeStyles[check.outcome],
      )}
    >
      {check.label}
    </span>
  );
}

function algorithmLabel(algorithm: string): string {
  const known = parseHashAlgorithm(algorithm.toLowerCase());
  return known === null ? algorithm : HASH_ALGORITHM_LABELS[known];
}

function DigestLine({ label, hex }: { label: string; hex: string }) {
  return (
    <div className="flex flex-col gap-xs sm:flex-row sm:gap-md">
      <span className="w-24 shrink-0 type-label-sm text-secondary">{label}</span>
      <code className="min-w-0 type-code-sm break-words text-primary">{formatDigest(hex)}</code>
    </div>
  );
}

function CheckRow({ check }: { check: CheckOut }) {
  return (
    <div className="flex flex-col gap-sm py-md">
      <div className="flex flex-wrap items-start justify-between gap-md">
        <div className="flex min-w-0 flex-col gap-xs">
          <span className="type-headline-md text-primary">{CHECK_KIND_LABELS[check.kind]}</span>
          <code className="type-code-sm break-words text-secondary">{check.member}</code>
        </div>
        <OutcomeWord check={check} />
      </div>
      <p className="type-body-sm text-secondary">{check.detail}</p>
      {check.algorithm === null ? null : (
        <p className="type-label-sm text-secondary">{algorithmLabel(check.algorithm)}</p>
      )}
      {check.recorded === null ? null : <DigestLine label="Recorded" hex={check.recorded} />}
      {check.computed === null ? null : <DigestLine label="Computed" hex={check.computed} />}
    </div>
  );
}

/** Every check of the reference verifier (PRD F4), each with its own result. */
export function CheckList({ verification }: { verification: VerificationOut }) {
  const failed = verification.checks.filter(
    (check) => check.outcome === "mismatch" || check.outcome === "invalid",
  ).length;
  return (
    <div className="flex flex-col gap-sm">
      <p className="type-body-md text-primary">
        {verification.valid
          ? "Every check holds."
          : `${String(failed)} ${failed === 1 ? "check does" : "checks do"} not hold.`}
      </p>
      <p className="type-label-sm text-secondary">
        Reference verifier {verification.verifier_version} · {verification.spec_revision} · checked{" "}
        {formatTimestamp(verification.verified_at)}
        {verification.openssl_version === null ? "" : ` · ${verification.openssl_version}`}
      </p>
      <ul aria-label="Checks" className="flex flex-col">
        {verification.checks.map((check, index) => (
          <li key={`${check.kind}-${check.member}-${String(index)}`} className="flex flex-col">
            <CheckRow check={check} />
            {index < verification.checks.length - 1 ? <EngravedDivider /> : null}
          </li>
        ))}
      </ul>
      {verification.notes.length === 0 ? null : (
        <ul aria-label="Notes" className="flex flex-col gap-xs">
          {verification.notes.map((note) => (
            <li key={note} className="type-body-sm text-secondary">
              {note}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
