import { useId, type ReactNode } from "react";
import { cn } from "../../lib/cn";
import { EngravedDivider } from "../ui/EngravedDivider";

const PRODUCT_NAME = "AFF4-L Coverage Lab";

export interface PageProps {
  /** The page heading, also used for the document title. */
  title: string;
  /** Small gray label above the heading. */
  eyebrow?: string;
  /** One sentence below the heading. */
  description?: ReactNode;
  /** Controls at the right of the heading, for example a segmented control. */
  actions?: ReactNode;
  children: ReactNode;
}

/** Page frame: document title, one h1, an engraved line, then full-width rows. */
export function Page({ title, eyebrow, description, actions, children }: PageProps) {
  return (
    <div className="flex flex-col gap-xl [&>section:last-child>[data-section-divider]]:hidden">
      <title>{`${title} · ${PRODUCT_NAME}`}</title>
      <div className="flex flex-wrap items-end justify-between gap-md">
        <div className="flex min-w-0 flex-col gap-xs">
          {eyebrow === undefined ? null : <p className="type-label-sm text-secondary">{eyebrow}</p>}
          <h1 className="type-headline-lg break-words text-primary">{title}</h1>
          {description === undefined ? null : (
            <p className="max-w-[72ch] type-body-md text-secondary">{description}</p>
          )}
        </div>
        {actions}
      </div>
      <EngravedDivider />
      {children}
    </div>
  );
}

/** A titled section of a page with an h2. */
export function PageSection({
  title,
  aside,
  children,
  className,
}: {
  title: string;
  aside?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  const headingId = useId();
  return (
    <section aria-labelledby={headingId} className={cn("flex flex-col gap-md", className)}>
      <div className="flex flex-wrap items-baseline justify-between gap-sm">
        <h2 id={headingId} className="type-headline-md text-primary">
          {title}
        </h2>
        {aside === undefined ? null : <span className="type-label-sm text-secondary">{aside}</span>}
      </div>
      {children}
      <div data-section-divider="" className="pt-sm">
        <EngravedDivider />
      </div>
    </section>
  );
}

/** Permanent notice on every page that accepts or shows uploaded containers (PRD F3). */
export function EvidenceNotice() {
  return (
    <p
      role="note"
      className="border-l-2 border-l-primary bg-on-primary px-md py-sm type-body-sm text-primary"
    >
      <strong className="type-label-md">Do not upload real case evidence.</strong> This lab is not a
      chain of custody system. Use reference containers or sample files only; uploaded containers
      are deleted after 14 days.
    </p>
  );
}

/** Label for the public demo run set (PRD F11). */
export function DemoNotice() {
  return (
    <p
      role="note"
      className="border-l-2 border-l-primary bg-on-primary px-md py-sm type-body-sm text-primary"
    >
      <strong className="type-label-md">Demonstration data.</strong> The matrix below is a read-only
      run set built from the bundled sample files, not research output from your own containers.
    </p>
  );
}
