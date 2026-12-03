import { Link, useLocation } from "react-router";
import { ApiError } from "../../api/client";
import { Button } from "../ui/Button";
import { EmptyState, ErrorState } from "../ui/states";

/** True when an API error means the visitor is not signed in. */
export function isUnauthorized(error: unknown): boolean {
  return error instanceof ApiError && error.status === 401;
}

/** True when an API error means the signed-in account lacks admin access or is suspended. */
export function isForbidden(error: unknown): boolean {
  return error instanceof ApiError && error.status === 403;
}

/** True when an API error is HTTP 404. */
export function isNotFound(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404;
}

/** Plain message for an unknown error without exposing internal stacks. */
export function errorDetail(error: unknown): string {
  if (error instanceof Error) return error.message;
  return "The request did not finish.";
}

/** Prompt shown on researcher pages when the visitor is signed out. */
export function SignInRequired({ description }: { description: string }) {
  const { pathname, search } = useLocation();
  const next = encodeURIComponent(`${pathname}${search}`);
  return (
    <EmptyState
      title="Sign in required."
      description={description}
      action={
        <Button asChild variant="primary">
          <Link to={`/sign-in?next=${next}`}>Sign in</Link>
        </Button>
      }
    />
  );
}

/** Standard query error presentation: sign-in prompt for 401, else ErrorState. */
export function QueryError({
  step,
  error,
  onRetry,
  signInDescription = "Sign in with GitHub or Google to open your own workspace.",
}: {
  step: string;
  error: unknown;
  onRetry: () => void;
  signInDescription?: string;
}) {
  if (isUnauthorized(error)) {
    return <SignInRequired description={signInDescription} />;
  }
  return <ErrorState step={step} detail={errorDetail(error)} onRetry={onRetry} />;
}
