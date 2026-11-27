import { ContainerUploadForm } from "../components/containers/ContainerUploadForm";
import { EvidenceNotice, Page, PageSection } from "../components/page/Page";
import { EngravedDivider } from "../components/ui/EngravedDivider";
import { EmptyState } from "../components/ui/states";

export function ContainersPage() {
  return (
    <Page
      title="Containers"
      description="Reference containers you build and containers you upload (.aff4, .aff4l or .zip, at most 25.0 MB)."
    >
      <EvidenceNotice />
      <ContainerUploadForm />
      <EngravedDivider />
      <PageSection title="Your containers">
        <EmptyState
          title="No containers yet."
          description="Containers you build or upload appear here with their members, checks and digest."
        />
      </PageSection>
    </Page>
  );
}
