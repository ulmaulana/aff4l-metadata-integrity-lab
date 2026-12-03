import { fireEvent, render, screen, within } from "@testing-library/react";
import { RouterProvider, createMemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { routes } from "../../src/app/routes";

const pages = [
  ["/", "Demonstration run set"],
  ["/containers", "Containers"],
  ["/containers/c-1", "Container inspector"],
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
  ["/register", "Create account"],
  ["/no-such-page", "Page not found"],
] as const;

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function defaultFetch(input: string | URL | Request): Promise<Response> {
  const url = new URL(
    typeof input === "string" ? input : input instanceof URL ? input.href : input.url,
    window.location.origin,
  );
  if (url.pathname === "/api/me")
    return Promise.resolve(jsonResponse({ signed_in: false, user: null }));
  if (url.pathname === "/api/auth/providers")
    return Promise.resolve(jsonResponse({ providers: [] }));
  if (url.pathname === "/api/verifiers") return Promise.resolve(jsonResponse({ verifiers: [] }));
  if (url.pathname === "/api/catalog") {
    return Promise.resolve(
      jsonResponse({
        profile: { hash_algorithm: "sha256", signature_form: "cms" },
        entries: [],
      }),
    );
  }
  if (url.pathname === "/api/demo" || url.pathname.startsWith("/api/shared/")) {
    return Promise.resolve(
      jsonResponse({ error: { code: "not_found", message: "Not found.", details: null } }, 404),
    );
  }
  return Promise.resolve(
    jsonResponse(
      { error: { code: "sign_in_required", message: "Sign-in required.", details: null } },
      401,
    ),
  );
}

const fetchMock = vi.fn<typeof fetch>();

beforeEach(() => {
  fetchMock.mockImplementation((input) => defaultFetch(input));
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
  fetchMock.mockReset();
});

function renderAt(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  render(<RouterProvider router={router} />);
  return router;
}

describe("routes", () => {
  it.each(pages)("%s renders one h1 %s inside the app shell", async (path, heading) => {
    renderAt(path);
    expect(await screen.findByRole("heading", { level: 1, name: heading })).toBeDefined();
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    expect(screen.getByRole("banner")).toBeDefined();
    expect(screen.getByRole("main")).toBeDefined();
    expect(document.title).toBe(`${heading} · AFF4-L Coverage Lab`);
  });

  it("labels the home page as demonstration data and lists the five workflow steps", async () => {
    renderAt("/");
    await screen.findByRole("heading", { level: 1 });
    expect(screen.getAllByText(/Demonstration data/).length).toBeGreaterThan(0);
    expect(screen.getByRole("note").textContent).toContain(
      "read-only run set built from the bundled sample files",
    );
    const steps = screen.getByRole("region", { name: "How the lab works" });
    expect(
      within(steps)
        .getAllByRole("link")
        .map((link) => link.textContent),
    ).toEqual(["Containers", "Mutations", "Runs", "Coverage", "Diff"]);
  });

  it("shows Account and Admin links when signed in as an admin", async () => {
    fetchMock.mockImplementation((input) => {
      const url = new URL(
        typeof input === "string" ? input : input instanceof URL ? input.href : input.url,
        window.location.origin,
      );
      if (url.pathname === "/api/me") {
        return Promise.resolve(
          jsonResponse({
            signed_in: true,
            user: {
              id: 1,
              provider: "github",
              display_name: "Admin Fixture",
              email: null,
              role: "admin",
              is_admin: true,
              suspended: false,
              created_at: "2026-11-27T00:00:00Z",
            },
          }),
        );
      }
      return defaultFetch(input);
    });
    renderAt("/method");
    const nav = screen.getByRole("navigation", { name: "Account and method" });
    expect(await within(nav).findByRole("link", { name: "Account" })).toBeDefined();
    expect(await within(nav).findByRole("link", { name: "Admin" })).toBeDefined();
  });

  it("lists configured OAuth providers on the sign-in page", async () => {
    fetchMock.mockImplementation((input) => {
      const url = new URL(
        typeof input === "string" ? input : input instanceof URL ? input.href : input.url,
        window.location.origin,
      );
      if (url.pathname === "/api/auth/providers") {
        return Promise.resolve(
          jsonResponse({
            providers: [
              { provider: "github", display_name: "GitHub", login_path: "/api/auth/github/login" },
              { provider: "google", display_name: "Google", login_path: "/api/auth/google/login" },
            ],
          }),
        );
      }
      return defaultFetch(input);
    });
    renderAt("/sign-in");
    expect(await screen.findByRole("link", { name: "Sign in with GitHub" })).toBeDefined();
    expect(await screen.findByRole("link", { name: "Sign in with Google" })).toBeDefined();
  });

  it("shows the evidence notice on the inspector permanently", async () => {
    renderAt("/containers/c-1");
    await screen.findByRole("heading", { level: 1 });
    expect(screen.getByRole("note").textContent).toContain("Do not upload real case evidence.");
    expect(screen.getByText("c-1").tagName).toBe("CODE");
    for (const section of ["Members", "Checks", "Container digest", "Turtle source"]) {
      expect(screen.getByRole("region", { name: section })).toBeDefined();
    }
  });

  it("offers Run mutation on the empty runs page", async () => {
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
    expect(await screen.findByText("No shared results to show.")).toBeDefined();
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

  it("describes the container digest as SHA-256 on a 16 by 16 grid, whatever the hash choice", async () => {
    renderAt("/containers/c-1?hash=sha512");
    await screen.findByRole("heading", { level: 1 });
    const section = screen.getByRole("region", { name: "Container digest" });
    expect(section.textContent).toContain("SHA-256 digest of the container");
    expect(section.textContent).toContain("16 by 16 dot grid");
    expect(section.textContent).not.toContain("SHA-512");
  });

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
