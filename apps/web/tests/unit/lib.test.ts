import { describe, expect, it } from "vitest";
import { formatDigest, padCount } from "../../src/lib/format";
import { countDifferingBits, digestBits, isDigestOf, parseHashAlgorithm } from "../../src/lib/hash";
import { formatTimestamp } from "../../src/lib/time";

describe("padCount", () => {
  it("pads counts to two digits", () => {
    expect(padCount(0)).toBe("00");
    expect(padCount(6)).toBe("06");
    expect(padCount(28)).toBe("28");
    expect(padCount(120)).toBe("120");
  });

  it("rejects negative and fractional counts", () => {
    expect(() => padCount(-1)).toThrow(RangeError);
    expect(() => padCount(1.5)).toThrow(RangeError);
  });
});

describe("formatDigest", () => {
  it("lowercases and groups by four characters", () => {
    expect(formatDigest("ABCDEF0123456789")).toBe("abcd ef01 2345 6789");
    expect(formatDigest("abcdef")).toBe("abcd ef");
  });
});

describe("hash helpers", () => {
  it("parses only known algorithms", () => {
    expect(parseHashAlgorithm("sha256")).toBe("sha256");
    expect(parseHashAlgorithm("sha512")).toBe("sha512");
    expect(parseHashAlgorithm("md5")).toBeNull();
    expect(parseHashAlgorithm(null)).toBeNull();
  });

  it("checks digest length and alphabet", () => {
    expect(isDigestOf("a".repeat(64), "sha256")).toBe(true);
    expect(isDigestOf("a".repeat(128), "sha256")).toBe(false);
    expect(isDigestOf("a".repeat(128), "sha512")).toBe(true);
    expect(isDigestOf("g".repeat(64), "sha256")).toBe(false);
  });

  it("expands hex into bits, most significant first", () => {
    expect(digestBits("a5")).toEqual([1, 0, 1, 0, 0, 1, 0, 1]);
  });

  it("counts differing bits", () => {
    expect(countDifferingBits("00", "ff")).toBe(8);
    expect(countDifferingBits("0f", "0e")).toBe(1);
    expect(countDifferingBits("ab", "ab")).toBe(0);
    expect(() => countDifferingBits("ab", "abcd")).toThrow(RangeError);
  });
});

describe("formatTimestamp", () => {
  it("formats an instant in 24 hour UTC", () => {
    expect(formatTimestamp("2026-11-27T21:04:05+07:00")).toBe("2026-11-27 14:04:05 UTC");
  });

  it("rejects text that is not a timestamp", () => {
    expect(() => formatTimestamp("yesterday")).toThrow(RangeError);
  });
});
