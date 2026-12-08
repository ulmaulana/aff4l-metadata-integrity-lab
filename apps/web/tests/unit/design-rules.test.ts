import { describe, expect, it } from "vitest";

/**
 * Static checks of the DESIGN.md rules over the web sources: tokens only, signal
 * reserved for Missed / Mismatch / Invalid and never a text color, flat, square.
 */
const rawSources = import.meta.glob<string>("../../src/**/*.{ts,tsx,css}", {
  query: "?raw",
  import: "default",
  eager: true,
});

const GENERATED_THEME = "../../src/styles/theme.generated.css";

/** Removes block and line comments so prose about the rules does not trip them. */
function stripComments(text: string): string {
  return text.replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:"'])\/\/.*$/gm, "$1");
}

const sources = Object.fromEntries(
  Object.entries(rawSources).map(([path, text]) => [path, stripComments(text)]),
);

function filesMatching(pattern: RegExp, files: Record<string, string> = sources): string[] {
  return Object.entries(files)
    .filter(([, text]) => pattern.test(text))
    .map(([path]) => path)
    .sort();
}

const handWritten = Object.fromEntries(
  Object.entries(sources).filter(([path]) => path !== GENERATED_THEME),
);
const components = Object.fromEntries(
  Object.entries(sources).filter(([path]) => /\.tsx?$/.test(path)),
);

describe("DESIGN.md rules in the web sources", () => {
  it("found the sources", () => {
    expect(Object.keys(sources).length).toBeGreaterThan(20);
    expect(rawSources[GENERATED_THEME]).toMatch(
      /^\/\*\n \* GENERATED FILE\. DO NOT EDIT BY HAND\./,
    );
    expect(sources["../../src/styles/index.css"]).toContain('@import "./theme.generated.css";');
  });

  it("never uses the signal color for text", () => {
    expect(filesMatching(/\btext-tertiary\b/)).toEqual([]);
  });

  it("uses the signal color only where it means Missed, Mismatch or Invalid", () => {
    expect(filesMatching(/\b(?:bg|fill|stroke|border|outline)-tertiary\b/, components)).toEqual([
      "../../src/components/containers/CheckList.tsx",
      "../../src/components/containers/HashImpactList.tsx",
      "../../src/components/ui/DiffView.tsx",
      "../../src/components/ui/DigestGrid.tsx",
      "../../src/components/ui/StatusMark.tsx",
    ]);
  });

  it("has no hard-coded colors outside the generated theme", () => {
    expect(filesMatching(/#[0-9a-fA-F]{3,8}\b(?![\w-])/, handWritten)).toEqual([]);
    expect(filesMatching(/\b(?:rgb|rgba|hsl|hsla|oklch|oklab)\(/, handWritten)).toEqual([]);
  });

  it("has no red, green, shadows, gradients, blur or rounded rectangles", () => {
    expect(filesMatching(/\b(?:red|green|emerald|rose|lime)-\d{2,3}\b/)).toEqual([]);
    expect(filesMatching(/\b(?:shadow|drop-shadow|inset-shadow)-[a-z\d[]/)).toEqual([]);
    expect(filesMatching(/\bbox-shadow\s*:/, handWritten)).toEqual([]);
    expect(filesMatching(/gradient/i, handWritten)).toEqual([]);
    expect(filesMatching(/\b(?:backdrop-)?blur(?:-|\b)/, handWritten)).toEqual([]);
    expect(filesMatching(/\brounded-(?!none\b|full\b)[a-z\d[]/)).toEqual([]);
  });

  it("does not animate in loops or stretch type with transforms", () => {
    expect(filesMatching(/\banimate-[a-z]/)).toEqual([]);
    expect(filesMatching(/\b(?:scale|skew)-[\dxy[]/)).toEqual([]);
    expect(filesMatching(/@keyframes/, handWritten)).toEqual([]);
  });

  it("declares fonts only in the style sheets", () => {
    expect(filesMatching(/Anybody|Martian Mono|font-family/i, components)).toEqual([]);
  });

  it("never sizes with Tailwind's container widths, which theme-base.css removes", () => {
    // Without --container-*, max-w-md resolves to the 16px spacing token (a squeezed
    // form) and max-w-3xl generates no rule at all. Widths use the 4px scale instead.
    expect(
      filesMatching(/\b(?:max-w|min-w)-(?:xs|sm|md|lg|xl|xxl|\d+xl|prose|screen-[a-z\d]+)\b/),
    ).toEqual([]);
    expect(filesMatching(/\b(?:w|basis)-(?:3xs|2xs|\d+xl|prose)\b/)).toEqual([]);
  });

  it("writes labels in sentence case, never in all caps", () => {
    expect(filesMatching(/\buppercase\b/)).toEqual([]);
  });
});
