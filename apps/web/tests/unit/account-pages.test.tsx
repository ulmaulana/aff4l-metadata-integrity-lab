import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import type { ReactElement } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  safeNextPath,
  useViewer,
  type AccountOut,
  type MeOut,
  type UserOut,
} from "../../src/api/account";
import { HashAlgorithmProvider } from "../../src/app/hash-algorithm";
import { AppShell } from "../../src/components/app-shell/AppShell";
import { AccountPage } from "../../src/pages/AccountPages";
import { routeFetch } from "./api-fixtures";
import { renderWithProviders, requestPath } from "./render-with-providers";

// Fixture accounts and usage in the API's shapes.
const MIB = 1024 * 1024;

function user(overrides: Partial<UserOut> = {}): UserOut {
  return {
    id: 4,
    username: "ada",
    display_name: "Ada Researcher",
    is_admin: false,
    suspended: false,
    created_at: "2026-11-01T08:00:00Z",
    ...overrides,
  };
}

const me = (overrides: Partial<UserOut> = {}): MeOut => ({
  signed_in: true,
  user: user(overrides),
});
const visitor: MeOut = { signed_in: false, user: null };

const account: AccountOut = {
  user: user(),
  usage: {
    storage_bytes: Math.round(12.3 * MIB),
    storage_reserved_bytes: 0,
    storage_bytes_limit: 200 * MIB,
    runs_today: 5,
    runs_per_day_limit: 200,
    queued_jobs: 2,
    queued_jobs_limit: 20,
    pending_runs: 3,
  },
};

let fetchMock: ReturnType<typeof routeFetch>;

function answer(routes: Record<string, unknown>) {
  fetchMock = routeFetch(routes);
  vi.stubGlobal("fetch", fetchMock);
}

function calls(): string[] {
  return fetchMock.mock.calls.map(
    ([input, init]) => `${(init?.method ?? "GET").toUpperCase()} ${requestPath(input)}`,
  );
}

function render(ui: ReactElement, path: string) {
  return renderWithProviders(<HashAlgorithmProvider>{ui}</HashAlgorithmProvider>, { path });
}

