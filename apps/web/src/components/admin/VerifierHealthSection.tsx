import { useVerifierHealth, type AdapterHealthOut } from "../../api/admin";
import { CapabilityTables } from "../run-sets/CapabilityTables";
import { DataTable, dataTableColumnHelper } from "../ui/DataTable";
import { DisplayRow } from "../ui/DisplayRow";
import { EngravedDivider } from "../ui/EngravedDivider";
import { ErrorState, LoadingState } from "../ui/states";
import { describeApiError } from "../../api/client";

const column = dataTableColumnHelper<AdapterHealthOut>();
const adapterColumns = column.columns([
  column.accessor((adapter) => `${adapter.display_name} ${adapter.version}`, {
    id: "verifier",
    header: "Verifier",
  }),
  column.accessor((adapter) => (adapter.mode === "manual" ? "Manual" : "Automated"), {
    id: "mode",
    header: "Mode",
  }),
  column.accessor((adapter) => (adapter.runs_in_service ? "Yes" : "No"), {
    id: "service",
    header: "Runs in the service",
  }),
  column.accessor((adapter) => (adapter.healthy ? "Healthy" : "Not healthy"), {
    id: "health",
    header: "Health",
  }),
  column.accessor("detail", { header: "Detail", meta: { mono: true } }),
  column.accessor((adapter) => (adapter.capability_confirmed ? "Confirmed" : "Unconfirmed"), {
    id: "capability",
    header: "Capability table",
  }),
]);

/**
 * Verifier adapter health (PRD F12). The OpenSSL line answers PRD section 12:
 * whether the runtime the api runs in has the `openssl` command line.
 */
export function VerifierHealthSection() {
  const health = useVerifierHealth();
  if (health.isPending) return <LoadingState label="Loading the verifier adapter health." />;
  if (health.isError) {
    return (
      <ErrorState
        step="Loading the verifier adapter health"
        detail={describeApiError(health.error)}
        retryLabel="Reload adapter health"
        onRetry={() => {
          void health.refetch();
        }}
      />
    );
  }
  const { openssl, adapters, capability_tables: tables } = health.data;
  return (
    <div className="flex flex-col gap-md">
      <DisplayRow
        label="OpenSSL command line in the api's runtime"
        name={openssl.available ? "Available" : "Not available"}
        value={
          <code className="type-code-md break-words text-primary">
            {openssl.version ?? "No version"}
          </code>
        }
      />
      <p className="type-body-sm text-secondary">
        {openssl.available
          ? "openssl version ran here, so detached CMS signatures are verified in the service."
          : "openssl version did not run here. Detached CMS verification needs a bundled OpenSSL 3.0 binary (PRD section 12)."}{" "}
        <code className="type-code-sm break-words text-primary">{openssl.detail}</code>
      </p>
      <EngravedDivider />
      <DataTable
        caption="Verifier adapters"
        columns={adapterColumns}
        data={adapters}
        getRowId={(adapter) => `${adapter.key}@${adapter.version}`}
      />
      <p className="type-label-md text-primary">Capability tables bundled with the api</p>
      <CapabilityTables
        entries={tables.map((table) => ({
          key: table.verifier,
          displayName: table.has_adapter
            ? table.display_name
            : `${table.display_name} (no adapter)`,
          version: table.version,
          mode: table.mode,
          confirmed: table.confirmed,
          source: table.source,
          protections: table.protections,
        }))}
      />
    </div>
  );
}
