import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { useState } from "react";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { CodeViewer, splitLines } from "../../src/components/ui/CodeViewer";
import { DataTable, dataTableColumnHelper } from "../../src/components/ui/DataTable";
import { DiffView } from "../../src/components/ui/DiffView";
import { DigestValue, DisplayNumeral, DisplayRow } from "../../src/components/ui/DisplayRow";
import { RunStrip } from "../../src/components/ui/RunStrip";
import { TonalNumeralStack } from "../../src/components/ui/TonalNumeralStack";

interface MemberRow {
  name: string;
  role: string;
  size: string;
}

// Fixture rows for the table component, not data from a real container.
const members: MemberRow[] = [
  { name: "information.turtle", role: "primary metadata", size: "4.2 KB" },
  { name: "information.turtle.hashes", role: "hash file", size: "0.3 KB" },
];

/** Returns the item at index, failing the test when there is none. */
function at<T>(items: readonly T[], index: number): T {
  const item = items[index];
  if (item === undefined) throw new Error(`no item at index ${String(index)}`);
  return item;
}

const column = dataTableColumnHelper<MemberRow>();
const memberColumns = column.columns([
  column.accessor("name", { header: "Member", meta: { mono: true } }),
  column.accessor("role", { header: "Role" }),
  column.accessor("size", { header: "Size", meta: { align: "end" } }),
]);

