import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";
import type { MatrixCellOut } from "../../src/api/types";
import {
  CoverageMatrix,
  type CoverageMatrixData,
} from "../../src/components/coverage/CoverageMatrix";

// Fixture matrix in the shape of the API's MatrixOut, not research results.
// The summaries are written as the API would send them; the component must
// render them as given and never recompute them.
function cell(overrides: Partial<MatrixCellOut> & Pick<MatrixCellOut, "mutation" | "verifier">) {
  return {
    run_id: null,
    result: null,
    baseline_verdict: null,
    manual: false,
    capability_confirmed: true,
    finished_at: null,
    ...overrides,
  } satisfies MatrixCellOut;
}

const matrix: CoverageMatrixData = {
  rows: ["M1", "M3", "M7", "M12"],
  columns: [
    { key: "reference", display_name: "reference verifier" },
    { key: "gemino", display_name: "Gemino" },
  ],
  cells: [
    cell({ mutation: "M1", verifier: "reference", run_id: 11, result: "detected" }),
    cell({ mutation: "M3", verifier: "reference", run_id: 12, result: "missed" }),
    cell({ mutation: "M7", verifier: "reference", run_id: 13, result: "not_supported" }),
    cell({ mutation: "M12", verifier: "reference", run_id: 14, baseline_verdict: "valid" }),
    cell({
      mutation: "M1",
      verifier: "gemino",
      run_id: 21,
      result: "detected",
      manual: true,
    }),
    cell({
      mutation: "M3",
      verifier: "gemino",
      run_id: 22,
      result: "error",
      capability_confirmed: false,
    }),
    cell({ mutation: "M12", verifier: "gemino", run_id: 24, baseline_verdict: "invalid" }),
  ],
  column_summaries: [
    {
      verifier: "reference",
      baseline_verdict: "valid",
      counts: true,
      detected: 7,
      missed: 2,
      errors: 0,
      not_supported: 2,
      supported: 9,
    },
    {
      verifier: "gemino",
      baseline_verdict: "invalid",
      counts: false,
      detected: 1,
      missed: 0,
      errors: 1,
      not_supported: 0,
      supported: 2,
    },
  ],
  row_summaries: [
    { mutation: "M1", detected: 1, supported: 1 },
    { mutation: "M3", detected: 0, supported: 1 },
    { mutation: "M7", detected: 0, supported: 0 },
  ],
  detected_total: 7,
  supported_total: 9,
};

const verifiers = [
  { key: "reference", version: "0.1.0" },
  { key: "gemino", version: "2.11.0" },
];

const mutationTitles = {
  M1: "Edit a value in primary metadata",
  M3: "Edit a value in secondary metadata",
  M7: "Remove the signature file",
  M12: "No change (baseline)",
} as const;

function renderMatrix(withLinks = true) {
  return render(
    <MemoryRouter>
      <CoverageMatrix
        caption="Coverage matrix, SHA-256, detached CMS"
        matrix={matrix}
        verifiers={verifiers}
        mutationTitles={mutationTitles}
        {...(withLinks ? { runHref: (runId: number) => `/runs/${String(runId)}` } : {})}
      />
    </MemoryRouter>,
  );
}

