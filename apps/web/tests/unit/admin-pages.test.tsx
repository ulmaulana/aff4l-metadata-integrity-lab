import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { MeOut } from "../../src/api/account";
import type {
  AdminUserPage,
  AuditPage,
  QueueStatusOut,
  VerifierHealthOut,
} from "../../src/api/admin";
import type { DemoRunSetOut, ImportPlanOut } from "../../src/api/run-sets";
import { HashAlgorithmProvider } from "../../src/app/hash-algorithm";
import { AdminPage } from "../../src/pages/AccountPages";
import { routeFetch } from "./api-fixtures";
import { json, renderWithProviders, requestPath } from "./render-with-providers";

// Fixtures in the API's shapes; not real accounts, queues or verifier output.
const MIB = 1024 * 1024;
const PROFILE = { hash_algorithm: "sha256", signature_form: "cms" } as const;

function meAs(isAdmin: boolean): MeOut {
  return {
    signed_in: true,
    user: {
      id: 1,
      username: "owner",
      display_name: "Owner",
      is_admin: isAdmin,
      suspended: false,
      created_at: "2026-11-01T08:00:00Z",
    },
  };
}

const queue: QueueStatusOut = {
  jobs: [{ queue: "run_set_3", status: "todo", count: 4 }],
  live_workers: 0,
  oldest_waiting_at: "2026-11-27T08:00:00Z",
  run_statuses: { queued: 4, running: 1, finished: 30 },
  failures: [
    {
      job_id: 77,
      queue: "run_set_3",
      task_name: "execute_run",
      run_id: 51,
      attempts: 2,
      failed_at: "2026-11-27T07:30:00Z",
    },
  ],
};

const health: VerifierHealthOut = {
  openssl: { available: false, version: null, detail: "openssl was not found on PATH" },
  adapters: [
    {
      key: "reference",
      display_name: "Reference verifier",
      version: "1.0.0",
      mode: "automated",
      runs_in_service: true,
      healthy: false,
      detail: "openssl was not found on PATH",
      capability_confirmed: true,
      capability_source: "coverage_core",
      protections: { "signature.cms": "supported" },
    },
  ],
  capability_tables: [
    {
      verifier: "gemino",
      display_name: "Gemino",
      version: "2.11.0",
      mode: "manual",
      confirmed: false,
      source: "docs/verifiers/gemino-2.11.0.md",
      has_adapter: true,
      protections: { "primary_hash.sha256": "supported", "signature.raw": "unknown" },
    },
  ],
};

const users: AdminUserPage = {
  items: [
    {
      user: {
        id: 5,
        username: "bea",
        display_name: "Bea Examiner",
        is_admin: false,
        suspended: false,
        created_at: "2026-11-02T08:00:00Z",
      },
      usage: {
        storage_bytes: 4 * MIB,
        storage_reserved_bytes: 0,
        storage_bytes_limit: 200 * MIB,
        runs_today: 7,
        runs_per_day_limit: 200,
        queued_jobs: 1,
        queued_jobs_limit: 20,
        pending_runs: 0,
      },
      deletion_pending: false,
      password_set: true,
    },
    {
      user: {
        id: 1,
        username: "owner",
        display_name: "Owner",
        is_admin: true,
        suspended: false,
        created_at: "2026-11-01T08:00:00Z",
      },
      usage: {
        storage_bytes: 0,
        storage_reserved_bytes: 0,
        storage_bytes_limit: 200 * MIB,
        runs_today: 0,
        runs_per_day_limit: 200,
        queued_jobs: 0,
        queued_jobs_limit: 20,
        pending_runs: 0,
      },
      deletion_pending: false,
      password_set: false,
    },
  ],
  total: 2,
  limit: 50,
  offset: 0,
};

function auditPage(offset: number): AuditPage {
  return {
    items: [
      {
        id: 900 - offset,
        actor_id: 5,
        actor_username: "bea",
        action: "export",
        target_type: "run_set",
        target_id: "3",
        details: { format: "csv" },
        created_at: "2026-11-27T08:30:00Z",
      },
    ],
    total: 120,
    limit: 50,
    offset,
  };
}

