import { useEffect, useRef, type ReactNode } from "react";
import { Link, NavLink, useLocation } from "react-router";
import { HASH_PARAM } from "../../app/hash-algorithm";
import { cn } from "../../lib/cn";
import { HASH_ALGORITHMS, HASH_ALGORITHM_LABELS, type HashAlgorithm } from "../../lib/hash";
import { EngravedDivider } from "../ui/EngravedDivider";
import { SegmentedControl } from "../ui/SegmentedControl";

/** Who is looking at the app. Decides the account links in the bar. */
export type Viewer = { status: "signed-out" } | { status: "signed-in"; isAdmin: boolean };

export const PRIMARY_NAV = [
  { to: "/containers", label: "Containers" },
  { to: "/mutations", label: "Mutations" },
  { to: "/runs", label: "Runs" },
  { to: "/coverage", label: "Coverage" },
  { to: "/diff", label: "Diff" },
] as const;

const hashOptions = HASH_ALGORITHMS.map((value) => ({
  value,
  label: HASH_ALGORITHM_LABELS[value],
}));

export const SPECIFICATION_REVISION = "AFF4-L Standard v1.0-ALPHA, Revision 1, September 2026";

interface NavItemProps {
  to: string;
  search: string;
  label: string;
  size: "md" | "sm";
}

/** Active is ink with a 6px ink dot after the label; the others are label gray. */
function NavItem({ to, search, label, size }: NavItemProps) {
  return (
    <NavLink
      to={{ pathname: to, search }}
      className={({ isActive }) =>
        cn(
          "inline-flex items-center gap-xs transition-colors",
          size === "md" ? "min-h-11 type-label-md" : "min-h-6 type-label-sm",
          isActive ? "text-primary" : "text-secondary hover:text-primary",
        )
      }
    >
      {({ isActive }) => (
        <>
          {label}
          {isActive ? (
            <span
              aria-hidden="true"
              data-testid="active-dot"
              className="size-1.5 rounded-full bg-primary"
            />
          ) : null}
        </>
      )}
    </NavLink>
  );
}

export interface AppShellProps {
  viewer: Viewer;
  hashAlgorithm: HashAlgorithm;
  onHashAlgorithmChange: (algorithm: HashAlgorithm) => void;
  children: ReactNode;
}

/**
 * The application bar (88px from the xl breakpoint, wrapping into rows below
 * it, in the same order) above the page content. No sidebar.
 */
export function AppShell({
  viewer,
  hashAlgorithm,
  onHashAlgorithmChange,
  children,
}: AppShellProps) {
  const search = `?${HASH_PARAM}=${hashAlgorithm}`;
  const { pathname } = useLocation();
  const mainRef = useRef<HTMLElement>(null);
  const previousPath = useRef(pathname);

  // Move focus to the page content after a client-side navigation.
  useEffect(() => {
    if (previousPath.current === pathname) return;
    previousPath.current = pathname;
    mainRef.current?.focus();
  }, [pathname]);

  const secondaryNav: { to: string; label: string }[] = [{ to: "/method", label: "Method" }];
  if (viewer.status === "signed-in") {
    secondaryNav.push({ to: "/account", label: "Account" });
    if (viewer.isAdmin) secondaryNav.push({ to: "/admin", label: "Admin" });
  } else {
    secondaryNav.push({ to: "/sign-in", label: "Sign in" });
  }

  return (
    <div className="flex min-h-dvh flex-col bg-neutral">
      <a
        href="#main"
        className={cn(
          "sr-only type-label-md text-primary",
          "focus:not-sr-only focus:fixed focus:top-md focus:left-md focus:z-10 focus:bg-on-primary focus:px-md focus:py-sm",
        )}
      >
        Skip to content
      </a>
      <header className="bg-neutral">
        <div
          className={cn(
            "flex flex-col gap-sm px-md py-md",
            "xl:h-bar xl:flex-row xl:items-center xl:gap-lg xl:px-margin xl:py-0",
          )}
        >
          <Link
            to={{ pathname: "/", search }}
            className="inline-flex min-h-11 items-center gap-sm self-start type-label-md text-primary xl:self-auto"
          >
            <svg
              aria-hidden="true"
              focusable="false"
              viewBox="0 0 20 20"
              className="size-5 shrink-0"
            >
              <rect width="20" height="20" className="fill-primary" />
              <rect x="5" y="5" width="10" height="10" className="fill-neutral" />
            </svg>
            AFF4-L Coverage Lab
          </Link>
          <nav aria-label="Main" className="xl:flex-1">
            <ul className="flex flex-wrap gap-x-lg xl:justify-center">
              {PRIMARY_NAV.map((item) => (
                <li key={item.to}>
                  <NavItem to={item.to} search={search} label={item.label} size="md" />
                </li>
              ))}
            </ul>
          </nav>
          <div className="flex flex-wrap items-center gap-x-lg gap-y-sm">
            <SegmentedControl
              label="Hash algorithm"
              options={hashOptions}
              value={hashAlgorithm}
              onValueChange={onHashAlgorithmChange}
            />
            <nav aria-label="Account and method">
              <ul className="flex flex-wrap gap-x-md">
                {secondaryNav.map((item) => (
                  <li key={item.to}>
                    <NavItem to={item.to} search={search} label={item.label} size="sm" />
                  </li>
                ))}
              </ul>
            </nav>
          </div>
        </div>
        <EngravedDivider />
      </header>
      <main id="main" ref={mainRef} tabIndex={-1} className="flex-1 px-md py-xl xl:px-margin">
        {children}
      </main>
      <footer className="px-md pb-lg xl:px-margin">
        <EngravedDivider className="mb-md" />
        <p className="type-label-sm text-secondary">
          Specification under test: {SPECIFICATION_REVISION}.
        </p>
      </footer>
    </div>
  );
}
