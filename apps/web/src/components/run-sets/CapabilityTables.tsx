import type { components } from "@coverage/api-types";
import { DataTable, dataTableColumnHelper } from "../ui/DataTable";

type Support = components["schemas"]["Support"];

/** Names of the protections in coverage_core.capability.Protection. */
const PROTECTION_LABELS: Readonly<Record<string, string>> = {
  "primary_hash.sha256": "Primary metadata hash, SHA-256",
  "primary_hash.sha512": "Primary metadata hash, SHA-512",
  "secondary_hash.sha256": "Secondary metadata digest, SHA-256",
  "secondary_hash.sha512": "Secondary metadata digest, SHA-512",
  "signature.cms": "Signature, detached CMS",
  "signature.raw": "Signature, raw",
  stream_hash: "Evidence stream hash",
};

export const SUPPORT_LABELS: Readonly<Record<Support, string>> = {
  supported: "Supported",
  not_supported: "Not supported",
  unknown: "Unknown",
};

export function protectionLabel(key: string): string {
  return PROTECTION_LABELS[key] ?? key;
}

/** The parts of a verifier or capability table this component shows. */
export interface CapabilityTableEntry {
  key: string;
  displayName: string;
  version: string;
  mode: "automated" | "manual";
  confirmed: boolean;
  source: string;
  protections: Readonly<Record<string, Support>>;
}

interface ProtectionRow {
  protection: string;
  support: Support;
}

const column = dataTableColumnHelper<ProtectionRow>();
const protectionColumns = column.columns([
  column.accessor((row) => protectionLabel(row.protection), {
    id: "protection",
    header: "Protection",
  }),
  column.accessor((row) => SUPPORT_LABELS[row.support], { id: "support", header: "Support" }),
]);

/**
 * The declared capability table of each verifier version: which protection it
 * implements. "Not supported" results come from these tables, never from
 * reading a verifier's output.
 */
export function CapabilityTables({ entries }: { entries: readonly CapabilityTableEntry[] }) {
  return (
    <div className="flex flex-col gap-lg">
      {entries.map((entry) => (
        <div key={`${entry.key}@${entry.version}`} className="flex min-w-0 flex-col gap-xs">
          <p className="type-label-md text-primary">
            {entry.displayName} {entry.version}
          </p>
          <p className="type-body-sm text-secondary">
            {entry.mode === "manual" ? "Manual" : "Automated"} ·{" "}
            {entry.confirmed
              ? "Confirmed by direct test"
              : "Unconfirmed: not yet settled by a direct test"}{" "}
            · Source: {entry.source}
          </p>
          <DataTable
            caption={`Capability table of ${entry.displayName} ${entry.version}`}
            captionHidden
            columns={protectionColumns}
            data={Object.entries(entry.protections).map(([protection, support]) => ({
              protection,
              support,
            }))}
            getRowId={(row) => row.protection}
          />
        </div>
      ))}
    </div>
  );
}
