import { useId } from "react";
import { Link } from "react-router";
import { signInPagePath } from "../../api/account";
import { Button } from "../ui/Button";

export interface SignedOutStateProps {
  /** What a visitor is asked to do, for example "Sign in to see your runs." */
  title: string;
  /** One sentence on what the page is for. */
  description: string;
  /** One sentence on what the visitor will do here once signed in. */
  work?: string;
  /** Where sign-in returns to. */
  next: string;
}

/**
 * What a visitor sees on a page that needs an account: what the page is for,
 * what they will do there once signed in, and two ways on: Sign in, or the
 * demonstration run set on the home page, which needs no account (PRD F11).
 */
export function SignedOutState({ title, description, work, next }: SignedOutStateProps) {
  const headingId = useId();
  return (
    <section aria-labelledby={headingId} className="flex flex-col items-start gap-md py-xl">
      <div className="flex max-w-[72ch] flex-col gap-xs">
        <h2 id={headingId} className="type-headline-md text-primary">
          {title}
        </h2>
        <p className="type-body-md text-secondary">{description}</p>
        {work === undefined ? null : <p className="type-body-md text-secondary">{work}</p>}
      </div>
      <div className="flex flex-wrap gap-sm">
        <Button asChild variant="primary">
          <Link to={signInPagePath(next)}>Sign in</Link>
        </Button>
        <Button asChild variant="secondary">
          <Link to="/">Open the demonstration</Link>
        </Button>
      </div>
    </section>
  );
}
