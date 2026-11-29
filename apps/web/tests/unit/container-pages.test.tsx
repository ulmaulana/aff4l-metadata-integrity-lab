import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ContainerInspectorPage, parseContainerId } from "../../src/pages/ContainerInspectorPage";
import { ContainersPage } from "../../src/pages/ContainersPage";
import { DiffPage, defaultMember, isMetadataMember, toDiffLines } from "../../src/pages/DiffPage";
import {
  diffFixture,
  hashImpactFixture,
  inspectorFixture,
  membersFixture,
  mutationFixture,
  routeFetch,
  signedInMe,
  signedOut,
  signedOutMe,
} from "./api-fixtures";
import { containerFixture, json, renderWithProviders, requestPath } from "./render-with-providers";

/** Answers as the API would for a signed-in researcher, unless `routes` says otherwise. */
function useFetch(routes: Record<string, unknown>) {
  const mock = routeFetch({ "GET /api/me": signedInMe, ...routes });
  vi.stubGlobal("fetch", mock);
  return mock;
}

/** The requests the page made, without the session check every gated page starts with. */
function requested(mock: ReturnType<typeof routeFetch>): string[] {
  return mock.mock.calls
    .map(([input, init]) => `${(init?.method ?? "GET").toUpperCase()} ${requestPath(input)}`)
    .filter((call) => call !== "GET /api/me");
}

/** The signed-out state: what the page is for, then Sign in and the demonstration. */
function expectSignedOutState(title: string, next: string) {
  const section = screen.getByRole("region", { name: title });
  expect(within(section).getByRole("link", { name: "Sign in" }).getAttribute("href")).toBe(
    `/sign-in?next=${encodeURIComponent(next)}`,
  );
  expect(
    within(section).getByRole("link", { name: "Open the demonstration" }).getAttribute("href"),
  ).toBe("/");
}

const page = (items: unknown[], total = items.length, offset = 0) => ({
  items,
  total,
  limit: 25,
  offset,
});

beforeEach(() => {
  document.cookie = "coverage_csrf=csrf-token; path=/";
});

afterEach(() => {
  vi.unstubAllGlobals();
  document.cookie = "coverage_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/";
});

