import { useState } from "react";
import { SessionGate } from "../components/account/SessionGate";
import { ContainerBuilderForm } from "../components/containers/ContainerBuilderForm";
import { CONTAINERS_VISITOR, ContainerList } from "../components/containers/ContainerList";
import { ContainerUploadForm } from "../components/containers/ContainerUploadForm";
import { EvidenceNotice, Page, PageSection } from "../components/page/Page";
import { SegmentedControl } from "../components/ui/SegmentedControl";

type AddMode = "upload" | "build";

const addOptions = [
  { value: "upload", label: "Upload a container" },
  { value: "build", label: "Build a reference container" },
] as const satisfies readonly { value: AddMode; label: string }[];

function ContainersBody() {
  const [mode, setMode] = useState<AddMode>("upload");
  return (
    <>
      <PageSection title="Add container">
        <SegmentedControl
          label="How to add a container"
          options={addOptions}
          value={mode}
          onValueChange={setMode}
          className="flex-wrap"
        />
        {mode === "upload" ? <ContainerUploadForm /> : <ContainerBuilderForm />}
      </PageSection>
      <PageSection title="Your containers">
        <ContainerList />
      </PageSection>
    </>
  );
}

/**
 * Containers (PRD F2, F3): add one by upload or by the builder, and list them.
 * Visitors get neither form: both need an account.
 */
export function ContainersPage() {
  return (
    <Page
      title="Containers"
      description="Reference containers you build and containers you upload (.aff4, .aff4l or .zip, at most 25.0 MB)."
    >
      <EvidenceNotice />
      <SessionGate
        signInTitle={CONTAINERS_VISITOR.title}
        signInDescription={CONTAINERS_VISITOR.description}
        signInWork={CONTAINERS_VISITOR.work}
        next={CONTAINERS_VISITOR.next}
      >
        {() => <ContainersBody />}
      </SessionGate>
    </Page>
  );
}
