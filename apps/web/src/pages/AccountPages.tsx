import { useState } from "react";
import { Link, useLocation, useNavigate } from "react-router";
import {
  AFTER_SIGN_IN_PATH,
  exportAccountData,
  safeNextPath,
  signedInUser,
  useAccount,
  useDeleteAccount,
  useMe,
  useSignOut,
  type SignOutScope,
  type UserOut,
} from "../api/account";
import { ConfirmAction } from "../components/account/ConfirmAction";
import {
  ChangePasswordForm,
  RegisterForm,
  SignInForm,
} from "../components/account/CredentialForms";
import { SessionGate } from "../components/account/SessionGate";
import { UsageRows } from "../components/account/UsageRows";
import { AuditLogSection } from "../components/admin/AuditLogSection";
import { DemoImportSection } from "../components/admin/DemoImportSection";
import { QueueSection } from "../components/admin/QueueSection";
import { UsersSection } from "../components/admin/UsersSection";
import { VerifierHealthSection } from "../components/admin/VerifierHealthSection";
import { Page, PageSection } from "../components/page/Page";
import { Button } from "../components/ui/Button";
import { DisplayRow } from "../components/ui/DisplayRow";
import { SegmentedControl } from "../components/ui/SegmentedControl";
import { EmptyState, ErrorState, LoadingState } from "../components/ui/states";
import { formatTimestamp } from "../lib/time";
import { describeApiError } from "../api/client";

function Profile({ user }: { user: UserOut }) {
  return (
    <DisplayRow
      label={`Display name${user.is_admin ? " · admin" : ""}`}
      name={user.display_name}
      value={
        <span className="flex flex-col items-end gap-xs">
          <span className="type-label-sm text-secondary">Username</span>
          <code className="type-code-sm break-words text-primary">{user.username}</code>
          <span className="type-code-sm text-secondary">
            Since {formatTimestamp(user.created_at)}
          </span>
        </span>
      }
    />
  );
}

function Usage() {
  const account = useAccount();
  if (account.isPending) return <LoadingState label="Loading your usage." />;
  if (account.isError) {
    return (
      <ErrorState
        step="Loading your usage"
        detail={describeApiError(account.error)}
        retryLabel="Reload usage"
        onRetry={() => {
          void account.refetch();
        }}
      />
    );
  }
  return <UsageRows usage={account.data.usage} />;
}

function ExportData() {
  const [state, setState] = useState<
    | { phase: "idle" }
    | { phase: "working" }
    | { phase: "done"; fileName: string }
    | { phase: "failed"; message: string }
  >({ phase: "idle" });
  return (
    <div className="flex flex-col items-start gap-sm">
      <p className="max-w-[72ch] type-body-md text-secondary">
        One JSON file with every row stored for your account. Container and evidence files are
        downloaded separately from their pages.
      </p>
      <Button
        disabled={state.phase === "working"}
        onClick={() => {
          setState({ phase: "working" });
          exportAccountData().then(
            (fileName) => {
              setState({ phase: "done", fileName });
            },
            (error: unknown) => {
              setState({ phase: "failed", message: describeApiError(error) });
            },
          );
        }}
      >
        Export my data
      </Button>
      <p role="status" className="type-body-sm text-secondary">
        {state.phase === "working" ? "Preparing the export." : null}
        {state.phase === "done" ? (
          <>
            Saved <code className="type-code-sm text-primary">{state.fileName}</code>.
          </>
        ) : null}
      </p>
      {state.phase === "failed" ? (
        <p role="alert" className="type-body-md text-primary">
          Exporting your data failed. {state.message}
        </p>
      ) : null}
    </div>
  );
}

function Sessions({ onSignedOut }: { onSignedOut: (message: string) => void }) {
  const signOut = useSignOut();
  const run = (scope: SignOutScope) => {
    signOut.mutate(scope, {
      onSuccess: (out) => {
        onSignedOut(
          scope === "everywhere"
            ? `Signed out everywhere: ${String(out.sessions_ended)} ${out.sessions_ended === 1 ? "session" : "sessions"} ended.`
            : "Signed out.",
        );
      },
    });
  };
  return (
    <div className="flex flex-col items-start gap-sm">
      <p className="max-w-[72ch] type-body-md text-secondary">
        Sessions are kept on the server and end after 14 days without use. Signing out everywhere
        ends every session of this account, on every device.
      </p>
      <div className="flex flex-wrap gap-sm">
        <Button
          disabled={signOut.isPending}
          onClick={() => {
            run("this-session");
          }}
        >
          Sign out
        </Button>
        <Button
          disabled={signOut.isPending}
          onClick={() => {
            run("everywhere");
          }}
        >
          Sign out everywhere
        </Button>
      </div>
      {signOut.isError ? (
        <p role="alert" className="type-body-md text-primary">
          Signing out failed. {describeApiError(signOut.error)}
        </p>
      ) : null}
    </div>
  );
}

