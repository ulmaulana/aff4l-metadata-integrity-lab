import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import * as api from "../api/endpoints";
import { queryKeys } from "../api/queries";
import type { ContainerOrigin, ContainerOut } from "../api/types";
import { ContainerBuilderForm } from "../components/containers/ContainerBuilderForm";
import { ContainerUploadForm } from "../components/containers/ContainerUploadForm";
import { EvidenceNotice, Page, PageSection } from "../components/page/Page";
import { QueryError, isUnauthorized } from "../components/page/SignInPrompt";
import { Button } from "../components/ui/Button";
import { DataTable, dataTableColumnHelper } from "../components/ui/DataTable";
import { SegmentedControl } from "../components/ui/SegmentedControl";
import { EmptyState, LoadingState } from "../components/ui/states";
import { formatDigest, formatSize } from "../lib/format";
import { formatTimestamp } from "../lib/time";

type AddMode = "upload" | "build";

const addOptions = [
  { value: "upload", label: "Upload a container" },
  { value: "build", label: "Build a reference container" },
] as const satisfies readonly { value: AddMode; label: string }[];

type OriginFilter = "all" | ContainerOrigin;

const originOptions = [
  { value: "all", label: "All" },
  { value: "built", label: "Built" },
  { value: "uploaded", label: "Uploaded" },
  { value: "mutated", label: "Mutated" },
] as const satisfies readonly { value: OriginFilter; label: string }[];

const columnHelper = dataTableColumnHelper<ContainerOut>();

export function ContainersPage() {
  const queryClient = useQueryClient();
  const [addMode, setAddMode] = useState<AddMode>("upload");
  const [origin, setOrigin] = useState<OriginFilter>("all");
  const [actionError, setActionError] = useState<string | null>(null);

  const containers = useQuery({
    queryKey: queryKeys.containers(origin),
    queryFn: ({ signal }) =>
      api.listContainers(origin === "all" ? { limit: 100 } : { origin, limit: 100 }, signal),
    retry: false,
  });

  const remove = useMutation({
    mutationFn: api.deleteContainer,
    onSuccess: () => {
      setActionError(null);
      void queryClient.invalidateQueries({ queryKey: ["containers"] });
    },
    onError: (error) => {
      setActionError(error instanceof Error ? error.message : "Deleting the container failed.");
    },
  });

  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ["containers"] });
  };

  const downloadContainer = async (id: number) => {
    try {
      setActionError(null);
      const ticket = await api.getContainerDownloadUrl(id);
      api.openSignedDownload(ticket);
    } catch (error) {
      setActionError(error instanceof Error ? error.message : "Downloading the container failed.");
    }
  };

  const columns = columnHelper.columns([
    columnHelper.accessor("display_name", {
      header: "Container",
      cell: (info) => (
        <Link
          to={`/containers/${String(info.row.original.id)}`}
          className="underline underline-offset-2"
        >
          {info.getValue()}
        </Link>
      ),
    }),
    columnHelper.accessor("origin", { header: "Origin" }),
    columnHelper.accessor("signature_form", {
      header: "Signature",
      cell: (info) => info.getValue() ?? "Unsigned",
    }),
    columnHelper.accessor("size", {
      header: "Size",
      meta: { align: "end" },
      cell: (info) => formatSize(info.getValue()),
    }),
    columnHelper.accessor("digest", {
      header: "SHA-256",
      meta: { mono: true },
      cell: (info) => formatDigest(info.getValue().slice(0, 16)),
    }),
    columnHelper.accessor("created_at", {
      header: "Created",
      meta: { mono: true },
      cell: (info) => formatTimestamp(info.getValue()),
    }),
    columnHelper.display({
      id: "actions",
      header: "Actions",
      meta: { align: "end" },
      cell: (info) => (
        <div className="inline-flex flex-wrap justify-end gap-xs">
          <Button
            variant="secondary"
            onClick={() => {
              void downloadContainer(info.row.original.id);
            }}
          >
            Download
          </Button>
          <Button
            variant="secondary"
            disabled={remove.isPending}
            onClick={() => {
              remove.mutate(info.row.original.id);
            }}
          >
            Delete
          </Button>
        </div>
      ),
    }),
  ]);

  const signedOut = containers.isError && isUnauthorized(containers.error);

  return (
    <Page
      title="Containers"
      description="Reference containers you build and containers you upload (.aff4, .aff4l or .zip, at most 25.0 MB)."
    >
      <EvidenceNotice />
      <PageSection title="Add container">
        <SegmentedControl
          label="How to add a container"
          options={addOptions}
          value={addMode}
          onValueChange={setAddMode}
          className="flex-wrap"
        />
        {addMode === "upload" ? (
          <ContainerUploadForm onUploaded={refresh} />
        ) : (
          <ContainerBuilderForm onBuilt={refresh} />
        )}
      </PageSection>
      <PageSection
        title="Your containers"
        aside={containers.data === undefined ? undefined : `${String(containers.data.total)} total`}
      >
        <SegmentedControl
          label="Filter containers by origin"
          options={originOptions}
          value={origin}
          onValueChange={setOrigin}
        />
        {actionError === null ? null : (
          <p role="alert" className="type-body-sm text-primary">
            {actionError}
          </p>
        )}
        {containers.isPending ? (
          <LoadingState label="Loading your containers." />
        ) : signedOut ? (
          <EmptyState
            title="No containers yet."
            description="Containers you build or upload appear here with their members, checks and digest. Sign in to save containers."
            action={
              <Button asChild variant="secondary">
                <Link to="/sign-in?next=%2Fcontainers">Sign in</Link>
              </Button>
            }
          />
        ) : containers.isError ? (
          <QueryError
            step="Loading containers"
            error={containers.error}
            onRetry={() => {
              void containers.refetch();
            }}
          />
        ) : containers.data.items.length === 0 ? (
          <EmptyState
            title="No containers yet."
            description="Containers you build or upload appear here with their members, checks and digest."
          />
        ) : (
          <DataTable
            caption={`Your containers (${String(containers.data.total)})`}
            captionHidden
            columns={columns}
            data={containers.data.items}
            getRowId={(row) => String(row.id)}
          />
        )}
      </PageSection>
    </Page>
  );
}