describe("CoverageMatrix", () => {
  it("names each cell by mutation, verifier with version and result, without text in the cell", () => {
    renderMatrix();
    const cellLink = screen.getByRole("link", { name: "M3 × reference verifier 0.1.0: Missed" });
    expect(cellLink.getAttribute("href")).toBe("/runs/12");
    expect(cellLink.textContent).toBe("");
    expect(cellLink.querySelector("svg")?.getAttribute("class")).toContain("size-7");
  });

  it("renders cells without a run route as images with the same names", () => {
    renderMatrix(false);
    expect(screen.queryAllByRole("link")).toHaveLength(0);
    expect(
      screen.getByRole("img", { name: "M1 × reference verifier 0.1.0: Detected" }),
    ).toBeDefined();
  });

  it("adds manually recorded and capability unconfirmed to names and draws a flag", () => {
    renderMatrix();
    const manual = screen.getByRole("link", {
      name: /^M1 × Gemino 2\.11\.0: Detected, manually recorded/,
    });
    expect(manual.querySelector('[data-flag="manual"]')).not.toBeNull();
    const unconfirmed = screen.getByRole("link", {
      name: /^M3 × Gemino 2\.11\.0: Error, capability unconfirmed/,
    });
    expect(unconfirmed.querySelector('[data-flag="unconfirmed"]')).not.toBeNull();
  });

  it("marks every cell of a verifier whose baseline is not Valid as not counted", () => {
    renderMatrix();
    const cellLink = screen.getByRole("link", {
      name: "M3 × Gemino 2.11.0: Error, capability unconfirmed, not counted (Baseline Invalid)",
    });
    expect(cellLink.querySelector('[data-flag="not-counted"]')).not.toBeNull();
    const counted = screen.getByRole("link", { name: "M3 × reference verifier 0.1.0: Missed" });
    expect(counted.querySelector('[data-flag="not-counted"]')).toBeNull();
    const header = screen.getByRole("columnheader", { name: /Gemino/ });
    expect(header.textContent).toContain("Not counted: Baseline Invalid");
  });

  it("shows the baseline row M12 with verdicts", () => {
    renderMatrix();
    expect(
      screen.getByRole("link", { name: "M12 × reference verifier 0.1.0: Valid" }),
    ).toBeDefined();
    expect(screen.getByRole("link", { name: "M12 × Gemino 2.11.0: Invalid" })).toBeDefined();
  });

  it("names cells without a result", () => {
    renderMatrix();
    expect(
      screen.getByRole("img", {
        name: "M7 × Gemino 2.11.0: No result yet, not counted (Baseline Invalid)",
      }),
    ).toBeDefined();
  });

  it("renders the server's summaries as given", () => {
    renderMatrix();
    const coverageRow = screen.getByRole("rowheader", { name: /^Coverage/ }).closest("tr");
    const fractions = within(coverageRow as HTMLElement)
      .getAllByRole("cell")
      .map((tableCell) => tableCell.textContent);
    expect(fractions).toEqual(["7 / 9", "Not countedBaseline Invalid", ""]);

    const m3Row = screen.getByRole("rowheader", { name: /^M3/ }).closest("tr");
    const m3Cells = within(m3Row as HTMLElement).getAllByRole("cell");
    expect(m3Cells.at(-1)?.textContent).toBe("0 / 1");
    const baselineRow = screen.getByRole("rowheader", { name: /^M12/ }).closest("tr");
    expect(
      within(baselineRow as HTMLElement)
        .getAllByRole("cell")
        .at(-1)?.textContent,
    ).toBe("Not counted");

    const totalRow = screen.getByRole("rowheader", { name: "Total" }).closest("tr");
    expect(totalRow?.textContent).toContain("7 / 9");
    expect(totalRow?.textContent).toContain("across 1 counted verifier");
  });

  it("has row and column headers and a legend that pairs each mark with its word", () => {
    renderMatrix();
    const table = screen.getByRole("table", { name: "Coverage matrix, SHA-256, detached CMS" });
    expect(
      within(table)
        .getAllByRole("columnheader")
        .map((header) => header.textContent),
    ).toEqual([
      "Mutation",
      "reference verifier0.1.0",
      "Gemino2.11.0Not counted: Baseline Invalid",
      "detected / supported",
    ]);
    expect(within(table).getByRole("rowheader", { name: /^M1(?!\d)/ }).textContent).toContain(
      "Edit a value in primary metadata",
    );
    const results = screen.getByRole("list", { name: "Results" });
    expect(
      within(results)
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual(["Detected", "Missed", "Error", "Not supported"]);
    const verdicts = screen.getByRole("list", { name: "Baseline verdicts (M12)" });
    expect(
      within(verdicts)
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual(["Validbaseline", "Invalidbaseline", "Errorbaseline"]);
    const flags = screen.getByRole("list", { name: "Cell flags" });
    expect(
      within(flags)
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual([
      "Manually recorded",
      "Imported from a manifest",
      "Capability unconfirmed",
      "Not counted: the baseline is not Valid",
    ]);
  });

  it("pairs every dark hairline with a light one below it", () => {
    renderMatrix();
    const table = screen.getByRole("table");
    expect(table.className).toContain("border-b-hairline-light");
    for (const footerCell of table.querySelectorAll("tfoot td, tfoot th")) {
      expect(footerCell.className).toContain("border-t-hairline-light");
    }
  });
});