function DeleteAccount({ onDeleted }: { onDeleted: (message: string) => void }) {
  const remove = useDeleteAccount();
  return (
    <div className="flex flex-col items-start gap-sm">
      <p className="max-w-[72ch] type-body-md text-secondary">
        Deleting your account removes your containers, mutations, runs, run sets and share links
        within 24 hours, and signs you out.
      </p>
      <ConfirmAction
        label="Delete my account"
        question="Delete your account and all its data?"
        description="Every row and file of this account is removed within 24 hours. Share links you created stop working. This cannot be undone."
        cancelLabel="Keep my account"
        confirmVariant="primary"
        pending={remove.isPending}
        pendingText="Scheduling the deletion."
        error={remove.isError ? describeApiError(remove.error) : null}
        onConfirm={() => {
          remove.mutate(undefined, {
            onSuccess: (out) => {
              onDeleted(out.message);
            },
          });
        }}
      />
    </div>
  );
}

/** Account of the signed-in user (PRD F1): usage against quota, export, sessions, deletion. */
export function AccountPage() {
  const [farewell, setFarewell] = useState<string | null>(null);
  return (
    <Page title="Account" description="Usage against your quota, your data and your sessions.">
      {/* The live region exists before it changes; out of flow, it adds no gap while empty. */}
      <p role="status" className="sr-only">
        {farewell}
      </p>
      {farewell === null ? null : (
        <p aria-hidden="true" className="type-body-md text-primary">
          {farewell}
        </p>
      )}
      <SessionGate
        signInTitle="Sign in to see your account."
        signInDescription="The account page shows your profile and your usage against each quota."
        signInWork="Once signed in, you change your password, export your data, sign out everywhere or delete your account here."
        next="/account"
        allowSuspended
      >
        {(user) => (
          <>
            <PageSection title="Profile">
              <Profile user={user} />
            </PageSection>
            {user.suspended ? (
              <p className="border-l-2 border-l-primary bg-on-primary px-md py-sm type-body-md text-primary">
                This account is suspended. You can read this page and sign out; everything else is
                blocked. Contact the project owner.
              </p>
            ) : (
              <>
                <PageSection title="Usage">
                  <Usage />
                </PageSection>
                <PageSection title="Export my data">
                  <ExportData />
                </PageSection>
              </>
            )}
            {user.suspended ? null : (
              <PageSection title="Change password">
                <ChangePasswordForm username={user.username} />
              </PageSection>
            )}
            <PageSection title="Sessions">
              <Sessions onSignedOut={setFarewell} />
            </PageSection>
            {user.suspended ? null : (
              <PageSection title="Delete my account">
                <DeleteAccount onDeleted={setFarewell} />
              </PageSection>
            )}
          </>
        )}
      </SessionGate>
    </Page>
  );
}

/** The `next` search parameter of the sign-in and registration pages, made safe. */
function useNextPath(): string {
  const location = useLocation();
  return safeNextPath(new URLSearchParams(location.search).get("next"), AFTER_SIGN_IN_PATH);
}

/** Shown instead of the forms when the session is already signed in. */
function AlreadySignedIn({ user, next }: { user: UserOut; next: string }) {
  return (
    <EmptyState
      title={`You are signed in as ${user.display_name}.`}
      description="Your containers, run sets and account are one click away."
      action={
        <div className="flex flex-wrap gap-sm">
          <Button asChild variant="secondary">
            <Link to={next}>Continue</Link>
          </Button>
          <Button asChild variant="secondary">
            <Link to="/account">Open account</Link>
          </Button>
        </div>
      }
    />
  );
}

type AuthMode = "sign-in" | "register";