describe("ContainersPage", () => {
  it("lists containers with origin, size, digest and expiry", async () => {
    useFetch({
      "GET /api/containers?limit=25&offset=0": page([
        containerFixture({
          id: 3,
          display_name: "sample-a.aff4l",
          origin: "built",
          expires_at: null,
        }),
        containerFixture({
          id: 4,
          display_name: "upload-b.aff4",
          origin: "uploaded",
          size: 5 * 1024 * 1024,
        }),
      ]),
    });
    renderWithProviders(<ContainersPage />, { path: "/containers" });

    const table = await screen.findByRole("table", { name: "Your containers" });
    const rows = within(table).getAllByRole("row");
    expect(rows).toHaveLength(3);
    expect(within(table).getByRole("link", { name: "sample-a.aff4l" }).getAttribute("href")).toBe(
      "/containers/3",
    );
    expect(within(table).getByText("Built")).toBeDefined();
    expect(within(table).getByText("5.0 MB")).toBeDefined();
    expect(within(table).getAllByText("abab abab abab abab …")).toHaveLength(2);
    expect(within(table).getByText("Kept")).toBeDefined();
    expect(within(table).getByText("2026-12-11 08:00:00 UTC")).toBeDefined();
    expect(screen.getByText("1–2 of 2")).toBeDefined();
    expect(screen.getByRole("note").textContent).toContain("Do not upload real case evidence.");
  });

  it("filters by origin and pages through the list", async () => {
    const mock = useFetch({
      "GET /api/containers?limit=25&offset=0": page([containerFixture()], 30),
      "GET /api/containers?limit=25&offset=25": page([containerFixture({ id: 9 })], 30, 25),
      "GET /api/containers?origin=mutated&limit=25&offset=0": page([]),
    });
    renderWithProviders(<ContainersPage />, { path: "/containers" });
    await screen.findByText("1–1 of 30");

    fireEvent.click(screen.getByRole("button", { name: "Show next" }));
    await screen.findByText("26–26 of 30");

    fireEvent.click(screen.getByRole("radio", { name: "Mutated" }));
    await screen.findByText("No containers yet.");
    expect(requested(mock)).toEqual([
      "GET /api/containers?limit=25&offset=0",
      "GET /api/containers?limit=25&offset=25",
      "GET /api/containers?origin=mutated&limit=25&offset=0",
    ]);
  });

  it("shows a visitor what the page is for, without the forms and without asking the API", async () => {
    const mock = useFetch({ "GET /api/me": signedOutMe });
    renderWithProviders(<ContainersPage />, { path: "/containers" });
    expect(
      await screen.findByRole("heading", { level: 2, name: "Sign in to see your containers." }),
    ).toBeDefined();
    expectSignedOutState("Sign in to see your containers.", "/containers");
    expect(screen.getByText(/build or upload a container here/)).toBeDefined();
    expect(screen.queryByRole("heading", { name: "Add container" })).toBeNull();
    expect(screen.queryByRole("radiogroup", { name: "How to add a container" })).toBeNull();
    expect(screen.getByRole("note").textContent).toContain("Do not upload real case evidence.");
    expect(requested(mock)).toEqual([]);
  });

  it("shows the same state when the session expires while the page is open", async () => {
    useFetch({ "GET /api/containers?limit=25&offset=0": signedOut });
    renderWithProviders(<ContainersPage />, { path: "/containers" });
    expect(await screen.findByText("Sign in to see your containers.")).toBeDefined();
    expectSignedOutState("Sign in to see your containers.", "/containers");
  });

  it("names the failed step when the list cannot be loaded", async () => {
    useFetch({
      "GET /api/containers?limit=25&offset=0": () =>
        json(
          {
            error: {
              code: "internal_error",
              message: "The server failed to complete the request.",
            },
          },
          500,
        ),
    });
    renderWithProviders(<ContainersPage />, { path: "/containers" });
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("Loading containers failed.");
    expect(alert.textContent).toContain("The server failed to complete the request.");
    expect(screen.getByRole("button", { name: "Load containers" })).toBeDefined();
  });

  it("builds a reference container from the samples with the chosen options", async () => {
    const mock = useFetch({
      "GET /api/containers?limit=25&offset=0": page([]),
      "GET /api/samples": { files: [{ name: "report.txt", size: 2048, sha256: "aa".repeat(32) }] },
      "POST /api/containers/build": () =>
        json(containerFixture({ id: 21, display_name: "reference-b", origin: "built" }), 201),
    });
    renderWithProviders(<ContainersPage />, { path: "/containers" });
    fireEvent.click(await screen.findByRole("radio", { name: "Build a reference container" }));

    expect(await screen.findByText("report.txt")).toBeDefined();
    fireEvent.click(screen.getByRole("radio", { name: "Off" }));
    fireEvent.click(screen.getByRole("radio", { name: "SHA-512" }));
    fireEvent.click(screen.getByRole("radio", { name: "Raw signature" }));
    fireEvent.click(screen.getByRole("radio", { name: "ECDSA P-256" }));
    fireEvent.change(screen.getByLabelText("Name (optional)"), {
      target: { value: "reference-b" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Build container" }));

    expect(await screen.findByRole("link", { name: "reference-b" })).toBeDefined();
    const build = mock.mock.calls.find(([input]) => requestPath(input) === "/api/containers/build");
    const form = build?.[1]?.body as FormData;
    expect(form.get("secondary")).toBe("false");
    expect(form.getAll("hash_algorithms")).toEqual(["sha512"]);
    expect(form.get("signature")).toBe("raw");
    expect(form.get("key_type")).toBe("ecdsa-p256");
    expect(form.get("name")).toBe("reference-b");
    expect(form.has("files")).toBe(false);
    expect(form.has("key_pem")).toBe(false);
  });

  it("sends an uploaded key once and clears it from the form afterwards", async () => {
    const mock = useFetch({
      "GET /api/containers?limit=25&offset=0": page([]),
      "GET /api/samples": { files: [] },
      "POST /api/containers/build": () =>
        json(
          {
            error: {
              code: "signing_material_invalid",
              message: "Loading the signing material failed: the key does not match the chain.",
            },
          },
          422,
        ),
    });
    renderWithProviders(<ContainersPage />, { path: "/containers" });
    fireEvent.click(await screen.findByRole("radio", { name: "Build a reference container" }));
    fireEvent.click(screen.getByRole("radio", { name: "Upload chain and key" }));

    fireEvent.click(screen.getByRole("button", { name: "Build container" }));
    expect(screen.getByRole("alert").textContent).toBe(
      "Choose both the PEM certificate chain and the PEM private key.",
    );

    fireEvent.change(screen.getByLabelText("Certificate chain (PEM, leaf first)"), {
      target: { files: [new File(["chain"], "chain.pem")] },
    });
    fireEvent.change(screen.getByLabelText("Private key (PEM)"), {
      target: { files: [new File(["key"], "key.pem")] },
    });
    fireEvent.change(screen.getByLabelText("Key password (if the key is encrypted)"), {
      target: { value: "secret" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Build container" }));

    const alert = await screen.findByText(/the key does not match the chain/);
    expect(alert.closest("[role=alert]")?.textContent).toContain("Building the container failed.");
    const build = mock.mock.calls.find(([input]) => requestPath(input) === "/api/containers/build");
    const form = build?.[1]?.body as FormData;
    expect((form.get("key_pem") as File).name).toBe("key.pem");
    expect(form.get("key_password")).toBe("secret");

    // The key field and the password are emptied as soon as the request settles.
    const keyInput = screen.getByLabelText<HTMLInputElement>("Private key (PEM)");
    expect(keyInput.files?.length ?? 0).toBe(0);
    expect(
      screen.getByLabelText<HTMLInputElement>("Key password (if the key is encrypted)").value,
    ).toBe("");

    // Re-run cannot resend a key that is no longer kept.
    fireEvent.click(screen.getByRole("button", { name: "Re-run build" }));
    expect(
      screen.getByText("Choose the private key again: it is not kept after a build."),
    ).toBeDefined();
    expect(requested(mock).filter((call) => call === "POST /api/containers/build")).toHaveLength(1);
  });

  it("refuses evidence files over 3 MB in the browser", async () => {
    useFetch({
      "GET /api/containers?limit=25&offset=0": page([]),
      "GET /api/samples": { files: [] },
    });
    renderWithProviders(<ContainersPage />, { path: "/containers" });
    fireEvent.click(await screen.findByRole("radio", { name: "Build a reference container" }));
    fireEvent.click(screen.getByRole("radio", { name: "My files" }));
    const big = new File(["x"], "big.bin");
    Object.defineProperty(big, "size", { value: 3 * 1024 * 1024 + 1 });
    fireEvent.change(screen.getByLabelText("Files to put in the container"), {
      target: { files: [big] },
    });
    expect(screen.getByText("The files add up to 3.1 MB; the limit is 3.0 MB.")).toBeDefined();
  });
});

describe("ContainerInspectorPage", () => {
  const renderInspector = (path: string) =>
    renderWithProviders(<ContainerInspectorPage />, { path, routePath: "/containers/:id" });

  it("shows the digest grid, every check, the members and the Turtle sources", async () => {
    useFetch({ "GET /api/containers/12/inspection": inspectorFixture });
    renderInspector("/containers/12");

    expect(
      await screen.findByRole("heading", { level: 1, name: "reference-a.aff4l" }),
    ).toBeDefined();
    expect(screen.getByRole("note").textContent).toContain("Do not upload real case evidence.");
    expect(
      screen.getByRole("img", {
        name: "Container digest: SHA-256 digest drawn as a 16 by 16 grid of bits",
      }),
    ).toBeDefined();

    const checks = screen.getByRole("list", { name: "Checks" });
    const mismatch = within(checks).getByText("Mismatch");
    expect(mismatch.getAttribute("data-outcome")).toBe("mismatch");
    expect(mismatch.className).toContain("bg-tertiary");
    expect(mismatch.className).toContain("text-primary");
    expect(within(checks).getByText("Not signed").className).not.toContain("bg-tertiary");
    expect(within(checks).getByText(`${"1111 ".repeat(15)}1111`)).toBeDefined();
    expect(within(checks).getByText(`${"2222 ".repeat(15)}2222`)).toBeDefined();
    expect(screen.getByText("1 check does not hold.")).toBeDefined();

    const members = screen.getByRole("table", { name: "Members" });
    expect(within(members).getByText("Primary metadata")).toBeDefined();
    expect(within(members).getByText("2.0 KB")).toBeDefined();
    expect(within(members).getByText("300 B")).toBeDefined();

    expect(screen.getByRole("region", { name: "information.turtle source" })).toBeDefined();
    fireEvent.click(screen.getByRole("radio", { name: "information.turtle.hashes" }));
    expect(screen.getByRole("region", { name: "information.turtle.hashes source" })).toBeDefined();
    expect(screen.getByRole("button", { name: "Download container" })).toBeDefined();
  });

  it("says when the container does not exist or is not the visitor's", async () => {
    useFetch({});
    renderInspector("/containers/99");
    expect(await screen.findByText("No container with this id.")).toBeDefined();
    expect(screen.getByRole("note").textContent).toContain("Do not upload real case evidence.");
  });

  it("does not call the api for an address that is not a container id", () => {
    const mock = useFetch({});
    renderInspector("/containers/c-1");
    expect(screen.getByText("No container at this address.")).toBeDefined();
    expect(mock).not.toHaveBeenCalled();
  });

  it("reads container ids strictly", () => {
    expect(parseContainerId("12")).toBe(12);
    expect(parseContainerId("012")).toBeNull();
    expect(parseContainerId("1e3")).toBeNull();
    expect(parseContainerId(undefined)).toBeNull();
    expect(parseContainerId("99999999999999999")).toBeNull();
  });
});

describe("DiffPage", () => {
  it("shows the line diff of the first changed member and the hash impact", async () => {
    useFetch({
      "GET /api/mutations?limit=200&offset=0": page([mutationFixture]),
      "GET /api/mutations/5/members": membersFixture,
      "GET /api/mutations/5/diff?member=information.turtle.2": diffFixture,
      "GET /api/mutations/5/hash-impact": hashImpactFixture,
    });
    const { router } = renderWithProviders(<DiffPage />, { path: "/diff" });

    const mutation = await screen.findByLabelText("Mutation");
    expect(screen.getByText("No mutation selected.")).toBeDefined();
    fireEvent.change(mutation, { target: { value: "5" } });
    expect(router.state.location.search).toBe("?mutation=5");

    const diffRegion = await screen.findByRole("region", { name: "Diff of information.turtle.2" });
    expect(diffRegion.querySelector('[data-kind="original"]')?.textContent).toContain('"a"');
    expect(diffRegion.querySelector('[data-kind="changed"]')?.textContent).toContain('"b"');
    const memberSelect = screen.getByLabelText<HTMLSelectElement>("Member");
    expect(memberSelect.value).toBe("information.turtle.2");
    // The signature changed too, but only metadata members have a line diff.
    expect([...memberSelect.options].map((option) => option.textContent)).toEqual([
      "information.turtle (unchanged)",
      "information.turtle.2 (modified)",
    ]);

    const mutated = await screen.findByRole("list", { name: "Mutated container" });
    expect(within(mutated).getByText("Mismatch")).toBeDefined();
    expect(within(mutated).getAllByRole("img")).toHaveLength(2);
    expect(within(mutated).getByText("Mismatch: 8 differing bits")).toBeDefined();
    const source = screen.getByRole("list", { name: "Source container" });
    expect(within(source).getByText("Match")).toBeDefined();
  });

  it("keeps the chosen member in the address", async () => {
    useFetch({
      "GET /api/mutations?limit=200&offset=0": page([mutationFixture]),
      "GET /api/mutations/5/members": membersFixture,
      "GET /api/mutations/5/diff?member=information.turtle": {
        ...diffFixture,
        member: "information.turtle",
        lines: [],
      },
      "GET /api/mutations/5/hash-impact": hashImpactFixture,
    });
    const { router } = renderWithProviders(<DiffPage />, {
      path: "/diff?hash=sha512&mutation=5&member=information.turtle",
    });
    expect(await screen.findByRole("region", { name: "Diff of information.turtle" })).toBeDefined();
    fireEvent.change(screen.getByLabelText("Member"), {
      target: { value: "information.turtle.2" },
    });
    await waitFor(() => {
      expect(router.state.location.search).toBe(
        "?hash=sha512&mutation=5&member=information.turtle.2",
      );
    });
  });

  it("offers the mutations page when there are no mutations", async () => {
    useFetch({ "GET /api/mutations?limit=200&offset=0": page([]) });
    renderWithProviders(<DiffPage />, { path: "/diff" });
    expect(await screen.findByText("No mutations yet.")).toBeDefined();
    expect(screen.getByRole("link", { name: "Open mutations" }).getAttribute("href")).toBe(
      "/mutations",
    );
  });

  it("shows a visitor what the diff is for and does not ask the API for mutations", async () => {
    const mock = useFetch({ "GET /api/me": signedOutMe });
    renderWithProviders(<DiffPage />, { path: "/diff" });
    expect(
      await screen.findByRole("heading", { level: 2, name: "Sign in to compare metadata." }),
    ).toBeDefined();
    expectSignedOutState("Sign in to compare metadata.", "/diff");
    expect(screen.getByText(/choose one of your mutations/)).toBeDefined();
    expect(requested(mock)).toEqual([]);
  });

  it("shows the same state when the session expires while the page is open", async () => {
    useFetch({ "GET /api/mutations?limit=200&offset=0": signedOut });
    renderWithProviders(<DiffPage />, { path: "/diff" });
    expect(await screen.findByText("Sign in to compare metadata.")).toBeDefined();
    expectSignedOutState("Sign in to compare metadata.", "/diff");
  });

  it("maps the API's diff operations and picks a changed metadata member", () => {
    expect(toDiffLines(diffFixture.lines)).toEqual([
      { kind: "context", text: diffFixture.lines[0]?.text, originalNumber: 1, changedNumber: 1 },
      { kind: "original", text: diffFixture.lines[1]?.text, originalNumber: 2 },
      { kind: "changed", text: diffFixture.lines[2]?.text, changedNumber: 2 },
    ]);
    expect(defaultMember(membersFixture.members)).toBe("information.turtle.2");
    expect(defaultMember([])).toBeNull();
    const [primary, secondary, signature] = membersFixture.members;
    if (primary === undefined || secondary === undefined || signature === undefined) {
      throw new Error("membersFixture needs three members");
    }
    // A changed signature comes first, but the first changed metadata member is shown.
    expect(defaultMember([signature, primary, secondary])).toBe("information.turtle.2");
    // Without a changed metadata member, the first metadata member.
    expect(defaultMember([signature, primary])).toBe("information.turtle");
    // A Turtle member with another role is metadata too.
    expect(
      defaultMember([
        signature,
        { ...signature, name: "extra.turtle", role: "other", turtle: true },
      ]),
    ).toBe("extra.turtle");
    expect(defaultMember([signature])).toBeNull();
    expect(isMetadataMember(signature)).toBe(false);
    expect(isMetadataMember({ ...signature, role: "hash_file", turtle: false })).toBe(true);
  });
});
