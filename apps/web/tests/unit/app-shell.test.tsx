import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { RouterProvider, createMemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { routes } from "../../src/app/routes";
import { AppShell, type Viewer } from "../../src/components/app-shell/AppShell";
import { routeFetch } from "./api-fixtures";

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
    expect(inactive.getAttribute("aria-current")).toBeNull();
    expect(within(inactive).queryByTestId("active-dot")).toBeNull();
  });

  it("keeps the hash algorithm in every navigation link", () => {
    renderShell("/");
    const links = [
      ...within(mainNav()).getAllByRole("link"),
      ...within(accountNav()).getAllByRole("link"),
    ];
    for (const link of links) expect(link.getAttribute("href")).toMatch(/\?hash=sha512$/);
  });

  it("holds navigation only: no segmented control", () => {
    renderShell("/");
    expect(within(screen.getByRole("banner")).queryByRole("radiogroup")).toBeNull();
  });

  it("separates Method and the account items from the workflow by a hairline", () => {
    renderShell("/");
    const divider = mainNav().nextElementSibling;
    expect(divider?.getAttribute("data-testid")).toBe("engraved-divider");
    expect(divider?.nextElementSibling).toBe(accountNav());
  });

  it("shows Method, Sign in and Create account to visitors", () => {
    renderShell("/");
    expect(
      within(accountNav())
        .getAllByRole("link")
        .map((link) => link.textContent),
    ).toEqual(["Method", "Sign in", "Create account"]);
  });

  it("shows Account and Admin to a signed-in admin", () => {
    renderShell("/", { status: "signed-in", isAdmin: true });
    expect(
      within(accountNav())
        .getAllByRole("link")
        .map((link) => link.textContent),
    ).toEqual(["Method", "Account", "Admin"]);
  });

  it("hides Admin from a signed-in researcher", () => {
    renderShell("/", { status: "signed-in", isAdmin: false });
    expect(
      within(accountNav())
        .getAllByRole("link")
        .map((link) => link.textContent),
    ).toEqual(["Method", "Account"]);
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

  it("keeps the specification under test in the footer", () => {
    renderShell("/");
    expect(screen.getByRole("contentinfo").textContent).toBe(
      "Specification under test: AFF4-L Standard v1.0-ALPHA, Revision 1, September 2026.",
    );
  });
});

describe("AppShell menu drawer", () => {
  const drawer = () => {
    const id = menuButton().getAttribute("aria-controls");
    const element = id === null ? null : document.getElementById(id);
    if (element === null) throw new Error("The Menu button controls no element");
    return element;
  };

  it("opens and closes the navigation from the Menu button", () => {
    renderShell("/");
    expect(menuButton().getAttribute("aria-expanded")).toBe("false");
    expect(drawer().dataset.state).toBe("closed");
    expect(drawer().contains(mainNav())).toBe(true);
    expect(drawer().contains(accountNav())).toBe(true);

    fireEvent.click(menuButton());
    expect(menuButton().getAttribute("aria-expanded")).toBe("true");
    expect(drawer().dataset.state).toBe("open");

    fireEvent.click(menuButton());
    expect(menuButton().getAttribute("aria-expanded")).toBe("false");
  });

  it("closes on Escape and returns focus to the Menu button", () => {
    renderShell("/");
    fireEvent.click(menuButton());
    within(mainNav()).getByRole("link", { name: "Runs" }).focus();
    fireEvent.keyDown(document.activeElement ?? document, { key: "Escape" });
    expect(menuButton().getAttribute("aria-expanded")).toBe("false");
    expect(document.activeElement).toBe(menuButton());
  });

  it("closes when a link in it is followed, and focus moves to the content", async () => {
    const { router } = renderShell("/");
    fireEvent.click(menuButton());
    await act(async () => {
      fireEvent.click(within(mainNav()).getByRole("link", { name: "Runs" }));
      await Promise.resolve();
    });
    expect(router.state.location.pathname).toBe("/runs");
    expect(menuButton().getAttribute("aria-expanded")).toBe("false");
    expect(document.activeElement).toBe(screen.getByRole("main"));
  });

  it("closes on any navigation, for example the browser's back button", async () => {
    const { router } = renderShell("/runs");
    await act(async () => {
      await router.navigate("/diff");
    });
    fireEvent.click(menuButton());
    expect(menuButton().getAttribute("aria-expanded")).toBe("true");
    await act(async () => {
      await router.navigate(-1);
    });
    expect(router.state.location.pathname).toBe("/runs");
    expect(menuButton().getAttribute("aria-expanded")).toBe("false");
  });
});

describe("hash algorithm state", () => {
  // The session is unknown to these tests' api: pages show their headers either way.
  beforeEach(() => {
    vi.stubGlobal("fetch", routeFetch({}));
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("adds the default to the URL and changes it from the mutations page header", async () => {
    const router = createMemoryRouter(routes, { initialEntries: ["/mutations"] });
    render(<RouterProvider router={router} />);
    await screen.findByRole("heading", { level: 1, name: "Mutations" });
    expect(router.state.location.search).toBe("?hash=sha256");

    const group = screen.getByRole("radiogroup", { name: "Hash algorithm" });
    expect(within(screen.getByRole("banner")).queryByRole("radiogroup")).toBeNull();
    fireEvent.click(within(group).getByRole("radio", { name: "SHA-512" }));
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