beforeEach(() => {
  document.cookie = "coverage_csrf=test-csrf";
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("safeNextPath", () => {
  it.each([
    ["/coverage/3", "/coverage/3"],
    ["/share", "/share"],
    ["//evil.example", "/"],
    ["https://evil.example", "/"],
    ["/api/me", "/"],
    ["/a\\b", "/"],
    ["/with space", "/"],
    [null, "/"],
  ])("%j becomes %j", (value, expected) => {
    expect(safeNextPath(value)).toBe(expected);
  });

  it("falls back to the given path", () => {
    expect(safeNextPath("//evil.example", "/containers")).toBe("/containers");
    expect(safeNextPath(null, "/containers")).toBe("/containers");
    expect(safeNextPath("/runs", "/containers")).toBe("/runs");
  });
});

describe("AppShell with the session", () => {
  function Shell() {
    return (
      <AppShell viewer={useViewer()} hashAlgorithm="sha256">
        <p>Page content</p>
      </AppShell>
    );
  }

  const links = () =>
    within(screen.getByRole("navigation", { name: "Account and method" }))
      .getAllByRole("link")
      .map((link) => link.textContent);

  it("shows neither Sign in nor Account while the session is unknown", () => {
    vi.stubGlobal(
      "fetch",
      vi.fn<typeof fetch>(() => new Promise(() => undefined)),
    );
    renderWithProviders(<Shell />);
    expect(links()).toEqual(["Method"]);
  });

  it("shows Account and Admin after an admin signs in", async () => {
    answer({ "GET /api/me": me({ is_admin: true }) });
    renderWithProviders(<Shell />);
    await waitFor(() => {
      expect(links()).toEqual(["Method", "Account", "Admin"]);
    });
  });

  it("shows Sign in and Create account to a visitor", async () => {
    answer({ "GET /api/me": visitor });
    renderWithProviders(<Shell />);
    await waitFor(() => {
      expect(links()).toEqual(["Method", "Sign in", "Create account"]);
    });
  });
});

describe("AccountPage", () => {
  it("asks a visitor to sign in and returns to the account afterwards", async () => {
    answer({ "GET /api/me": visitor });
    render(<AccountPage />, "/account");
    expect(await screen.findByText("Sign in to see your account.")).toBeDefined();
    expect(screen.getByRole("link", { name: "Sign in" }).getAttribute("href")).toBe(
      "/sign-in?next=%2Faccount",
    );
    expect(calls()).toEqual(["GET /api/me"]);
  });

  it("shows the name and usage against quota with unit labels", async () => {
    answer({ "GET /api/me": me(), "GET /api/account": account });
    render(<AccountPage />, "/account");
    expect(await screen.findByText("12.3")).toBeDefined();
    expect(screen.getByText("Ada Researcher")).toBeDefined();
    expect(screen.getByText("ada").tagName).toBe("CODE");
    expect(document.body.textContent).not.toMatch(/GitHub|Google|@/);
    expect(screen.getByRole("form", { name: "Change password" })).toBeDefined();
    expect(screen.getByText("Limit 200.0 MB · 6% used")).toBeDefined();
    expect(screen.getByText("05")).toBeDefined();
    expect(screen.getByText("Limit 200 per day (UTC) · 2% used")).toBeDefined();
    expect(screen.getByText("02")).toBeDefined();
    expect(screen.getByText("Limit 20 at once · 3 more waiting for a slot")).toBeDefined();
    // Stored and reserved storage each have a row in MB.
    expect(screen.getAllByText("MB")).toHaveLength(2);
    for (const unit of ["runs", "jobs"]) expect(screen.getByText(unit)).toBeDefined();
  });

  it("shows the storage that pending uploads reserve next to the stored bytes", async () => {
    answer({
      "GET /api/me": me(),
      // One pending container upload reserves its full 25 MiB until its link expires.
      "GET /api/account": {
        ...account,
        usage: { ...account.usage, storage_reserved_bytes: 25 * MIB },
      },
    });
    render(<AccountPage />, "/account");
    expect(await screen.findByText("Reserved by pending uploads")).toBeDefined();
    expect(screen.getByText("25.0")).toBeDefined();
    // The quota counts 12.3 MB stored and 25.0 MB reserved together: 18% of 200 MB.
    expect(
      screen.getByText(
        "25.0 MB per container upload, 5.0 MB per screenshot or log, until the upload link expires · 18% of the limit used or reserved",
      ),
    ).toBeDefined();
    expect(screen.getByText("Limit 200.0 MB · 6% used")).toBeDefined();
  });

  it("exports the account data as a file", async () => {
    answer({
      "GET /api/me": me(),
      "GET /api/account": account,
      "GET /api/account/export": () =>
        new Response('{"data": {}}', {
          headers: {
            "Content-Type": "application/json",
            "Content-Disposition": 'attachment; filename="coverage-lab-account.json"',
          },
        }),
    });
    Object.defineProperty(URL, "createObjectURL", {
      value: vi.fn(() => "blob:fixture"),
      configurable: true,
    });
    Object.defineProperty(URL, "revokeObjectURL", { value: vi.fn(), configurable: true });
    const saved: string[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      saved.push(this.download);
    });
    render(<AccountPage />, "/account");
    fireEvent.click(await screen.findByRole("button", { name: "Export my data" }));
    expect(await screen.findByText("coverage-lab-account.json")).toBeDefined();
    expect(saved).toEqual(["coverage-lab-account.json"]);
  });

  it("asks to confirm the deletion in place, can be kept, then deletes and signs out", async () => {
    answer({
      "GET /api/me": me(),
      "GET /api/account": account,
      "DELETE /api/account": {
        scheduled: true,
        message: "Account deletion scheduled. Every row and file is removed within 24 hours.",
      },
    });
    render(<AccountPage />, "/account");
    const trigger = await screen.findByRole("button", { name: "Delete my account" });

    vi.useFakeTimers();
    fireEvent.click(trigger);
    const step = screen.getByRole("group", { name: "Delete your account and all its data?" });
    expect(document.activeElement).toBe(step);
    // The trigger gives way to the confirmation, so one button carries the label.
    expect(screen.getAllByRole("button", { name: "Delete my account" })).toHaveLength(1);
    fireEvent.click(within(step).getByRole("button", { name: "Keep my account" }));
    act(() => {
      vi.advanceTimersByTime(160);
    });
    vi.useRealTimers();
    expect(screen.queryByRole("group")).toBeNull();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Delete my account" }));
    expect(calls()).not.toContain("DELETE /api/account");

    fireEvent.click(screen.getByRole("button", { name: "Delete my account" }));
    fireEvent.click(
      within(screen.getByRole("group")).getByRole("button", { name: "Delete my account" }),
    );
    expect(
      (await screen.findAllByText(/Account deletion scheduled\. Every row and file is removed/))
        .length,
    ).toBeGreaterThan(0);
    expect(await screen.findByText("Sign in to see your account.")).toBeDefined();
    expect(calls()).toContain("DELETE /api/account");
  });

  it("signs out everywhere and says how many sessions ended", async () => {
    answer({
      "GET /api/me": me(),
      "GET /api/account": account,
      "POST /api/auth/logout-everywhere": { signed_out: true, sessions_ended: 3 },
    });
    render(<AccountPage />, "/account");
    fireEvent.click(await screen.findByRole("button", { name: "Sign out everywhere" }));
    expect(
      (await screen.findAllByText("Signed out everywhere: 3 sessions ended.")).length,
    ).toBeGreaterThan(0);
    expect(screen.getByText("Sign in to see your account.")).toBeDefined();
  });

  it("shows a suspended account its state and sign-out only", async () => {
    answer({ "GET /api/me": me({ suspended: true }) });
    render(<AccountPage />, "/account");
    expect(await screen.findByText(/This account is suspended\./)).toBeDefined();
    expect(screen.getByRole("button", { name: "Sign out" })).toBeDefined();
    expect(screen.queryByRole("button", { name: "Delete my account" })).toBeNull();
    expect(screen.queryByRole("form", { name: "Change password" })).toBeNull();
    expect(calls()).not.toContain("GET /api/account");
  });
});
