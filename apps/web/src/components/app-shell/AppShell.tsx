import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { Link, NavLink, useLocation } from "react-router";
import { HASH_PARAM } from "../../app/hash-algorithm";
import { cn } from "../../lib/cn";
import type { HashAlgorithm } from "../../lib/hash";
import { Button } from "../ui/Button";
import { EngravedDivider } from "../ui/EngravedDivider";

/** Who is looking at the app; decides the account items of the navigation. */
export type Viewer =
  { status: "loading" } | { status: "signed-out" } | { status: "signed-in"; isAdmin: boolean };

/** The five workflow pages, in the order the work is done (DESIGN.md "Layout"). */
export const PRIMARY_NAV = [
  { to: "/containers", label: "Containers" },
  { to: "/mutations", label: "Mutations" },
  { to: "/runs", label: "Runs" },
  { to: "/coverage", label: "Coverage" },
  { to: "/diff", label: "Diff" },
] as const;

export const SPECIFICATION_REVISION = "AFF4-L Standard v1.0-ALPHA, Revision 1, September 2026";

const PRODUCT_NAME = "AFF4-L Coverage Lab";

interface NavItemProps {
  to: string;
  search: string;
  label: string;
  /** The workflow step, shown before the label; account items have none. */
  step?: number;
  onNavigate: () => void;
}

/**
 * At least 44px tall. Active is ink with a 6px ink dot after the label; the
 * others are label gray. The step number is in code-sm label gray; it is
 * hidden from assistive technology, which reads the order from the list.
 */
function NavItem({ to, search, label, step, onNavigate }: NavItemProps) {
  return (
    <NavLink
      to={{ pathname: to, search }}
      onClick={onNavigate}
      className={({ isActive }) =>
        cn(
          "flex min-h-11 items-center gap-sm type-label-md transition-colors",
          step === undefined && "pl-lg",
          isActive ? "text-primary" : "text-secondary hover:text-primary",
        )
      }
    >
      {({ isActive }) => (
        <>
          {step === undefined ? null : (
            <span
              aria-hidden="true"
              data-testid="step"
              className="w-md type-code-sm text-secondary"
            >
              {step}
            </span>
          )}
          {label}
          {isActive ? (
            <span
              aria-hidden="true"
              data-testid="active-dot"
              className="size-1.5 shrink-0 rounded-full bg-primary"
            />
          ) : null}
        </>
      )}
    </NavLink>
  );
}

function ProductMark() {
  return (
    <svg aria-hidden="true" focusable="false" viewBox="0 0 20 20" className="size-5 shrink-0">
      <rect width="20" height="20" className="fill-primary" />
      <rect x="5" y="5" width="10" height="10" className="fill-neutral" />
    </svg>
  );
}

export interface AppShellProps {
  viewer: Viewer;
  /** Carried in every navigation link, so the choice follows the reader (`?hash=`). */
  hashAlgorithm: HashAlgorithm;
  children: ReactNode;
}

/**
 * The fixed 248px sidebar on the left from 1024px, separated from the content
 * by the engraved hairline. Below 1024px it becomes an 88px menu bar whose
 * "Menu" button opens the same navigation as a drawer that pushes the content
 * down. The sidebar holds navigation only; page controls sit in page headers.
 */
