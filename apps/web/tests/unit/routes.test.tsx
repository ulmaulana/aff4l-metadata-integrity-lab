import { fireEvent, render, screen, within } from "@testing-library/react";
import { RouterProvider, createMemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { routes } from "../../src/app/routes";
import { routeFetch, signedInMe, signedOut, signedOutMe } from "./api-fixtures";

const pages = [
  ["/", "Demonstration run set"],
  ["/containers", "Containers"],
  ["/containers/7", "Container inspector"],
  ["/mutations", "Mutations"],
  ["/runs", "Runs"],
  ["/coverage", "Coverage"],
  ["/coverage/rs-1", "Coverage matrix"],
  ["/diff", "Metadata diff"],
  ["/method", "Method"],
  ["/account", "Account"],
  ["/admin", "Admin"],
  ["/share#AbCdEfGhIjKlMnOpQrStUvWxYz0123456789-_", "Shared run set"],
  ["/share/token-in-path", "Page not found"],
  ["/sign-in", "Sign in"],
  ["/no-such-page", "Page not found"],
] as const;

function renderAt(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  render(<RouterProvider router={router} />);
  return router;
}

// Pages that call the api see a signed-out visitor; their own tests cover signed-in data.
beforeEach(() => {
  vi.stubGlobal(
    "fetch",
    routeFetch({
      "GET /api/me": signedOutMe,
      "GET /api/containers?limit=25&offset=0": signedOut,
      "GET /api/containers/7/inspection": signedOut,
      "GET /api/mutations?limit=200&offset=0": signedOut,
    }),
  );
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("routes", () => {
  it.each(pages)("%s renders one h1 %s inside the app shell", async (path, heading) => {
    renderAt(path);
    expect(await screen.findByRole("heading", { level: 1, name: heading })).toBeDefined();
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    expect(screen.getByRole("banner")).toBeDefined();
    expect(screen.getByRole("main")).toBeDefined();
    expect(document.title).toBe(`${heading} · AFF4-L Coverage Lab`);
  });

  it("labels the home page as demonstration data", async () => {
    renderAt("/");
    await screen.findByRole("heading", { level: 1 });
    expect(screen.getAllByText(/Demonstration data/).length).toBeGreaterThan(0);
    expect(screen.getByRole("note").textContent).toContain(
      "read-only run set built from the bundled sample files",
    );
  });

  it("offers Run mutation on the empty runs page", async () => {
    // A signed-in account without runs (fixture answers in the api's shapes).
    vi.stubGlobal(
      "fetch",
      routeFetch({
        "GET /api/me": signedInMe,
        "GET /api/runs?limit=50&offset=0": { items: [], total: 0, limit: 50, offset: 0 },
        "GET /api/run-sets?limit=200&offset=0": { items: [], total: 0, limit: 200, offset: 0 },
      }),
    );
    renderAt("/runs");
    await screen.findByRole("heading", { level: 1 });
    expect(await screen.findByText("No runs yet.")).toBeDefined();
    expect(screen.getByRole("link", { name: "Run mutation" }).getAttribute("href")).toBe(
      "/mutations",
    );
  });

  it("reads the share token from the fragment, keeps it there and never shows it", async () => {
    const token = "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789-_";
    const router = renderAt(`/share#${token}`);
    await screen.findByRole("heading", { level: 1, name: "Shared run set" });
    // The api's fixture answer is 404: the page names an unknown or revoked link.
    expect(
      await screen.findByText("This share link does not exist or has been revoked."),
    ).toBeDefined();
    expect(document.body.textContent).not.toContain(token);
    // Adding ?hash= must not drop the fragment that carries the token.
    expect(router.state.location.search).toBe("?hash=sha256");
    expect(router.state.location.hash).toBe(`#${token}`);
    expect(router.state.location.pathname).toBe("/share");
  });

  it.each([[""], ["#short"], ["#has spaces in it, not a token"]])(
    "says a share link %j is incomplete",
    async (fragment) => {
      renderAt(`/share${fragment}`);
      await screen.findByRole("heading", { level: 1, name: "Shared run set" });
      expect(screen.getByText("This share link is incomplete.")).toBeDefined();
    },
  );

  it("switches the signature form on the coverage page", async () => {
    const router = renderAt("/coverage/rs-1");
    await screen.findByRole("heading", { level: 1 });
    const group = screen.getByRole("radiogroup", { name: "Signature form" });
    fireEvent.click(within(group).getByRole("radio", { name: "Raw signature" }));
    await screen.findByText(/Raw signature$/, { selector: "p" });
    expect(router.state.location.search).toContain("signature=raw");
  });

  it("lists the full mutation catalog on the method page", async () => {
    renderAt("/method");
    await screen.findByRole("heading", { level: 1 });
    const table = screen.getByRole("table", {
      name: "Mutation catalog, one mutation per mutated container",
    });
    expect(within(table).getAllByRole("row")).toHaveLength(13);
  });
});
