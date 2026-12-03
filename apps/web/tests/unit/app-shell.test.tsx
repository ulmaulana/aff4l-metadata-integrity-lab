import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { RouterProvider, createMemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { routes } from "../../src/app/routes";
import { AppShell, type Viewer } from "../../src/components/app-shell/AppShell";

function renderShell(path: string, viewer: Viewer = { status: "signed-out" }) {
  const router = createMemoryRouter(
    [
      {
        path: "*",
        element: (
          <AppShell viewer={viewer} hashAlgorithm="sha512">
            <p>Page content</p>
          </AppShell>
        ),
      },
    ],
    { initialEntries: [path] },
  );
  render(<RouterProvider router={router} />);
  return { router };
}

const mainNav = () => screen.getByRole("navigation", { name: "Main" });
const accountNav = () => screen.getByRole("navigation", { name: "Account and method" });
const menuButton = () => screen.getByRole("button", { name: "Menu" });

describe("AppShell sidebar", () => {
  it("shows the mark, the product name and the five workflow pages as a numbered list", () => {
    renderShell("/runs");
    expect(screen.getByRole("link", { name: "AFF4-L Coverage Lab" })).toBeDefined();
    const list = within(mainNav()).getByRole("list");
    expect(list.tagName).toBe("OL");
    const links = within(list).getAllByRole("link");
    expect(links.map((link) => link.textContent)).toEqual([
      "1Containers",
      "2Mutations",
      "3Runs",
      "4Coverage",
      "5Diff",
    ]);
    // The step number is code-sm label gray and not part of the link's name.
    for (const [index, link] of links.entries()) {
      const step = within(link).getByTestId("step");
      expect(step.textContent).toBe(String(index + 1));
      expect(step.getAttribute("aria-hidden")).toBe("true");
      expect(step.className).toContain("type-code-sm");
      expect(step.className).toContain("text-secondary");
      expect(link.className).toContain("min-h-11");
    }
    expect(within(mainNav()).getByRole("link", { name: "Coverage" })).toBeDefined();
  });

  it("marks the active page with ink, aria-current and a 6px ink dot", () => {
    renderShell("/coverage/run-set-1");
    const active = within(mainNav()).getByRole("link", { name: "Coverage" });
    expect(active.getAttribute("aria-current")).toBe("page");
    expect(active.className).toContain("text-primary");
    const dot = within(active).getByTestId("active-dot");
    expect(dot.className).toContain("size-1.5");
    expect(dot.className).toContain("rounded-full");
    const inactive = within(mainNav()).getByRole("link", { name: "Runs" });
    expect(inactive.className).toContain("text-secondary");
    expect(within(inactive).queryByTestId("active-dot")).toBeNull();
  });

  it("keeps the hash algorithm in every navigation link and holds no segmented control", () => {
    renderShell("/");
    for (const link of within(mainNav()).getAllByRole("link")) {
      expect(link.getAttribute("href")).toMatch(/\?hash=sha512$/);
    }
    expect(screen.queryByRole("radiogroup")).toBeNull();
  });

  it("shows Method, Sign in and Create account to visitors", () => {
    renderShell("/");
    const links = within(accountNav()).getAllByRole("link");
    expect(links.map((link) => link.textContent)).toEqual(["Method", "Sign in", "Create account"]);
  });

  it("shows only Method while the session is loading", () => {
    renderShell("/", { status: "loading" });
    const links = within(accountNav()).getAllByRole("link");
    expect(links.map((link) => link.textContent)).toEqual(["Method"]);
  });

  it("shows Account and Admin to a signed-in admin", () => {
    renderShell("/", { status: "signed-in", isAdmin: true });
    const links = within(accountNav()).getAllByRole("link");
    expect(links.map((link) => link.textContent)).toEqual(["Method", "Account", "Admin"]);
  });

  it("hides Admin from a signed-in researcher", () => {
    renderShell("/", { status: "signed-in", isAdmin: false });
    const links = within(accountNav()).getAllByRole("link");
    expect(links.map((link) => link.textContent)).toEqual(["Method", "Account"]);
  });

  it("toggles the drawer from Menu, closes on Escape and returns focus, and closes on navigation", async () => {
    const { router } = renderShell("/runs");
    const button = menuButton();
    const drawerId = button.getAttribute("aria-controls");
    expect(drawerId).toBeTruthy();
    const drawer = document.getElementById(drawerId ?? "");
    expect(button.getAttribute("aria-expanded")).toBe("false");
    expect(drawer?.getAttribute("data-state")).toBe("closed");

    fireEvent.click(button);
    expect(button.getAttribute("aria-expanded")).toBe("true");
    expect(drawer?.getAttribute("data-state")).toBe("open");

    fireEvent.keyDown(document, { key: "Escape" });
    expect(button.getAttribute("aria-expanded")).toBe("false");
    expect(drawer?.getAttribute("data-state")).toBe("closed");
    expect(document.activeElement).toBe(button);

    fireEvent.click(button);
    expect(drawer?.getAttribute("data-state")).toBe("open");
    await act(async () => {
      await router.navigate("/diff");
    });
    expect(drawer?.getAttribute("data-state")).toBe("closed");
  });

  it("offers a skip link and moves focus to the content after navigation", async () => {
    const { router } = renderShell("/");
    expect(screen.getByRole("link", { name: "Skip to content" }).getAttribute("href")).toBe(
      "#main",
    );
    await act(async () => {
      await router.navigate("/runs");
    });
    expect(document.activeElement).toBe(screen.getByRole("main"));
  });
});

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("hash algorithm state", () => {
  beforeEach(() => {
    vi.stubGlobal(
      "fetch",
      vi.fn((input: string | URL | Request) => {
        const url = new URL(
          typeof input === "string" ? input : input instanceof URL ? input.href : input.url,
          window.location.origin,
        );
        if (url.pathname === "/api/me") {
          return Promise.resolve(jsonResponse({ signed_in: false, user: null }));
        }
        if (url.pathname === "/api/verifiers") {
          return Promise.resolve(jsonResponse({ verifiers: [] }));
        }
        if (url.pathname === "/api/catalog") {
          return Promise.resolve(
            jsonResponse({
              profile: { hash_algorithm: "sha256", signature_form: "cms" },
              entries: [],
            }),
          );
        }
        return Promise.resolve(
          jsonResponse(
            { error: { code: "sign_in_required", message: "Sign-in required.", details: null } },
            401,
          ),
        );
      }),
    );
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("adds the default to the URL and changes it from the page header control", async () => {
    const router = createMemoryRouter(routes, { initialEntries: ["/mutations"] });
    render(<RouterProvider router={router} />);
    await screen.findByRole("heading", { level: 1, name: "Mutations" });
    expect(router.state.location.search).toBe("?hash=sha256");

    fireEvent.click(screen.getByRole("radio", { name: "SHA-512" }));
    expect(router.state.location.search).toBe("?hash=sha512");
    expect(screen.getByRole<HTMLInputElement>("radio", { name: "SHA-512" }).checked).toBe(true);

    fireEvent.click(within(mainNav()).getByRole("link", { name: "Diff" }));
    await screen.findByRole("heading", { level: 1, name: "Metadata diff" });
    expect(router.state.location.search).toBe("?hash=sha512");
  });

  it("adopts the value of a shared link and keeps it after visiting a link without it", async () => {
    const router = createMemoryRouter(routes, { initialEntries: ["/coverage/demo?hash=sha512"] });
    render(<RouterProvider router={router} />);
    await screen.findByRole("heading", { level: 1, name: "Coverage matrix" });
    expect(screen.getByRole<HTMLInputElement>("radio", { name: "SHA-512" }).checked).toBe(true);

    await act(async () => {
      await router.navigate("/method");
    });
    expect(router.state.location.search).toBe("?hash=sha512");
  });

  it("replaces an unknown value with the current choice", async () => {
    const router = createMemoryRouter(routes, { initialEntries: ["/?hash=md5"] });
    render(<RouterProvider router={router} />);
    await screen.findByRole("heading", { level: 1 });
    expect(router.state.location.search).toBe("?hash=sha256");
  });
});
