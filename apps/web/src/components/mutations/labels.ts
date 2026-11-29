import type { VerifierOut } from "../../api/mutations";

/** Protections as coverage_core names them (coverage_core.capability.Protection). */
const PROTECTION_LABELS: Readonly<Record<string, string>> = {
  "primary_hash.sha256": "Primary metadata hash, SHA-256",
  "primary_hash.sha512": "Primary metadata hash, SHA-512",
  "secondary_hash.sha256": "Secondary metadata digest, SHA-256",
  "secondary_hash.sha512": "Secondary metadata digest, SHA-512",
  "signature.cms": "Signature, detached CMS",
  "signature.raw": "Signature, raw",
  stream_hash: "Evidence stream hash",
};

export function protectionLabel(protection: string): string {
  return PROTECTION_LABELS[protection] ?? protection;
}

/** How a verifier's runs are made, in one sentence. */
export function verifierModeDescription(
  verifier: Pick<VerifierOut, "mode" | "runs_in_service">,
): string {
  if (verifier.mode === "manual") {
    return "Manual: the run waits until you record what the verifier reported.";
  }
  if (verifier.runs_in_service) return "Automated: runs in the service.";
  return "Automated outside the service: the run waits for a manifest imported from the command-line tool.";
}

/** A reason the api gives as a clause ("the container has no ..."), ended as a sentence. */
export function reasonSentence(reason: string | null): string {
  const trimmed = (reason ?? "").trim();
  if (trimmed === "") return "no reason was given.";
  return /[.!?]$/.test(trimmed) ? trimmed : `${trimmed}.`;
}
