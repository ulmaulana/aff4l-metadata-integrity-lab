import { Link, isRouteErrorResponse, useRouteError } from "react-router";
import { Page } from "../components/page/Page";
import { Button } from "../components/ui/Button";
import { EmptyState } from "../components/ui/states";

export function NotFoundPage() {
  return (
    <Page title="Page not found">
      <EmptyState
        title="No page at this address."
        description="Check the address, or open the demonstration run set."
        action={
          <Button asChild variant="secondary">
            <Link to="/">Open demonstration run set</Link>
          </Button>
        }
      />
    </Page>
  );
}

/** Shown when rendering a page throws. Names the failure without internals. */
export function RouteErrorPage() {
  const error = useRouteError();
  const step = isRouteErrorResponse(error)
    ? `Loading the page (HTTP ${String(error.status)})`
    : "Rendering the page";
  return (
    <Page title="Page failed">
      <div role="alert" className="flex flex-col items-start gap-md py-xl">
        <p className="type-headline-md text-primary">{step} failed.</p>
        <Button
          variant="secondary"
          onClick={() => {
            window.location.reload();
          }}
        >
          Reload page
        </Button>
      </div>
    </Page>
  );
}
