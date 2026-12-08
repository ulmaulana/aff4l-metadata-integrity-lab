import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { Button } from "../../src/components/ui/Button";
import { EngravedDivider } from "../../src/components/ui/EngravedDivider";
import { IconButton } from "../../src/components/ui/IconButton";
import { InputField } from "../../src/components/ui/InputField";
import { SegmentedControl } from "../../src/components/ui/SegmentedControl";

describe("Button", () => {
  it("renders a primary ink button that defaults to type=button", () => {
    const onClick = vi.fn();
    render(
      <Button variant="primary" onClick={onClick}>
        Run mutation
      </Button>,
    );
    const button = screen.getByRole("button", { name: "Run mutation" });
    expect(button.getAttribute("type")).toBe("button");
    expect(button.className).toContain("bg-primary");
    expect(button.className).toContain("text-on-primary");
    fireEvent.click(button);
    expect(onClick).toHaveBeenCalledOnce();
  });

  it("renders a secondary paper button by default", () => {
    render(<Button>Export CSV</Button>);
    const button = screen.getByRole("button", { name: "Export CSV" });
    expect(button.className).toContain("bg-on-primary");
    expect(button.className).toContain("text-primary");
    expect(button.className).toContain("rounded-none");
  });

  it("can render a link with button styles", () => {
    render(
      <MemoryRouter>
        <Button asChild variant="primary">
          <a href="/runs">Open runs</a>
        </Button>
      </MemoryRouter>,
    );
    const link = screen.getByRole("link", { name: "Open runs" });
    expect(link.className).toContain("bg-primary");
    expect(link.getAttribute("href")).toBe("/runs");
  });

  it("changes on hover only while it can be pressed", () => {
    render(
      <>
        <Button variant="primary" disabled>
          Sign in
        </Button>
        <Button disabled>Export CSV</Button>
      </>,
    );
    // A disabled button keeps its ash fill under the pointer instead of looking pressable.
    for (const name of ["Sign in", "Export CSV"]) {
      const classes = screen.getByRole("button", { name }).className.split(" ");
      expect(classes.filter((value) => value.startsWith("hover:"))).toEqual([]);
      expect(classes.some((value) => value.startsWith("not-disabled:hover:"))).toBe(true);
    }
  });
});

describe("IconButton", () => {
  it("is a 36px paper square named by its label", () => {
    render(<IconButton icon="plus" label="Add container" />);
    const button = screen.getByRole("button", { name: "Add container" });
    expect(button.className).toContain("size-9");
    expect(button.className).toContain("bg-on-primary");
    const path = button.querySelector("path");
    expect(path?.getAttribute("stroke-width")).toBe("1.5");
    expect(path?.getAttribute("stroke-linecap")).toBe("square");
    expect(button.querySelector("svg")?.getAttribute("aria-hidden")).toBe("true");
  });

  it("draws a different path for each icon", () => {
    const { rerender } = render(<IconButton icon="plus" label="Icon" />);
    const plus = screen.getByRole("button").querySelector("path")?.getAttribute("d");
    rerender(<IconButton icon="arrow-right" label="Icon" />);
    const arrow = screen.getByRole("button").querySelector("path")?.getAttribute("d");
    expect(plus).not.toBe(arrow);
  });
});

function HashControl({ onChange }: { onChange: (value: "sha256" | "sha512") => void }) {
  const [value, setValue] = useState<"sha256" | "sha512">("sha256");
  return (
    <SegmentedControl
      label="Hash algorithm"
      options={[
        { value: "sha256", label: "SHA-256" },
        { value: "sha512", label: "SHA-512" },
      ]}
      value={value}
      onValueChange={(next) => {
        setValue(next);
        onChange(next);
      }}
    />
  );
}

describe("SegmentedControl", () => {
  it("is a named group of native radios with the active segment checked", () => {
    render(<HashControl onChange={vi.fn()} />);
    expect(screen.getByRole("radiogroup", { name: "Hash algorithm" })).toBeDefined();
    const sha256 = screen.getByRole<HTMLInputElement>("radio", { name: "SHA-256" });
    const sha512 = screen.getByRole<HTMLInputElement>("radio", { name: "SHA-512" });
    expect(sha256.checked).toBe(true);
    expect(sha512.checked).toBe(false);
    expect(sha256.name).toBe(sha512.name);
    const segment = sha256.closest("label");
    expect(segment?.className).toContain("has-checked:bg-primary");
    expect(segment?.className).toContain("has-checked:text-on-primary");
    expect(segment?.className).toContain("rounded-none");
  });

  it("selects a segment on click", () => {
    const onChange = vi.fn();
    render(<HashControl onChange={onChange} />);
    fireEvent.click(screen.getByRole("radio", { name: "SHA-512" }));
    expect(onChange).toHaveBeenCalledWith("sha512");
    expect(screen.getByRole<HTMLInputElement>("radio", { name: "SHA-512" }).checked).toBe(true);
    expect(screen.getByRole<HTMLInputElement>("radio", { name: "SHA-256" }).checked).toBe(false);
  });

  it("shows its label above the segments in label gray and is named by it", () => {
    render(
      <SegmentedControl
        label="Signature form"
        labelVisible
        options={[
          { value: "cms", label: "Detached CMS" },
          { value: "raw", label: "Raw signature" },
        ]}
        value="cms"
        onValueChange={vi.fn()}
      />,
    );
    const group = screen.getByRole("radiogroup", { name: "Signature form" });
    const label = screen.getByText("Signature form");
    expect(group.getAttribute("aria-labelledby")).toBe(label.id);
    expect(group.hasAttribute("aria-label")).toBe(false);
    expect(label.className).toContain("text-secondary");
    expect(label.compareDocumentPosition(group) & Node.DOCUMENT_POSITION_FOLLOWING).toBe(
      Node.DOCUMENT_POSITION_FOLLOWING,
    );
  });
});

describe("InputField", () => {
  it("labels the input and links hint and error", () => {
    render(
      <InputField
        label="Target field"
        hint="A predicate in information.turtle"
        error="Enter a value"
      />,
    );
    const input = screen.getByLabelText("Target field");
    expect(input.getAttribute("aria-invalid")).toBe("true");
    const describedBy = input.getAttribute("aria-describedby") ?? "";
    const descriptions = describedBy
      .split(" ")
      .map((id) => document.getElementById(id)?.textContent);
    expect(descriptions).toEqual(["A predicate in information.turtle", "Enter a value"]);
    expect(input.className).toContain("type-code-md");
    expect(input.className).toContain("bg-on-primary");
  });

  it("has no description and is valid without hint or error", () => {
    render(<InputField label="New value" />);
    const input = screen.getByLabelText("New value");
    expect(input.hasAttribute("aria-describedby")).toBe(false);
    expect(input.hasAttribute("aria-invalid")).toBe(false);
  });
});

describe("EngravedDivider", () => {
  it("draws a dark hairline above a light hairline and is decorative", () => {
    render(<EngravedDivider />);
    const divider = screen.getByTestId("engraved-divider");
    expect(divider.getAttribute("aria-hidden")).toBe("true");
    expect(divider.className).toContain("border-t-hairline-dark");
    expect(divider.className).toContain("border-b-hairline-light");
  });

  it("draws a dark hairline to the left of a light one when vertical", () => {
    render(<EngravedDivider orientation="vertical" />);
    const divider = screen.getByTestId("engraved-divider");
    expect(divider.className).toContain("border-l-hairline-dark");
    expect(divider.className).toContain("border-r-hairline-light");
    expect(divider.className).not.toContain("border-t-hairline-dark");
  });
});
