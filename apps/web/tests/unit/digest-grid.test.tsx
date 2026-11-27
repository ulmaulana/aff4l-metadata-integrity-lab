import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { DigestGrid } from "../../src/components/ui/DigestGrid";

// Test fixtures, not real container digests.
const SHA256_A = "f0".repeat(32);
const SHA256_B = `0f${"f0".repeat(31)}`;
const SHA512 = "a5".repeat(64);

describe("DigestGrid", () => {
  it("draws SHA-256 as 16 by 16 dots: 7px ink for 1, 3px graphite for 0", () => {
    const { container } = render(
      <DigestGrid digest={SHA256_A} algorithm="sha256" label="Container digest" />,
    );
    const svg = screen.getByRole("img", {
      name: "Container digest: SHA-256 digest drawn as a 16 by 16 grid of bits",
    });
    expect(svg.getAttribute("viewBox")).toBe("0 0 160 160");
    const ones = container.querySelectorAll('[data-bit="1"]');
    const zeros = container.querySelectorAll('[data-bit="0"]');
    expect(ones.length).toBe(128);
    expect(zeros.length).toBe(128);
    expect(ones[0]?.getAttribute("r")).toBe("3.5");
    expect(ones[0]?.getAttribute("class")).toBe("fill-primary");
    expect(zeros[0]?.getAttribute("r")).toBe("1.5");
    expect(zeros[0]?.getAttribute("class")).toBe("fill-graphite");
  });

  it("repeats the digest as lowercase hex in groups of four", () => {
    render(
      <DigestGrid digest={SHA256_A.toUpperCase()} algorithm="sha256" label="Container digest" />,
    );
    expect(screen.getByText(`${"f0f0 ".repeat(15)}f0f0`)).toBeDefined();
  });

  it("draws SHA-512 as 16 by 32 dots", () => {
    const { container } = render(
      <DigestGrid digest={SHA512} algorithm="sha512" label="Container digest" />,
    );
    expect(screen.getByRole("img").getAttribute("viewBox")).toBe("0 0 160 320");
    expect(container.querySelectorAll("[data-bit]").length).toBe(512);
  });

  it("marks differing bits with signal dots on the second grid and states the count", () => {
    const { container } = render(
      <DigestGrid
        digest={SHA256_B}
        algorithm="sha256"
        label="Recomputed digest"
        compareWith={SHA256_A}
      />,
    );
    const differing = container.querySelectorAll('[data-bit="differs"]');
    expect(differing.length).toBe(8);
    expect(differing[0]?.querySelector("circle")?.getAttribute("class")).toBe("fill-tertiary");
    expect(differing[0]?.querySelector("circle")?.getAttribute("r")).toBe("3.5");
    expect(screen.getByText("Mismatch: 8 differing bits")).toBeDefined();
  });

  it("states a match when nothing differs", () => {
    render(
      <DigestGrid
        digest={SHA256_A}
        algorithm="sha256"
        label="Recorded digest"
        compareWith={SHA256_A}
      />,
    );
    expect(screen.getByText("Match: 0 differing bits")).toBeDefined();
  });

  it("rejects a value that is not a digest of the algorithm", () => {
    expect(() =>
      render(<DigestGrid digest={SHA512} algorithm="sha256" label="Container digest" />),
    ).toThrow(RangeError);
    expect(() =>
      render(
        <DigestGrid
          digest={SHA256_A}
          algorithm="sha256"
          label="Container digest"
          compareWith="abc"
        />,
      ),
    ).toThrow(RangeError);
  });
});
