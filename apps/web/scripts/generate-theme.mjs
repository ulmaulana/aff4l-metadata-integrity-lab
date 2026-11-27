#!/usr/bin/env node
// Generates src/styles/theme.generated.css from docs/DESIGN.md.
//
//   pnpm --filter web theme:generate          write the file
//   pnpm --filter web theme:check             exit 1 if the file is out of date
//
// Part 1 of the output is the verbatim result of
// `designmd export --format css-tailwind docs/DESIGN.md`.
// Part 2 adds what that exporter drops: the unitless `lineHeight` and the
// `fontVariation` of each typography token, read from the same DESIGN.md
// front matter, plus one `type-<token>` utility per typography token that
// applies the whole token at once.

import { spawnSync } from "node:child_process";
import { readFileSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const webRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const designPath = resolve(webRoot, "..", "..", "docs", "DESIGN.md");
const outputPath = resolve(webRoot, "src", "styles", "theme.generated.css");

function runDesignmdExport() {
  const packageDir = resolve(webRoot, "node_modules", "@google", "design.md");
  const manifest = JSON.parse(readFileSync(resolve(packageDir, "package.json"), "utf8"));
  const entry = resolve(packageDir, manifest.bin.designmd);
  const result = spawnSync(
    process.execPath,
    [entry, "export", "--format", "css-tailwind", designPath],
    { encoding: "utf8" },
  );
  if (result.status !== 0) {
    throw new Error(`designmd export failed (exit ${result.status}): ${result.stderr}`);
  }
  return { css: result.stdout.replace(/\r\n/g, "\n").trim(), version: manifest.version };
}

function unquote(value) {
  const trimmed = value.trim();
  if (trimmed.length >= 2 && `"'`.includes(trimmed[0]) && trimmed.at(-1) === trimmed[0]) {
    return trimmed.slice(1, -1);
  }
  return trimmed;
}

/** Reads the `typography:` map from the YAML front matter of DESIGN.md. */
function readTypographyTokens() {
  const text = readFileSync(designPath, "utf8").replace(/\r\n/g, "\n");
  const match = /^---\n([\s\S]*?)\n---\n/.exec(text);
  if (match === null) throw new Error("DESIGN.md has no YAML front matter");

  const tokens = new Map();
  let inTypography = false;
  let current = null;
  for (const line of match[1].split("\n")) {
    if (line.trim() === "") continue;
    const indent = line.length - line.trimStart().length;
    if (indent === 0) {
      inTypography = line.startsWith("typography:");
      current = null;
    } else if (inTypography && indent === 2 && line.trim().endsWith(":")) {
      current = line.trim().slice(0, -1);
      tokens.set(current, {});
    } else if (inTypography && indent === 4 && current !== null) {
      const colon = line.indexOf(":");
      tokens.get(current)[line.slice(0, colon).trim()] = unquote(line.slice(colon + 1));
    }
  }
  if (tokens.size === 0) throw new Error("DESIGN.md front matter has no typography tokens");
  return tokens;
}

function typographySupplement(tokens, exportedCss) {
  const themeLines = [];
  const utilities = [];
  for (const [name, token] of tokens) {
    for (const variable of [`--font-${name}`, `--text-${name}`, `--font-weight-${name}`]) {
      if (!exportedCss.includes(`${variable}:`)) {
        throw new Error(`designmd export has no ${variable}; update this generator`);
      }
    }
    if (token.lineHeight === undefined) throw new Error(`typography.${name} has no lineHeight`);

    const axes = [...(token.fontVariation ?? "").matchAll(/'([a-zA-Z]{4})'\s+(-?[\d.]+)/g)];
    const width = axes.find(([, tag]) => tag === "wdth")?.[2];
    const generic = token.fontFamily.includes("Mono") ? "monospace" : "sans-serif";
    const tracking = exportedCss.includes(`--tracking-${name}:`)
      ? `var(--tracking-${name})`
      : "normal";

    themeLines.push(`  --leading-${name}: ${token.lineHeight};`);
    utilities.push(
      [
        `@utility type-${name} {`,
        `  font-family: var(--font-${name}), ${generic};`,
        `  font-size: var(--text-${name});`,
        `  font-weight: var(--font-weight-${name});`,
        `  line-height: var(--leading-${name});`,
        `  letter-spacing: ${tracking};`,
        ...(width === undefined ? [] : [`  font-stretch: ${width}%;`]),
        `  font-variation-settings: ${
          axes.length === 0 ? "normal" : axes.map(([, tag, v]) => `"${tag}" ${v}`).join(", ")
        };`,
        `}`,
      ].join("\n"),
    );
  }
  return [`@theme {`, ...themeLines, `}`, ``, utilities.join("\n\n")].join("\n");
}

function render() {
  const { css, version } = runDesignmdExport();
  const supplement = typographySupplement(readTypographyTokens(), css);
  return [
    `/*`,
    ` * GENERATED FILE. DO NOT EDIT BY HAND.`,
    ` * Source: docs/DESIGN.md. Regenerate with \`pnpm --filter web theme:generate\`.`,
    ` */`,
    ``,
    `/* Part 1: \`designmd export --format css-tailwind docs/DESIGN.md\` (@google/design.md ${version}). */`,
    css,
    ``,
    `/*`,
    ` * Part 2: typography fields the css-tailwind exporter drops (unitless lineHeight and`,
    ` * fontVariation), read from the same DESIGN.md front matter, and one type-<token>`,
    ` * utility per typography token. The width axis is applied with font-stretch and`,
    ` * font-variation-settings, never with a transform.`,
    ` */`,
    supplement,
    ``,
  ].join("\n");
}

const output = render();
if (process.argv.includes("--check")) {
  let current = "";
  try {
    current = readFileSync(outputPath, "utf8").replace(/\r\n/g, "\n");
  } catch {
    // A missing file is reported as out of date below.
  }
  if (current !== output) {
    console.error("theme.generated.css is out of date. Run `pnpm --filter web theme:generate`.");
    process.exitCode = 1;
  } else {
    console.log("theme.generated.css is up to date.");
  }
} else {
  writeFileSync(outputPath, output);
  console.log(`Wrote ${outputPath}`);
}
