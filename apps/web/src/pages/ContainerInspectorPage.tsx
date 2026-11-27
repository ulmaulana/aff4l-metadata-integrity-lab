import { useParams } from "react-router";
import { EvidenceNotice, Page, PageSection } from "../components/page/Page";
import { EmptyState } from "../components/ui/states";

/** Inspector of one container (PRD F3). */
export function ContainerInspectorPage() {
  const { id = "" } = useParams();
  return (
    <Page
      eyebrow="Container"
      title="Container inspector"
      description={
        <>
          Container id <code className="type-code-sm text-primary">{id}</code>
        </>
      }
    >
      <EvidenceNotice />
      <PageSection title="Members">
        <EmptyState
          title="No members to show."
          description="Each member of the container appears here with its role and size."
        />
      </PageSection>
      <PageSection title="Checks">
        <EmptyState
          title="No checks to show."
          description="Each verification check appears here with its digest and its result: Match or Mismatch, Valid or Invalid."
        />
      </PageSection>
      <PageSection title="Container digest">
        {/* The container digest is always SHA-256 of the container bytes (coverage_core.digests). */}
        <EmptyState
          title="No digest to show."
          description="The SHA-256 digest of the container appears here as a 16 by 16 dot grid, one dot per bit."
        />
      </PageSection>
      <PageSection title="Turtle source">
        <EmptyState
          title="No Turtle source to show."
          description="The information.turtle source appears here with line numbers."
        />
      </PageSection>
    </Page>
  );
}