const AUTH_PATHS: Readonly<Record<AuthMode, string>> = {
  "sign-in": "/sign-in",
  register: "/register",
};

const authOptions = [
  { value: "sign-in", label: "Sign in" },
  { value: "register", label: "Create account" },
] as const satisfies readonly { value: AuthMode; label: string }[];

/**
 * Whether the visitor was already signed in when the session first became
 * known on this page: null while it is unknown. Decided once, so a sign-in or
 * registration from this page keeps its form mounted until the form itself
 * has moved on to `next` (replacing the form the moment the session changes
 * would drop the form's own success handling). An old cached answer is not
 * enough: the decision waits for the session check made on arrival.
 */
function useArrivedSignedIn(): boolean | null {
  const me = useMe();
  const [arrived, setArrived] = useState<boolean | null>(null);
  const signedIn = signedInUser(me.data) !== null;
  // Adopted during render instead of in an effect; an unreadable session counts as a visitor.
  if (arrived === null && !me.isPending && !me.isFetching) setArrived(signedIn);
  // Signed out meanwhile (another tab): the forms come back.
  if (arrived === true && !me.isPending && !signedIn) setArrived(false);
  return arrived;
}

/**
 * One paper panel for both ways in (PRD F1, ADR 0007): a two-segment control
 * switches between the sign-in and the registration form in place. Each
 * segment has its own address (/sign-in, /register); switching changes the
 * address without a reload and keeps `next`.
 */
function AuthPage({ mode }: { mode: AuthMode }) {
  const navigate = useNavigate();
  const location = useLocation();
  const next = useNextPath();
  const me = useMe();
  const user = signedInUser(me.data);
  const arrivedSignedIn = useArrivedSignedIn();
  const signingIn = mode === "sign-in";

  return (
    <Page
      title={signingIn ? "Sign in" : "Create account"}
      description="An account holds your own containers, mutations and runs. The lab stores your username, your display name and a one-way hash of your password; no email address."
    >
      {arrivedSignedIn === null ? <LoadingState label="Checking your session." /> : null}
      {arrivedSignedIn === true && user !== null ? (
        <AlreadySignedIn user={user} next={next} />
      ) : null}
      {arrivedSignedIn !== false ? null : (
        <div className="flex flex-col items-start gap-md">
          <section
            aria-label="Sign in or create an account"
            className="flex w-full max-w-136 flex-col gap-lg rounded-none bg-on-primary p-lg"
          >
            <SegmentedControl
              label="Sign in or create an account"
              options={authOptions}
              value={mode}
              onValueChange={(value) => {
                void navigate({ pathname: AUTH_PATHS[value], search: location.search });
              }}
              className="self-start border border-graphite"
            />
            {signingIn ? <SignInForm next={next} /> : <RegisterForm next={next} />}
          </section>
          <p className="max-w-[72ch] type-body-sm text-secondary">
            There is no password reset by email: if you forget your password, the project owner
            resets it for you.
          </p>
        </div>
      )}
    </Page>
  );
}

/** /sign-in: the auth panel on its Sign in segment. */
export function SignInPage() {
  return <AuthPage mode="sign-in" />;
}

/** /register: the auth panel on its Create account segment. */
export function RegisterPage() {
  return <AuthPage mode="register" />;
}

/** Project owner view (PRD F12). */
export function AdminPage() {
  return (
    <Page
      title="Admin"
      description="Queue health, verifier adapter health, accounts with quota use, the audit log and manifest imports for the demonstration run set."
    >
      <SessionGate
        signInTitle="Sign in to open the admin page."
        signInDescription="The admin page shows the queue, verifier health, users and the audit log; it is for the project owner's account."
        signInWork="Once signed in as the project owner, you watch the queue, suspend accounts and import manifests for the demonstration run set here."
        next="/admin"
        requireAdmin
      >
        {() => (
          <>
            <PageSection title="Queue">
              <QueueSection />
            </PageSection>
            <PageSection title="Verifier adapters">
              <VerifierHealthSection />
            </PageSection>
            <PageSection title="Accounts">
              <UsersSection />
            </PageSection>
            <PageSection title="Audit log">
              <AuditLogSection />
            </PageSection>
            <PageSection title="Demonstration run set imports">
              <DemoImportSection />
            </PageSection>
          </>
        )}
      </SessionGate>
    </Page>
  );
}
