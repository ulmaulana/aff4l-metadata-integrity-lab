import { Link, useParams } from "react-router";
import { ApiError } from "../api/client";
import { useDownloadContainer, useInspection } from "../api/containers";
import { SignedOutState } from "../components/account/SignedOutState";
import { CheckList } from "../components/containers/CheckList";
import { ORIGIN_LABELS } from "../components/containers/labels";
import { MemberTable } from "../components/containers/MemberTable";
import { TurtleSources } from "../components/containers/TurtleSources";
import { EvidenceNotice, Page, PageSection } from "../components/page/Page";
import { Button } from "../components/ui/Button";
import { DigestGrid } from "../components/ui/DigestGrid";
import { EmptyState, ErrorState, LoadingState } from "../components/ui/states";
import { formatBytes } from "../lib/format";
import { formatTimestamp } from "../lib/time";

/** A container id from the URL, or null when it is not a positive integer. */
export function parseContainerId(raw: string | undefined): number | null {
  if (raw === undefined || !/^[1-9]\d{0,15}$/.test(raw)) return null;
  const value = Number(raw);
  return Number.isSafeInteger(value) ? value : null;
}

function ContainersLink() {
  return (
    <Button asChild variant="secondary">
      <Link to="/containers">Open containers</Link>
    </Button>
  );
}

/** Inspector of one container (PRD F3, F4). The real-evidence notice is always shown. */
export function ContainerInspectorPage() {
  const containerId = parseContainerId(useParams().id);
  const inspection = useInspection(containerId);
  const download = useDownloadContainer();

  if (containerId === null) {
    return (
      <Page eyebrow="Container" title="Container inspector">
        <EvidenceNotice />
        <EmptyState
          title="No container at this address."
          description="Container addresses end in a number, for example /containers/12."
          action={<ContainersLink />}
        />
      </Page>
    );
  }

  if (inspection.isPending) {
    return (
      <Page eyebrow="Container" title="Container inspector">
        <EvidenceNotice />
        <LoadingState label="Loading the container" />
      </Page>
    );
  }

  if (inspection.isError) {
    const status = inspection.error instanceof ApiError ? inspection.error.status : null;
    return (
      <Page eyebrow="Container" title="Container inspector">
        <EvidenceNotice />
        {status === 404 ? (
          <EmptyState
            title="No container with this id."
            description="It may have been deleted, or it belongs to another account."
            action={<ContainersLink />}
          />
        ) : status === 401 ? (
          <SignedOutState
            title="Sign in to inspect containers."
            description="The inspector shows one container's members, recorded and recomputed digests, signature and metadata; containers are private to the account that added them."
            work="Once signed in as its owner, you read every check here and download the container."
            next={`/containers/${String(containerId)}`}
          />
        ) : (
          <ErrorState
            step="Loading the container"
            detail={inspection.error.message}
            retryLabel="Load container"
            onRetry={() => {
              void inspection.refetch();
            }}
          />
        )}
      </Page>
    );
  }

  const { container, verification, sources } = inspection.data;
  const { members, digest } = inspection.data.inspection;

  return (
    <Page
      eyebrow={`${ORIGIN_LABELS[container.origin]} container`}
      title={container.display_name}
      description={`${formatBytes(container.size)} · added ${formatTimestamp(container.created_at)}${
        container.expires_at === null
          ? ""
          : ` · deleted after ${formatTimestamp(container.expires_at)}`
      }`}
      actions={
        <Button
          variant="primary"
          disabled={download.isPending}
          onClick={() => {
            download.mutate(container.id);
          }}
        >
          Download container
        </Button>
      }
    >
      <EvidenceNotice />
      {download.isError ? (
        <ErrorState
          step="Preparing the download"
          detail={download.error.message}
          retryLabel="Re-run download"
          onRetry={() => {
            download.mutate(container.id);
          }}
        />
      ) : null}
      <PageSection title="Container digest">
        <DigestGrid digest={digest} algorithm="sha256" label="Container digest" />
      </PageSection>
      <PageSection title="Checks">
        <CheckList verification={verification} />
      </PageSection>
      <PageSection title="Members">
        <MemberTable members={members} />
      </PageSection>
      <PageSection title="Turtle source">
        <TurtleSources sources={sources} />
      </PageSection>
    </Page>
  );
}
