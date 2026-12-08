import type { ReactNode } from "react";
import { Link } from "react-router";
import { signedInUser, useMe, type UserOut } from "../../api/account";
import { Button } from "../ui/Button";
import { EmptyState, ErrorState, LoadingState } from "../ui/states";
import { describeApiError } from "../../api/client";
import { SignedOutState } from "./SignedOutState";

export interface SessionGateProps {
  /** Rendered for a signed-in account. */
  children: (user: UserOut) => ReactNode;
  /** What a visitor is asked to do, for example "Sign in to see your run sets." */
  signInTitle: string;
  /** One sentence on what the page is for. */
  signInDescription: string;
  /** One sentence on what a visitor will do here once signed in. */
  signInWork?: string;
  /** Where sign-in returns to. */
  next: string;
  /** Only the project owner may continue (PRD F12). */
  requireAdmin?: boolean;
  /** Suspended accounts may only read their account page and sign out. */
  allowSuspended?: boolean;
}

/** Checks the session first, so pages for signed-in users never ask the API as a visitor. */
export function SessionGate({
  children,
  signInTitle,
  signInDescription,
  signInWork,
  next,
  requireAdmin = false,
  allowSuspended = false,
}: SessionGateProps) {
  const me = useMe();
  if (me.isPending) return <LoadingState label="Checking your session." />;
  if (me.isError) {
    return (
      <ErrorState
        step="Checking your session"
        detail={describeApiError(me.error)}
        retryLabel="Check session again"
        onRetry={() => {
          void me.refetch();
        }}
      />
    );
  }
  const user = signedInUser(me.data);
  if (user === null) {
    return (
      <SignedOutState
        title={signInTitle}
        description={signInDescription}
        {...(signInWork === undefined ? {} : { work: signInWork })}
        next={next}
      />
    );
  }
  if (user.suspended && !allowSuspended) {
    return (
      <EmptyState
        title="This account is suspended."
        description="A suspended account can read its account page and sign out; everything else is blocked. Contact the project owner."
        action={
          <Button asChild variant="secondary">
            <Link to="/account">Open account</Link>
          </Button>
        }
      />
    );
  }
  if (requireAdmin && !user.is_admin) {
    return (
      <EmptyState
        title="This page is for the project admin only."
        description="Your account has no admin role. The project owner grants the admin role from the command line."
      />
    );
  }
  return children(user);
}
