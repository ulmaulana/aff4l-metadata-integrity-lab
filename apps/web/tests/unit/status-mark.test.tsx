import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { StatusMark } from "../../src/components/ui/StatusMark";
import { BASELINE_VERDICTS, RUN_PROGRESSES, RUN_RESULTS } from "../../src/lib/status";

const GEOMETRY = ["cx", "cy", "r", "x", "y", "width", "height", "d", "stroke-width"] as const;

/** The marks' geometry only: element, position, size, stroke width and path data, no colors. */
function geometryOf(container: HTMLElement): string {
  const svg = container.querySelector("svg");
  if (svg === null) throw new Error("no svg");
  return [...svg.children]
    .map((node) => {
      const attributes = GEOMETRY.filter((name) => node.hasAttribute(name)).map(
        (name) => `${name}=${node.getAttribute(name) ?? ""}`,
      );
      return `${node.tagName}(${attributes.join(",")})`;
    })
    .join("|");
}

function classesOf(container: HTMLElement): string {
  const svg = container.querySelector("svg");
  if (svg === null) throw new Error("no svg");
  return [...svg.children].map((node) => node.getAttribute("class") ?? "").join("|");
}

describe("StatusMark", () => {
  it.each([
    ["detected", "Detected"],
    ["missed", "Missed"],
    ["error", "Error"],
    ["not_supported", "Not supported"],
  ] as const)("pairs %s with its word", (result, word) => {
    render(<StatusMark result={result} />);
    expect(screen.getByText(word)).toBeDefined();
  });

  it("gives every result and baseline verdict a different geometry, not only a different color", () => {
    const shapes = new Map<string, string>();
    for (const result of RUN_RESULTS) {
      const { container, unmount } = render(<StatusMark result={result} />);
      shapes.set(result, geometryOf(container));
      unmount();
    }
    for (const verdict of BASELINE_VERDICTS) {
      const { container, unmount } = render(<StatusMark baseline={verdict} />);
      shapes.set(`baseline-${verdict}`, geometryOf(container));
      unmount();
    }
    for (const progress of RUN_PROGRESSES) {
      const { container, unmount } = render(<StatusMark progress={progress} />);
      shapes.set(progress, geometryOf(container));
      unmount();
    }
    // Baseline Error deliberately reuses the Error mark; every other mark is unique.
    expect(shapes.get("baseline-error")).toBe(shapes.get("error"));
    shapes.delete("baseline-error");
    expect(new Set(shapes.values()).size).toBe(shapes.size);
  });

  it("uses the signal color only for Missed and Invalid", () => {
    const signal: string[] = [];
    for (const result of RUN_RESULTS) {
      const { container, unmount } = render(<StatusMark result={result} />);
      if (container.innerHTML.includes("fill-tertiary")) signal.push(result);
      unmount();
    }
    for (const verdict of BASELINE_VERDICTS) {
      const { container, unmount } = render(<StatusMark baseline={verdict} />);
      if (container.innerHTML.includes("fill-tertiary")) signal.push(`baseline-${verdict}`);
      unmount();
    }
    for (const progress of RUN_PROGRESSES) {
      const { container, unmount } = render(<StatusMark progress={progress} />);
      if (container.innerHTML.includes("tertiary")) signal.push(progress);
      unmount();
    }
    expect(signal).toEqual(["missed", "baseline-invalid"]);
  });

  it("draws Missed as a signal dot with an ink centre and Error with a diagonal bar", () => {
    const missed = render(<StatusMark result="missed" />);
    expect(geometryOf(missed.container)).toBe("circle(cx=10,cy=10,r=10)|circle(cx=10,cy=10,r=4)");
    expect(classesOf(missed.container)).toBe(
      "transition-colors fill-tertiary|transition-colors fill-primary",
    );
    missed.unmount();
    const error = render(<StatusMark result="error" />);
    expect(error.container.querySelector("path")?.getAttribute("d")).toBe("M5 15L15 5");
  });

  it("draws a queued run as an empty dotted ring and a running one with a half-filled centre", () => {
    render(
      <>
        <StatusMark progress="queued" />
        <StatusMark progress="running" />
      </>,
    );
    expect(screen.getByText("Queued")).toBeDefined();
    expect(screen.getByText("Running")).toBeDefined();
    const [queued, running] = [...document.querySelectorAll("svg")];
    expect(queued?.getAttribute("data-status")).toBe("queued");
    expect(queued?.children).toHaveLength(1);
    expect(queued?.querySelector("circle")?.getAttribute("stroke-dasharray")).toBe("0 2");
    expect(queued?.querySelector("circle")?.getAttribute("class")).toContain("stroke-graphite");
    expect(running?.getAttribute("data-status")).toBe("running");
    expect(running?.querySelector("circle")?.getAttribute("class")).toContain("stroke-primary");
    expect(running?.querySelector("path")?.getAttribute("d")).toBe(
      "M10 5.5A4.5 4.5 0 0 0 10 14.5Z",
    );
  });

  it("renders the baseline verdict words", () => {
    render(
      <>
        <StatusMark baseline="valid" />
        <StatusMark baseline="invalid" />
        <StatusMark baseline="error" />
      </>,
    );
    expect(screen.getByText("Valid")).toBeDefined();
    expect(screen.getByText("Invalid")).toBeDefined();
    expect(screen.getByText("Error")).toBeDefined();
  });

  it("names the mark itself in accessible mode and hides it in none mode", () => {
    const { container, rerender } = render(<StatusMark result="missed" labelMode="accessible" />);
    expect(screen.getByRole("img", { name: "Missed" })).toBeDefined();
    expect(screen.queryByText("Missed")).toBeNull();
    rerender(<StatusMark result="missed" labelMode="none" />);
    expect(screen.queryByRole("img")).toBeNull();
    expect(container.querySelector("svg")?.getAttribute("aria-hidden")).toBe("true");
  });

  it.each([
    ["sm", "size-3.5"],
    ["md", "size-5"],
    ["lg", "size-7"],
  ] as const)("size %s is %s", (size, className) => {
    const { container } = render(<StatusMark result="detected" size={size} />);
    expect(container.querySelector("svg")?.getAttribute("class")).toContain(className);
  });
});
