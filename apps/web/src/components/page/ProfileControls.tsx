import type { SignatureForm } from "../../api/types";
import { useHashAlgorithm } from "../../app/hash-algorithm";
import { HASH_ALGORITHMS, HASH_ALGORITHM_LABELS } from "../../lib/hash";
import { SegmentedControl } from "../ui/SegmentedControl";

const hashOptions = HASH_ALGORITHMS.map((value) => ({
  value,
  label: HASH_ALGORITHM_LABELS[value],
}));

export const SIGNATURE_FORM_LABELS: Readonly<Record<SignatureForm, string>> = {
  cms: "Detached CMS",
  raw: "Raw signature",
};

export const signatureOptions = [
  { value: "cms", label: SIGNATURE_FORM_LABELS.cms },
  { value: "raw", label: SIGNATURE_FORM_LABELS.raw },
] as const satisfies readonly { value: SignatureForm; label: string }[];

export interface ProfileControlsProps {
  /** The signature form and its setter, on pages whose matrix it changes. */
  signature?: { value: SignatureForm; onValueChange: (form: SignatureForm) => void };
}

/**
 * The segmented controls of a page header (DESIGN.md "Segmented control"):
 * the hash algorithm, which every page shares through the `hash` URL
 * parameter, and the signature form where the page has one. Each sits under
 * its visible label.
 */
export function ProfileControls({ signature }: ProfileControlsProps) {
  const { algorithm, setAlgorithm } = useHashAlgorithm();
  return (
    <div className="flex flex-wrap items-end gap-x-lg gap-y-md">
      <SegmentedControl
        label="Hash algorithm"
        labelVisible
        options={hashOptions}
        value={algorithm}
        onValueChange={setAlgorithm}
      />
      {signature === undefined ? null : (
        <SegmentedControl
          label="Signature form"
          labelVisible
          options={signatureOptions}
          value={signature.value}
          onValueChange={signature.onValueChange}
        />
      )}
    </div>
  );
}
