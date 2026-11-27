import { Page, PageSection } from "../components/page/Page";
import { EmptyState } from "../components/ui/states";

/** Account of the signed-in user (PRD F1). */
export function AccountPage() {
  return (
    <Page title="Account" description="Usage against your quota, your data and your sessions.">
      <PageSection title="Usage">
        <EmptyState
          title="No usage to show."
          description="Storage, runs per day and queued jobs appear here against your quota: 200 MB of storage, 200 runs per day and 20 queued jobs at once."
        />
      </PageSection>
      <PageSection title="Export my data">
        <EmptyState
          title="No export yet."
          description="An export of your containers, mutations and runs appears here when you request one."
        />
      </PageSection>
      <PageSection title="Delete account">
        <p className="type-body-md text-secondary">
          Deleting your account removes your rows and files within 24 hours.
        </p>
      </PageSection>
    </Page>
  );
}

/** Sign in with GitHub or Google (PRD F1). */
export function SignInPage() {
  return (
    <Page
      title="Sign in"
      description="Sign in with GitHub or Google to build, mutate and run your own containers. No passwords are stored."
    >
      <EmptyState
        title="No sign-in providers to show."
        description="GitHub and Google appear here as sign-in options. The demonstration run set and the method stay readable without an account."
      />
    </Page>
  );
}

/** Project owner view (PRD F12). */
export function AdminPage() {
  return (
    <Page
      title="Admin"
      description="Queue health, verifier adapter health, users, quotas and the audit log."
    >
      <PageSection title="Queue">
        <EmptyState
          title="No queue data to show."
          description="Queue depth and failed jobs appear here."
        />
      </PageSection>
      <PageSection title="Verifier adapters">
        <EmptyState
          title="No adapter status to show."
          description="The health of each verifier adapter appears here."
        />
      </PageSection>
      <PageSection title="Users">
        <EmptyState
          title="No users to show."
          description="Each account appears here with its quota use and the actions to suspend it or delete its data."
        />
      </PageSection>
      <PageSection title="Audit log">
        <EmptyState
          title="No audit events to show."
          description="Sign-in, upload, run, share, export and delete events appear here."
        />
      </PageSection>
    </Page>
  );
}