describe("DataTable", () => {
  it("renders a captioned table with 44px rows and right-aligned numerals", () => {
    render(
      <DataTable
        caption="Members"
        columns={memberColumns}
        data={members}
        getRowId={(row) => row.name}
      />,
    );
    const table = screen.getByRole("table", { name: "Members" });
    const headers = within(table)
      .getAllByRole("columnheader")
      .map((cell) => cell.textContent);
    expect(headers).toEqual(["Member", "Role", "Size"]);
    const rows = within(table).getAllByRole("row");
    expect(rows).toHaveLength(3);
    expect(rows[1]?.className).toContain("h-11");
    const sizeCell = within(at(rows, 1)).getByText("4.2 KB");
    expect(sizeCell.className).toContain("text-right");
    expect(within(at(rows, 1)).getByText("information.turtle").className).toContain("type-code-sm");
    expect(screen.getByRole("region", { name: "Members" })).toBeDefined();
  });

  it("adds a detail row only while a row is expanded, and removes it after the collapse", () => {
    vi.useFakeTimers();
    try {
      render(
        <DataTable
          caption="Members"
          columns={memberColumns}
          data={members}
          getRowId={(row) => row.name}
          getRowLabel={(row) => row.name}
          renderExpandedRow={(row) => <p>Detail of {row.name}</p>}
        />,
      );
      const table = screen.getByRole("table", { name: "Members" });
      expect(within(table).getAllByRole("row")).toHaveLength(3);
      const toggle = screen.getByRole("button", { name: "Details for information.turtle" });
      expect(toggle.getAttribute("aria-expanded")).toBe("false");
      expect(toggle.hasAttribute("aria-controls")).toBe(false);
      expect(screen.queryByText("Detail of information.turtle")).toBeNull();

      fireEvent.click(toggle);
      expect(within(table).getAllByRole("row")).toHaveLength(4);
      expect(toggle.getAttribute("aria-expanded")).toBe("true");
      const detail = document.getElementById(toggle.getAttribute("aria-controls") ?? "");
      expect(detail?.textContent).toBe("Detail of information.turtle");
      expect(detail?.hasAttribute("inert")).toBe(false);
      expect(detail?.getAttribute("data-state")).toBe("open");
      expect(detail?.className).toContain("duration-240");
      expect(detail?.className).toContain("ease-expand");
      expect(detail?.className).toContain("starting:grid-rows-[0fr]");

      fireEvent.click(toggle);
      expect(toggle.getAttribute("aria-expanded")).toBe("false");
      expect(detail?.getAttribute("data-state")).toBe("closing");
      expect(detail?.hasAttribute("inert")).toBe(true);
      expect(detail?.className).toContain("duration-160");
      expect(detail?.className).toContain("ease-collapse");

      act(() => {
        vi.advanceTimersByTime(160);
      });
      expect(within(table).getAllByRole("row")).toHaveLength(3);
      expect(screen.queryByText("Detail of information.turtle")).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it("reopens a row that is still closing", () => {
    vi.useFakeTimers();
    try {
      render(
        <DataTable
          caption="Members"
          columns={memberColumns}
          data={members}
          getRowId={(row) => row.name}
          getRowLabel={(row) => row.name}
          renderExpandedRow={(row) => <p>Detail of {row.name}</p>}
        />,
      );
      const toggle = screen.getByRole("button", { name: "Details for information.turtle" });
      fireEvent.click(toggle);
      fireEvent.click(toggle);
      fireEvent.click(toggle);
      act(() => {
        vi.advanceTimersByTime(500);
      });
      expect(toggle.getAttribute("aria-expanded")).toBe("true");
      expect(screen.getByText("Detail of information.turtle")).toBeDefined();
    } finally {
      vi.useRealTimers();
    }
  });

  it("lets the page control the open rows and move the focus to one of them", () => {
    const scrollIntoView = vi.fn();
    Object.defineProperty(Element.prototype, "scrollIntoView", {
      configurable: true,
      value: scrollIntoView,
    });
    const changes: string[][] = [];
    function Controlled() {
      const [open, setOpen] = useState<ReadonlySet<string>>(
        () => new Set(["information.turtle.hashes"]),
      );
      return (
        <DataTable
          caption="Members"
          columns={memberColumns}
          data={members}
          getRowId={(row) => row.name}
          getRowLabel={(row) => row.name}
          renderExpandedRow={(row) => <p>Detail of {row.name}</p>}
          expandedRowIds={open}
          onExpandedChange={(next) => {
            changes.push([...next]);
            setOpen(next);
          }}
          focusRowId="information.turtle.hashes"
        />
      );
    }
    try {
      render(<Controlled />);
      const hashes = screen.getByRole("button", {
        name: "Details for information.turtle.hashes",
      });
      expect(hashes.getAttribute("aria-expanded")).toBe("true");
      expect(screen.getByText("Detail of information.turtle.hashes")).toBeDefined();
      expect(document.activeElement).toBe(hashes);
      expect(scrollIntoView).toHaveBeenCalledWith({ block: "start" });

      const turtle = screen.getByRole("button", { name: "Details for information.turtle" });
      fireEvent.click(turtle);
      expect(changes).toEqual([["information.turtle.hashes", "information.turtle"]]);
      expect(turtle.getAttribute("aria-expanded")).toBe("true");
      // The focus stays where the user is; it moves only when focusRowId changes.
      expect(scrollIntoView).toHaveBeenCalledTimes(1);
    } finally {
      Reflect.deleteProperty(Element.prototype, "scrollIntoView");
    }
  });

  it("closes the last dark hairline with a light one", () => {
    render(
      <DataTable
        caption="Members"
        columns={memberColumns}
        data={members}
        getRowId={(row) => row.name}
      />,
    );
    expect(screen.getByRole("table").className).toContain("border-b-hairline-light");
  });
});
describe("DisplayRow", () => {
  it("shows label, name, value and unit", () => {
    render(
      <DisplayRow
        label="Run"
        name="M3 on reference verifier"
        value={<DisplayNumeral>412</DisplayNumeral>}
        unit="ms"
      />,
    );
    expect(screen.getByText("Run").className).toContain("text-secondary");
    expect(screen.getByText("M3 on reference verifier")).toBeDefined();
    expect(screen.getByText("412").className).toContain("type-display-md");
    expect(screen.getByText("ms").className).toContain("type-label-sm");
    expect(screen.getByText("Run").closest("div")?.parentElement?.className).toContain(
      "min-h-row-display",
    );
  });

  it("sets digests in Martian Mono groups of four", () => {
    render(<DigestValue hex="ABCDEF01" />);
    const digest = screen.getByText("abcd ef01");
    expect(digest.tagName).toBe("CODE");
    expect(digest.className).toContain("type-hash-lg");
  });
});

describe("RunStrip", () => {
  const runs = [
    {
      id: "b",
      result: "missed",
      finishedAt: "2026-11-27T10:00:02Z",
      description: "M2 on verifier B",
    },
    {
      id: "a",
      result: "detected",
      finishedAt: "2026-11-27T10:00:01Z",
      description: "M1 on verifier A",
      to: "/runs/a",
    },
    {
      id: "c",
      result: "not_supported",
      finishedAt: "2026-11-27T10:00:03Z",
      description: "M3 on verifier C",
    },
  ] as const;

  it("lists runs in time order with names that include the result word and time", () => {
    render(
      <MemoryRouter>
        <RunStrip label="Runs in time order" runs={runs} />
      </MemoryRouter>,
    );
    const items = within(screen.getByRole("list", { name: "Runs in time order" })).getAllByRole(
      "listitem",
    );
    expect(items).toHaveLength(3);
    expect(within(at(items, 0)).getByRole("link").getAttribute("aria-label")).toBe(
      "M1 on verifier A: Detected, 2026-11-27 10:00:01 UTC",
    );
    expect(within(at(items, 1)).getByRole("img").getAttribute("aria-label")).toBe(
      "M2 on verifier B: Missed, 2026-11-27 10:00:02 UTC",
    );
    expect(
      items[2]?.querySelector('[data-status="not_supported"]')?.getAttribute("class"),
    ).toContain("size-3.5");
  });

  it("draws a dotted ash baseline and a legend of the results present", () => {
    const { container } = render(
      <MemoryRouter>
        <RunStrip label="Runs in time order" runs={runs} />
      </MemoryRouter>,
    );
    const line = container.querySelector("line");
    expect(line?.getAttribute("stroke-dasharray")).toBe("0 6");
    expect(line?.getAttribute("stroke-linecap")).toBe("round");
    expect(line?.getAttribute("class")).toBe("stroke-ash");
    const legend = screen.getByRole("list", { name: "Legend" });
    expect(
      within(legend)
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual(["Detected", "Missed", "Not supported"]);
  });

  it("draws baseline runs with their verdict marks in time order with the other runs", () => {
    const mixed = [
      ...runs,
      {
        id: "v",
        baseline: "valid",
        finishedAt: "2026-11-27T10:00:00Z",
        description: "M12 on verifier A",
      },
      {
        id: "i",
        baseline: "invalid",
        finishedAt: "2026-11-27T10:00:04Z",
        description: "M12 on verifier B",
      },
      {
        id: "e",
        baseline: "error",
        finishedAt: "2026-11-27T10:00:05Z",
        description: "M12 on verifier C",
      },
    ] as const;
    render(
      <MemoryRouter>
        <RunStrip label="Runs in time order" runs={mixed} />
      </MemoryRouter>,
    );
    const items = within(screen.getByRole("list", { name: "Runs in time order" })).getAllByRole(
      "listitem",
    );
    expect(
      items.map((item) => item.querySelector("[data-status]")?.getAttribute("data-status")),
    ).toEqual([
      "baseline-valid",
      "detected",
      "missed",
      "not_supported",
      "baseline-invalid",
      "baseline-error",
    ]);
    expect(within(at(items, 0)).getByRole("img").getAttribute("aria-label")).toBe(
      "M12 on verifier A: Valid (baseline verdict), 2026-11-27 10:00:00 UTC",
    );
    expect(within(at(items, 4)).getByRole("img").getAttribute("aria-label")).toBe(
      "M12 on verifier B: Invalid (baseline verdict), 2026-11-27 10:00:04 UTC",
    );
    // Each mark keeps the 14px size; the shapes differ, not only the color.
    for (const item of items) {
      expect(item.querySelector("[data-status]")?.getAttribute("class")).toContain("size-3.5");
    }
    const legend = screen.getByRole("list", { name: "Legend" });
    expect(
      within(legend)
        .getAllByRole("listitem")
        .map((item) => item.querySelector("[data-status]")?.getAttribute("data-status")),
    ).toEqual([
      "detected",
      "missed",
      "not_supported",
      "baseline-valid",
      "baseline-invalid",
      "baseline-error",
    ]);
    expect(
      within(legend)
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual(["Detected", "Missed", "Not supported", "Valid", "Invalid", "Error"]);
  });

  it("lists Error once in the legend when a result and a baseline verdict are both Error", () => {
    render(
      <MemoryRouter>
        <RunStrip
          label="Runs in time order"
          runs={[
            { id: "r", result: "error", finishedAt: "2026-11-27T10:00:01Z", description: "M1" },
            { id: "b", baseline: "error", finishedAt: "2026-11-27T10:00:02Z", description: "M12" },
          ]}
        />
      </MemoryRouter>,
    );
    const legend = screen.getByRole("list", { name: "Legend" });
    expect(
      within(legend)
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual(["Error"]);
  });
});

describe("TonalNumeralStack", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("stacks outlined graphite, solid graphite and solid ink counts padded to two digits", () => {
    render(
      <TonalNumeralStack
        label="Coverage of the reference verifier"
        context={{ value: 11, unit: "mutations" }}
        middle={{ value: 9, unit: "supported" }}
        verdict={{ value: 6, unit: "detected" }}
      />,
    );
    const group = screen.getByRole("group", { name: "Coverage of the reference verifier" });
    expect(group.querySelector("dl")).toBe(screen.getByText("mutations").closest("dl"));
    expect(screen.getByText("mutations").closest("dl")?.hasAttribute("aria-label")).toBe(false);
    expect(screen.getByText("mutations").tagName).toBe("DT");
    expect(screen.getByText("11").tagName).toBe("DD");
    expect(screen.getByText("11").className).toContain(
      "[-webkit-text-stroke:2px_var(--color-graphite)]",
    );
    expect(screen.getByText("09").className).toContain("text-graphite");
    expect(screen.getByText("06").className).toContain("text-primary");
    expect(screen.getByText("06").className).toContain("lg:type-display-xl");
  });

  it("reports a second stack on the same screen in development", () => {
    const error = vi.spyOn(console, "error").mockImplementation(() => undefined);
    const props = {
      label: "Stack",
      context: { value: 1, unit: "a" },
      middle: { value: 1, unit: "b" },
      verdict: { value: 1, unit: "c" },
    };
    render(
      <>
        <TonalNumeralStack {...props} />
        <TonalNumeralStack {...props} />
      </>,
    );
    expect(error).toHaveBeenCalledWith(
      "DESIGN.md allows at most one tonal numeral stack per screen.",
    );
  });
});

describe("CodeViewer", () => {
  it("shows Martian Mono lines with gray line numbers hidden from assistive technology", () => {
    const { container } = render(
      <CodeViewer title="information.turtle" code={"@prefix aff4: <x> .\n\n<a> <b> <c> .\n"} />,
    );
    expect(screen.getByRole("region", { name: "information.turtle source" })).toBeDefined();
    const numbers = [...container.querySelectorAll('code > [aria-hidden="true"]')].map(
      (node) => node.textContent,
    );
    expect(numbers).toEqual(["1", "2", "3"]);
    expect(container.querySelector("pre")?.className).toContain("type-code-md");
    expect(container.querySelector('code > [aria-hidden="true"]')?.className).toContain(
      "text-secondary",
    );
  });

  it("says when a member is empty", () => {
    render(<CodeViewer title="information.turtle.2" code="" />);
    expect(screen.getByText("This member is empty.")).toBeDefined();
  });

  it("splits CRLF and LF text without an extra final line", () => {
    expect(splitLines("a\r\nb\n")).toEqual(["a", "b"]);
    expect(splitLines("a")).toEqual(["a"]);
  });
});

describe("DiffView", () => {
  it("puts original lines on paper and changed lines on signal with ink text and a word", () => {
    const { container } = render(
      <DiffView
        title="information.turtle"
        lines={[
          { kind: "context", text: "@prefix aff4: <x> .", originalNumber: 1, changedNumber: 1 },
          { kind: "original", text: 'aff4:name "a" .', originalNumber: 2 },
          { kind: "changed", text: 'aff4:name "b" .', changedNumber: 2 },
        ]}
      />,
    );
    const original = container.querySelector('[data-kind="original"]');
    const changed = container.querySelector('[data-kind="changed"]');
    expect(original?.className).toContain("bg-on-primary");
    expect(changed?.className).toContain("bg-tertiary");
    expect(container.querySelector(".text-tertiary")).toBeNull();
    // Label gray on signal is below 4.5:1, so the changed line's numbers are ink.
    const changedGutter = changed?.querySelectorAll('[aria-hidden="true"]');
    expect(changedGutter?.[1]?.className).toContain("text-primary");
    expect(changed?.querySelector(".text-secondary")).toBeNull();
    expect(original?.querySelector('[aria-hidden="true"]')?.className).toContain("text-secondary");
    expect(original?.textContent).toContain("Original line:");
    expect(changed?.textContent).toContain("Changed line:");
    expect(screen.getByText("1 original, 1 changed")).toBeDefined();
    expect(screen.getByRole("region", { name: "Diff of information.turtle" })).toBeDefined();
  });
});
