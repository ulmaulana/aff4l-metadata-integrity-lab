import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams } from "react-router";
import * as api from "../api/endpoints";
import { queryKeys } from "../api/queries";
import type { CheckOut, MemberOut } from "../api/types";
import { EvidenceNotice, Page, PageSection } from "../components/page/Page";
import { QueryError } from "../components/page/SignInPrompt";
import { Button } from "../components/ui/Button";
import { CodeViewer } from "../components/ui/CodeViewer";
import { DataTable, dataTableColumnHelper } from "../components/ui/DataTable";
import { DigestGrid } from "../components/ui/DigestGrid";
import { DisplayNumeral, DisplayRow } from "../components/ui/DisplayRow";
import { StatusMark } from "../components/ui/StatusMark";
import { EmptyState, LoadingState } from "../components/ui/states";
import { formatDigest, formatSize } from "../lib/format";
import { formatTimestamp } from "../lib/time";

const memberColumns = (() => {
  const helper = dataTableColumnHelper<MemberOut>();
  return helper.columns([
    helper.accessor("name", { header: "Member", meta: { mono: true } }),
    helper.accessor("role", { header: "Role" }),
    helper.accessor("size", {
      header: "Size",
      meta: { align: "end" },
      cell: (info) => formatSize(info.getValue()),
    }),
    helper.accessor("compressed", {
      header: "Storage",
      cell: (info) => (info.getValue() ? "Deflate" : "Stored"),
    }),
    helper.accessor("sha256", {
      header: "SHA-256",
      meta: { mono: true },
      cell: (info) => formatDigest(info.getValue().slice(0, 16)),
    }),
  ]);
})();

const checkColumns = (() => {
  const helper = dataTableColumnHelper<CheckOut>();
  return helper.columns([
    helper.accessor("kind", { header: "Check" }),
    helper.accessor("member", { header: "Member", meta: { mono: true } }),
    helper.accessor("algorithm", {
      header: "Algorithm / form",
      cell: (info) => info.getValue() ?? info.row.original.signature_form ?? "—",
    }),
    helper.accessor("label", {
      header: "Result",
      cell: (info) => {
        const outcome = info.row.original.outcome;
        const ok = outcome === "match" || outcome === "valid";
        return (
          <span className="inline-flex items-center gap-sm">
            <StatusMark baseline={ok ? "valid" : "invalid"} size="sm" labelMode="none" />
            <span className="type-label-md text-primary">{info.getValue()}</span>
          </span>
        );
      },
    }),
    helper.accessor("detail", { header: "Detail" }),
  ]);
})();

/** Inspector of one container (PRD F3). */
export function ContainerInspectorPage() {
  const { id = "" } = useParams();
  const numericId = /^\d+$/.test(id) ? Number(id) : null;
  const [downloadError, setDownloadError] = useState<string | null>(null);

  const inspection = useQuery({
    queryKey: queryKeys.containerInspection(numericId ?? 0),
    queryFn: ({ signal }) => api.inspectContainer(numericId ?? 0, signal),
    enabled: numericId !== null,
    retry: false,
  });

  const data = inspection.data;

  const onDownload = async () => {
    if (numericId === null) return;
    try {
      setDownloadError(null);
      const ticket = await api.getContainerDownloadUrl(numericId);
      api.openSignedDownload(ticket);
    } catch (error) {
      setDownloadError(error instanceof Error ? error.message : "Downloading failed.");
    }
  };

  return (
    <Page
      eyebrow="Container"
      title="Container inspector"
      description={
        <>
          Container id <code className="type-code-sm text-primary">{id}</code>
          {data === undefined ? null : (
            <>
              {" "}
              · {data.container.display_name} · {formatSize(data.container.size)} ·{" "}
              {formatTimestamp(data.container.created_at)}
            </>
          )}
        </>
      }
      actions={
        data === undefined ? undefined : (
          <div className="flex flex-wrap gap-sm">
            <Button
              variant="secondary"
              onClick={() => {
                void onDownload();
              }}
            >
              Download container
            </Button>
            <Button asChild variant="primary">
              <Link to={`/mutations?source=${String(data.container.id)}`}>Run mutation</Link>
            </Button>
          </div>
        )
      }
    >
      <EvidenceNotice />
      {downloadError === null ? null : (
        <p role="alert" className="type-body-sm text-primary">
          {downloadError}
        </p>
      )}

      {numericId !== null && inspection.isPending ? (
        <LoadingState label="Inspecting container." />
      ) : null}

      {numericId !== null && inspection.isError ? (
        <QueryError
          step="Inspecting container"
          error={inspection.error}
          onRetry={() => {
            void inspection.refetch();
          }}
        />
      ) : null}

      {data === undefined ? null : (
        <DisplayRow
          label="Reference verifier"
          name={<StatusMark baseline={data.verification.valid ? "valid" : "invalid"} />}
          value={<DisplayNumeral>{data.inspection.members.length}</DisplayNumeral>}
          unit="members"
        />
      )}

      <PageSection title="Members">
        {data === undefined ? (
          <EmptyState
            title="No members to show."
            description="Each member of the container appears here with its role and size."
          />
        ) : (
          <DataTable
            caption={`Members of ${data.container.display_name}`}
            columns={memberColumns}
            data={data.inspection.members}
            getRowId={(row) => row.name}
          />
        )}
      </PageSection>

      <PageSection title="Checks">
        {data === undefined ? (
          <EmptyState
            title="No checks to show."
            description="Each verification check appears here with its digest and its result: Match or Mismatch, Valid or Invalid."
          />
        ) : (
          <div className="flex flex-col gap-md">
            <DataTable
              caption={`Reference verifier checks (${data.verification.verifier_version})`}
              columns={checkColumns}
              data={data.verification.checks}
              getRowId={(row) =>
                `${row.kind}-${row.member}-${row.algorithm ?? row.signature_form ?? "none"}`
              }
            />
            {data.verification.notes.length === 0 ? null : (
              <ul className="flex flex-col gap-xs type-body-sm text-secondary">
                {data.verification.notes.map((note, index) => (
                  <li key={index}>{note}</li>
                ))}
              </ul>
            )}
          </div>
        )}
      </PageSection>

      <PageSection title="Container digest">
        {/* The container digest is always SHA-256 of the container bytes (coverage_core.digests). */}
        {data === undefined ? (
          <EmptyState
            title="No digest to show."
            description="The SHA-256 digest of the container appears here as a 16 by 16 dot grid, one dot per bit."
          />
        ) : (
          <div className="flex flex-col gap-sm">
            <p className="type-body-sm text-secondary">
              The SHA-256 digest of the container drawn as a 16 by 16 dot grid, one dot per bit.
            </p>
            <DigestGrid
              digest={data.inspection.digest}
              algorithm="sha256"
              label="Container digest"
            />
          </div>
        )}
      </PageSection>

      <PageSection title="Turtle source">
        {data === undefined || data.sources.length === 0 ? (
          <EmptyState
            title="No Turtle source to show."
            description="The information.turtle source appears here with line numbers."
          />
        ) : (
          <div className="flex flex-col gap-lg">
            {data.sources.map((source) => (
              <CodeViewer
                key={source.member}
                title={`${source.member} (${String(source.line_count)} lines)`}
                code={source.text}
              />
            ))}
          </div>
        )}
      </PageSection>
    </Page>
  );
}