export function AppShell({ viewer, hashAlgorithm, children }: AppShellProps) {
  const search = `?${HASH_PARAM}=${hashAlgorithm}`;
  const { pathname } = useLocation();
  const mainRef = useRef<HTMLElement>(null);
  const menuButtonRef = useRef<HTMLButtonElement>(null);
  const previousPath = useRef(pathname);
  const drawerId = useId();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [drawerPath, setDrawerPath] = useState(pathname);

  // The drawer closes on every navigation, however it happened (link, back, forward).
  if (drawerPath !== pathname) {
    setDrawerPath(pathname);
    setDrawerOpen(false);
  }

  // Move focus to the page content after a client-side navigation.
  useEffect(() => {
    if (previousPath.current === pathname) return;
    previousPath.current = pathname;
    mainRef.current?.focus();
  }, [pathname]);

  // Escape closes the open drawer and returns focus to the Menu button.
  useEffect(() => {
    if (!drawerOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      setDrawerOpen(false);
      menuButtonRef.current?.focus();
    };
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [drawerOpen]);

  const closeDrawer = () => {
    setDrawerOpen(false);
  };

  // While the session is unknown neither Sign in nor Account shows, so neither flashes.
  const secondaryNav: { to: string; label: string }[] = [{ to: "/method", label: "Method" }];
  if (viewer.status === "signed-in") {
    secondaryNav.push({ to: "/account", label: "Account" });
    if (viewer.isAdmin) secondaryNav.push({ to: "/admin", label: "Admin" });
  } else if (viewer.status === "signed-out") {
    secondaryNav.push(
      { to: "/sign-in", label: "Sign in" },
      { to: "/register", label: "Create account" },
    );
  }

  return (
    <div className="min-h-dvh bg-neutral">
      <a
        href="#main"
        className={cn(
          "sr-only type-label-md text-primary",
          "focus:not-sr-only focus:fixed focus:top-md focus:left-md focus:z-20 focus:bg-on-primary focus:px-md focus:py-sm",
        )}
      >
        Skip to content
      </a>
      <header
        className={cn(
          "bg-neutral",
          "lg:fixed lg:inset-y-0 lg:left-0 lg:z-10 lg:flex lg:w-sidebar lg:flex-col lg:overflow-y-auto",
        )}
      >
        <div className="flex h-bar shrink-0 items-center justify-between gap-md px-md lg:px-lg">
          <Link
            to={{ pathname: "/", search }}
            onClick={closeDrawer}
            className="inline-flex min-h-11 items-center gap-sm type-label-md text-primary"
          >
            <ProductMark />
            {PRODUCT_NAME}
          </Link>
          <Button
            ref={menuButtonRef}
            variant="secondary"
            aria-expanded={drawerOpen}
            aria-controls={drawerId}
            onClick={() => {
              setDrawerOpen((open) => !open);
            }}
            className="lg:hidden"
          >
            Menu
          </Button>
        </div>
        <EngravedDivider className="lg:hidden" />
        {/*
         * Below 1024px the drawer: closed it takes no height and is invisible, so its links
         * leave the tab order; it opens in 240ms and closes in 160ms (DESIGN.md "Motion").
         * From 1024px it is the sidebar's always visible navigation.
         */}
        <div
          id={drawerId}
          data-state={drawerOpen ? "open" : "closed"}
          className={cn(
            "grid transition-[grid-template-rows,visibility]",
            drawerOpen
              ? "visible grid-rows-[1fr] duration-240 ease-expand"
              : "invisible grid-rows-[0fr] duration-160 ease-collapse",
            "lg:visible lg:flex lg:flex-1 lg:flex-col",
          )}
        >
          <div className="min-h-0 overflow-hidden lg:overflow-visible">
            <div className="flex flex-col gap-sm px-md py-sm lg:px-lg lg:pt-0">
              <nav aria-label="Main">
                <ol className="flex flex-col">
                  {PRIMARY_NAV.map((item, index) => (
                    <li key={item.to}>
                      <NavItem
                        to={item.to}
                        search={search}
                        label={item.label}
                        step={index + 1}
                        onNavigate={closeDrawer}
                      />
                    </li>
                  ))}
                </ol>
              </nav>
              <EngravedDivider />
              <nav aria-label="Account and method">
                <ul className="flex flex-col">
                  {secondaryNav.map((item) => (
                    <li key={item.to}>
                      <NavItem
                        to={item.to}
                        search={search}
                        label={item.label}
                        onNavigate={closeDrawer}
                      />
                    </li>
                  ))}
                </ul>
              </nav>
            </div>
            <EngravedDivider className="lg:hidden" />
          </div>
        </div>
        <EngravedDivider
          orientation="vertical"
          className="absolute inset-y-0 right-0 hidden lg:block"
        />
      </header>
      <div className="flex min-h-dvh flex-col lg:pl-sidebar">
        <main
          id="main"
          ref={mainRef}
          tabIndex={-1}
          className="min-w-0 flex-1 px-md py-xl lg:px-margin"
        >
          <div className="mx-auto w-full max-w-300">{children}</div>
        </main>
        <footer className="px-md pb-lg lg:px-margin">
          <div className="mx-auto w-full max-w-300">
            <EngravedDivider className="mb-md" />
            <p className="type-label-sm text-secondary">
              Specification under test: {SPECIFICATION_REVISION}.
            </p>
          </div>
        </footer>
      </div>
    </div>
  );
}
