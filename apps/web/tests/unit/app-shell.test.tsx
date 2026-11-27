import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { RouterProvider, createMemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { routes } from "../../src/app/routes";
import { AppShell, type Viewer } from "../../src/components/app-shell/AppShell";

function renderShell(path: string, viewer: Viewer = { status: "signed-out" }) {
  const onChange = vi.fn();
  const router = createMemoryRouter(
    [
      {
        path: "*",
        element: (
          <AppShell viewer={viewer} hashAlgorithm="sha512" onHashAlgorithmChange={onChange}>
            <p>Page content</p>
          </AppShell>
        ),
      },
    ],
    { initialEntries: [path] },
  );
  render(<RouterProvider router={router} />);
  return { onChange, router };
}

describe("AppShell", () => {
  it("shows the mark, the product name and the five page names", () => {
    renderShell("/runs");
    expect(screen.getByRole("link", { name: "AFF4-L Coverage Lab" })).toBeDefined();
    const nav = screen.getByRole("navigation", { name: "Main" });
    expect(
      within(nav)
        .getAllByRole("link")
        .map((link) => link.textContent),
    ).toEqual(["Containers", "Mutations", "Runs", "Coverage", "Diff"]);
  });

  it("marks the active page with ink, aria-current and a 6px ink dot", () => {
    renderShell("/coverage/run-set-1");
    const nav = screen.getByRole("navigation", { name: "Main" });
    const active = within(nav).getByRole("link", { name: "Coverage" });
    expect(active.getAttribute("aria-current")).toBe("page");
    expect(active.className).toContain("text-primary");
    const dot = within(active).getByTestId("active-dot");
    expect(dot.className).toContain("size-1.5");
    expect(dot.className).toContain("rounded-full");
    const inactive = within(nav).getByRole("link", { name: "Runs" });
    expect(inactive.className).toContain("text-secondary");
    expect(within(inactive).queryByTestId("active-dot")).toBeNull();
  });

  it("keeps the hash algorithm in every navigation link", () => {
    renderShell("/");
    for (const link of within(screen.getByRole("navigation", { name: "Main" })).getAllByRole(
      "link",
    )) {
      expect(link.getAttribute("href")).toMatch(/\?hash=sha512$/);
    }
  });

  it("holds the hash algorithm segmented control", () => {
    const { onChange } = renderShell("/");
    const group = screen.getByRole("radiogroup", { name: "Hash algorithm" });
    expect(within(group).getByRole<HTMLInputElement>("radio", { name: "SHA-512" }).checked).toBe(
      true,
    );
    fireEvent.click(within(group).getByRole("radio", { name: "SHA-256" }));
    expect(onChange).toHaveBeenCalledWith("sha256");
  });

  it("shows Method and Sign in to visitors", () => {
    renderShell("/");
    const links = within(
      screen.getByRole("navigation", { name: "Account and method" }),
    ).getAllByRole("link");
    expect(links.map((link) => link.textContent)).toEqual(["Method", "Sign in"]);
  });

  it("shows Account and Admin to a signed-in admin", () => {
    renderShell("/", { status: "signed-in", isAdmin: true });
    const links = within(
      screen.getByRole("navigation", { name: "Account and method" }),
    ).getAllByRole("link");
    expect(links.map((link) => link.textContent)).toEqual(["Method", "Account", "Admin"]);
  });

  it("hides Admin from a signed-in researcher", () => {
    renderShell("/", { status: "signed-in", isAdmin: false });
    const links = within(
      screen.getByRole("navigation", { name: "Account and method" }),
    ).getAllByRole("link");
    expect(links.map((link) => link.textContent)).toEqual(["Method", "Account"]);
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

describe("hash algorithm state", () => {
  it("adds the default to the URL and changes it from the segmented control", async () => {
    const router = createMemoryRouter(routes, { initialEntries: ["/runs"] });
    render(<RouterProvider router={router} />);
    await screen.findByRole("heading", { level: 1, name: "Runs" });
    expect(router.state.location.search).toBe("?hash=sha256");

    fireEvent.click(screen.getByRole("radio", { name: "SHA-512" }));
    expect(router.state.location.search).toBe("?hash=sha512");
    expect(screen.getByRole<HTMLInputElement>("radio", { name: "SHA-512" }).checked).toBe(true);

    fireEvent.click(
      within(screen.getByRole("navigation", { name: "Main" })).getByRole("link", { name: "Diff" }),
    );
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
