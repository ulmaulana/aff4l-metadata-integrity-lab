import { useState } from "react";
import { Link } from "react-router";
import { ApiError } from "../../api/client";
import { useContainers } from "../../api/containers";
import type { ContainerOrigin, ContainerOut } from "../../api/types";
import { formatBytes, formatDigest } from "../../lib/format";
import { HASH_ALGORITHM_LABELS } from "../../lib/hash";
import { formatTimestamp } from "../../lib/time";
import { SignedOutState } from "../account/SignedOutState";
import { Button } from "../ui/Button";
import { DataTable, dataTableColumnHelper } from "../ui/DataTable";
import { SegmentedControl } from "../ui/SegmentedControl";
import { EmptyState, ErrorState, LoadingState } from "../ui/states";
import { ORIGIN_LABELS } from "./labels";

const PAGE_SIZE = 25;

/** What a visitor reads on the containers page, and what a session that expired meanwhile shows. */
export const CONTAINERS_VISITOR = {
  title: "Sign in to see your containers.",
  description:
    "This page holds the containers every mutation starts from: reference containers built from sample files and containers you upload.",
  work: "Once signed in, you build or upload a container here, then inspect its members, digests and signature.",
  next: "/containers",
} as const;

type OriginFilter = "all" | ContainerOrigin;

const originOptions = [
  { value: "all", label: "All" },
  { value: "built", label: ORIGIN_LABELS.built },
  { value: "uploaded", label: ORIGIN_LABELS.uploaded },
  { value: "mutated", label: ORIGIN_LABELS.mutated },
] as const satisfies readonly { value: OriginFilter; label: string }[];

const column = dataTableColumnHelper<ContainerOut>();
const columns = column.columns([
  column.accessor("display_name", {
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
  column.accessor("origin", { header: "Origin", cell: (info) => ORIGIN_LABELS[info.getValue()] }),
  column.accessor("size", {
    header: "Size",
    cell: (info) => formatBytes(info.getValue()),
    meta: { align: "end" },
  }),
  column.accessor("digest", {
    header: "SHA-256",
    // The full digest is in the row details; the first four groups identify it here.
    cell: (info) => `${formatDigest(info.getValue().slice(0, 16))} …`,
    meta: { mono: true },
  }),
  column.accessor("created_at", {
    header: "Added",
    cell: (info) => formatTimestamp(info.getValue()),
    meta: { mono: true },
  }),
  column.accessor("expires_at", {
    header: "Deleted after",
    cell: (info) => {
      const expires = info.getValue();
      return expires === null ? "Kept" : formatTimestamp(expires);
    },
    meta: { mono: true },
  }),
]);

function ContainerDetails({ container }: { container: ContainerOut }) {
  const summary = container.build_summary;
  return (
    <dl className="grid gap-x-lg gap-y-xs sm:grid-cols-[max-content_1fr]">
      <dt className="type-label-sm text-secondary">Container digest (SHA-256)</dt>
      <dd className="type-code-sm break-words text-primary">{formatDigest(container.digest)}</dd>
      {summary === null ? null : (
        <>
          <dt className="type-label-sm text-secondary">Hash file digests</dt>
          <dd className="type-body-sm text-primary">
            {summary.hash_algorithms
              .map((algorithm) => HASH_ALGORITHM_LABELS[algorithm])
              .join(", ")}
          </dd>
          <dt className="type-label-sm text-secondary">Secondary metadata</dt>
          <dd className="type-body-sm text-primary">{summary.secondary ? "Yes" : "No"}</dd>
          <dt className="type-label-sm text-secondary">Signature</dt>
          <dd className="type-body-sm text-primary">
            {summary.signature_form === null
              ? "None"
              : `${summary.signature_form === "cms" ? "Detached CMS" : "Raw signature"}, ${
                  summary.signer_generated ? "generated test chain" : "uploaded chain"
                }`}
          </dd>
        </>
      )}
    </dl>
  );
}

/** The signed-in user's containers (PRD F3): digest, origin, size and expiry. */
export function ContainerList() {
  const [origin, setOrigin] = useState<OriginFilter>("all");
  const [offset, setOffset] = useState(0);
  const query = useContainers({
    origin: origin === "all" ? null : origin,
    limit: PAGE_SIZE,
    offset,
  });

  const filter = (
    <SegmentedControl
      label="Origin"
      options={originOptions}
      value={origin}
      onValueChange={(value) => {
        setOrigin(value);
        setOffset(0);
      }}
    />
  );

  if (query.isPending) {
    return (
      <div className="flex flex-col gap-md">
        {filter}
        <LoadingState label="Loading containers" />
      </div>
    );
  }
  if (query.isError) {
    if (query.error instanceof ApiError && query.error.status === 401) {
      return <SignedOutState {...CONTAINERS_VISITOR} />;
    }
    return (
      <ErrorState
        step="Loading containers"
        detail={query.error.message}
        retryLabel="Load containers"
        onRetry={() => {
          void query.refetch();
        }}
      />
    );
  }

  const page = query.data;
  const first = page.total === 0 ? 0 : page.offset + 1;
  const last = page.offset + page.items.length;

  return (
    <div className="flex flex-col gap-md">
      {filter}
      {page.items.length === 0 ? (
        <EmptyState
          title="No containers yet."
          description="Upload a container or build a reference container to see it here."
        />
      ) : (
        <>
          <DataTable
            caption="Your containers"
            captionHidden
            columns={columns}
            data={page.items}
            getRowId={(container) => String(container.id)}
            getRowLabel={(container) => container.display_name}
            renderExpandedRow={(container) => <ContainerDetails container={container} />}
          />
          <div className="flex flex-wrap items-center gap-md">
            <p className="type-label-md text-secondary tabular-nums">
              {first}–{last} of {page.total}
            </p>
            <Button
              disabled={page.offset === 0}
              onClick={() => {
                setOffset(Math.max(0, page.offset - PAGE_SIZE));
              }}
            >
              Show previous
            </Button>
            <Button
              disabled={last >= page.total}
              onClick={() => {
                setOffset(page.offset + PAGE_SIZE);
              }}
            >
              Show next
            </Button>
          </div>
        </>
      )}
    </div>
  );
}