const demo: DemoRunSetOut = {
  demonstration: true,
  read_only: true,
  notice: "Demonstration data.",
  run_set: {
    id: 1,
    name: "Demonstration run set",
    is_demo: true,
    created_at: "2026-11-27T06:00:00Z",
    plan: {
      sources: [{ signature_form: "cms", container_id: 2, digest: "cd".repeat(32) }],
      profiles: [PROFILE],
      mutations: ["M1", "M12"],
      verifiers: [{ key: "aff4-forensic", version: "0.1.2", mode: "automated", in_service: false }],
      skipped: [],
    },
    run_count: 2,
    status_counts: { awaiting_import: 2 },
  },
};

const plan: ImportPlanOut = {
  run_set_id: 1,
  items: [
    {
      run_id: 61,
      verifier: "aff4-forensic",
      verifier_version: "0.1.2",
      profile: PROFILE,
      recipe: { mutation: "M1" },
      source_digest: "cd".repeat(32),
      mutated_digest: "ef".repeat(32),
    },
  ],
};

let fetchMock: ReturnType<typeof routeFetch>;

function calls(): string[] {
  return fetchMock.mock.calls.map(
    ([input, init]) => `${(init?.method ?? "GET").toUpperCase()} ${requestPath(input)}`,
  );
}

function bodyOf(key: string): unknown {
  const call = fetchMock.mock.calls.find(
    ([input, init]) => `${(init?.method ?? "GET").toUpperCase()} ${requestPath(input)}` === key,
  );
  return typeof call?.[1]?.body === "string" ? (JSON.parse(call[1].body) as unknown) : undefined;
}

function admin(extra: Record<string, unknown> = {}) {
  fetchMock = routeFetch({
    "GET /api/me": meAs(true),
    "GET /api/admin/queue": queue,
    "GET /api/admin/verifiers": health,
    "GET /api/admin/users?limit=50&offset=0": users,
    "GET /api/admin/audit?limit=50&offset=0": auditPage(0),
    "GET /api/admin/audit?limit=50&offset=50": auditPage(50),
    "GET /api/admin/audit?action=export&limit=50&offset=0": auditPage(0),
    "GET /api/demo": demo,
    "GET /api/run-sets/1/import-plan": plan,
    ...extra,
  });
  vi.stubGlobal("fetch", fetchMock);
  return renderWithProviders(
    <HashAlgorithmProvider>
      <AdminPage />
    </HashAlgorithmProvider>,
    { path: "/admin" },
  );
}

