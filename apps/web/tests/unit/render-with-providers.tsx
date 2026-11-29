import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { RouterProvider, createMemoryRouter, type RouteObject } from "react-router";
import type { ContainerOut } from "../../src/api/types";

/** A query client for one test: no retries, no caching between tests. */
export function testQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: Infinity }, mutations: { retry: false } },
  });
}

/**
 * Renders `ui` at `path` inside a memory router and a fresh query client.
 * `routePath` is the route pattern, for pages that read URL parameters.
 */
export function renderWithProviders(
  ui: ReactElement,
  { path = "/", routePath = "*" }: { path?: string; routePath?: string } = {},
) {
  const client = testQueryClient();
  const routes: RouteObject[] = [{ path: routePath, element: ui }];
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  const result = render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return { ...result, client, router };
}

/** A container in the API's shape. Fixture values, not a real container. */
export function containerFixture(overrides: Partial<ContainerOut> = {}): ContainerOut {
  return {
    id: 7,
    display_name: "upload-test.aff4",
    digest: "ab".repeat(32),
    size: 4096,
    origin: "uploaded",
    signature_form: null,
    build_summary: null,
    created_at: "2026-11-27T08:00:00Z",
    expires_at: "2026-12-11T08:00:00Z",
    ...overrides,
  };
}

/** A JSON response as the API sends it. */
export function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

/** The path and query of a fetch call's input. */
export function requestPath(input: RequestInfo | URL): string {
  const url =
    typeof input === "string"
      ? new URL(input, window.location.origin)
      : input instanceof URL
        ? input
        : new URL(input.url);
  return `${url.pathname}${url.search}`;
}