beforeEach(() => {
  document.cookie = "coverage_csrf=test-csrf";
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("AdminPage", () => {
  it("is for the admin only, and asks the API nothing else for anyone else", async () => {
    fetchMock = routeFetch({ "GET /api/me": meAs(false) });
    vi.stubGlobal("fetch", fetchMock);
    renderWithProviders(
      <HashAlgorithmProvider>
        <AdminPage />
      </HashAlgorithmProvider>,
      { path: "/admin" },
    );
    expect(await screen.findByText("This page is for the project admin only.")).toBeDefined();
    // ADR 0007: the role comes from `manage set-admin`, not from a server setting.
    expect(screen.getByText(/grants the admin role from the command line/)).toBeDefined();
    expect(calls()).toEqual(["GET /api/me"]);
  });

  it("shows queue depth, failures and whether OpenSSL runs in the api's runtime", async () => {
    admin();
    const queued = await screen.findByText("Queued runs");
    expect(queued.closest("div")?.parentElement?.textContent).toContain("04");
    expect(screen.getByRole("table", { name: "Failed jobs" }).textContent).toContain("execute_run");
    expect(await screen.findByText("Not available")).toBeDefined();
    expect(screen.getByText("OpenSSL command line in the api's runtime")).toBeDefined();
    expect(screen.getAllByText("openssl was not found on PATH").length).toBeGreaterThan(0);
    const adapters = screen.getByRole("table", { name: "Verifier adapters" });
    expect(adapters.textContent).toContain("Not healthy");
    expect(
      screen.getByRole("table", { name: "Capability table of Gemino 2.11.0" }).textContent,
    ).toContain("Signature, raw");
  });

  it("suspends an account and deletes its data after a confirmation step", async () => {
    admin({
      "POST /api/admin/users/5/suspend": { ...users.items[0]?.user, suspended: true },
      "DELETE /api/admin/users/5": {
        scheduled: true,
        message: "Account deletion scheduled. Every row and file is removed within 24 hours.",
      },
    });
    const list = await screen.findByRole("list", { name: "Accounts" });
    const [bea, owner] = within(list).getAllByRole("listitem");
    expect(bea?.textContent).toContain("Account 5 · bea · Password set");
    expect(owner?.textContent).toContain("Account 1 · owner · No password set");
    expect(list.textContent).not.toMatch(/GitHub|Google|@/);
    // Admin accounts are set from the command line, not here.
    expect(within(list).queryByRole("button", { name: /of Owner$/ })).toBeNull();

    fireEvent.click(within(list).getByRole("button", { name: "Suspend account of Bea Examiner" }));
    expect(
      await screen.findByText(/Account suspended: it can no longer use the API/),
    ).toBeDefined();

    fireEvent.click(
      within(list).getByRole("button", { name: "Delete account data of Bea Examiner" }),
    );
    const step = screen.getByRole("group", { name: "Delete every row and file of Bea Examiner?" });
    expect(calls()).not.toContain("DELETE /api/admin/users/5");
    fireEvent.click(
      within(step).getByRole("button", { name: "Delete account data of Bea Examiner" }),
    );
    expect(await screen.findByText(/Account deletion scheduled\./)).toBeDefined();
    expect(calls()).toContain("DELETE /api/admin/users/5");
  });

  it("pages and filters the audit log", async () => {
    admin();
    const table = await screen.findByRole("table", { name: "Audit events, newest first" });
    expect(table.textContent).toContain("Export");
    expect(table.textContent).toContain('{"format":"csv"}');
    expect(table.textContent).toContain("bea (account 5)");
    expect(screen.getByText("Events 1–50 of 120")).toBeDefined();

    const audit = screen.getByRole("region", { name: "Audit log" });
    fireEvent.click(within(audit).getByRole("button", { name: "Show next page" }));
    expect(await screen.findByText("Events 51–100 of 120")).toBeDefined();

    fireEvent.change(screen.getByLabelText("Action"), { target: { value: "export" } });
    fireEvent.click(screen.getByRole("button", { name: "Filter events" }));
    await waitFor(() => {
      expect(calls()).toContain("GET /api/admin/audit?action=export&limit=50&offset=0");
    });

    fireEvent.change(screen.getByLabelText("Actor account id"), { target: { value: "x" } });
    fireEvent.click(screen.getByRole("button", { name: "Filter events" }));
    expect(screen.getByText("An account id is a whole number above zero.")).toBeDefined();
  });

  it("imports manifests into the demonstration run set and lists every refusal", async () => {
    let attempt = 0;
    admin({
      "POST /api/run-sets/1/imports": () => {
        attempt += 1;
        return attempt === 1
          ? json(
              {
                error: {
                  code: "import_rejected",
                  message:
                    "Importing the manifests failed: 1 of 1 were refused, so none was stored.",
                  details: { problems: [{ index: 0, reason: "the recipe digest does not match" }] },
                },
              },
              422,
            )
          : json({ run_set_id: 1, imported: [{ id: 61 }] });
      },
    });
    expect(
      await screen.findByRole("table", { name: "Runs waiting for an imported manifest" }),
    ).toBeDefined();

    const file = new File(['{"manifests": [{"verifier": "aff4-forensic"}]}'], "manifests.json", {
      type: "application/json",
    });
    fireEvent.change(screen.getByLabelText("Manifests file"), { target: { files: [file] } });
    expect(await screen.findByText(/manifests\.json: 1 manifest ready to import\./)).toBeDefined();
    fireEvent.click(screen.getByRole("button", { name: "Import manifests" }));
    expect(await screen.findByText("Manifest 0: the recipe digest does not match")).toBeDefined();
    expect(bodyOf("POST /api/run-sets/1/imports")).toEqual({
      manifests: [{ verifier: "aff4-forensic" }],
    });

    fireEvent.click(screen.getByRole("button", { name: "Import manifests" }));
    expect(await screen.findByText(/Imported 1 run\./)).toBeDefined();
  });

  it("refuses a file that is not a manifests file before sending it", async () => {
    admin();
    await screen.findByRole("table", { name: "Runs waiting for an imported manifest" });
    fireEvent.change(screen.getByLabelText("Manifests file"), {
      target: { files: [new File(["not json"], "notes.txt")] },
    });
    expect(await screen.findByText(/The file is not JSON\./)).toBeDefined();
    fireEvent.click(screen.getByRole("button", { name: "Import manifests" }));
    expect(calls()).not.toContain("POST /api/run-sets/1/imports");
  });
});
