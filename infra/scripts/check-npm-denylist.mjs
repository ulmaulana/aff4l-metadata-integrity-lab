#!/usr/bin/env node
// Checks every package version resolved in pnpm-lock.yaml (direct and
// transitive) against the exact name@version entries in infra/npm-denylist.txt.
//
// Plain Node.js with no dependencies, so it can run before any package code
// is trusted. Run it after `pnpm install --ignore-scripts` and before running
// any package binary:
//
//   pnpm deps:check
//   node infra/scripts/check-npm-denylist.mjs [--lockfile <path>] [--denylist <path>]
//
// Registry packages carry their version in the lockfile key (`keyv@5.6.0`).
// Tarball URLs, git or codeload sources and `file:` sources carry it in the
// `version:` line of their `packages:` entry instead; that line is what gets
// checked for them. A key whose version cannot be determined is an error.
//
// Exit codes: 0 no denied version found, 1 denied version found, 2 usage or
// input error, including a lockfile entry whose version cannot be determined.

import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const repoRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..", "..");

const SEMVER = /^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$/;
const WORKSPACE_LINK = /^(?:link|workspace):/;

function parseArgs(argv) {
  const options = {
    lockfile: resolve(repoRoot, "pnpm-lock.yaml"),
    denylist: resolve(repoRoot, "infra", "npm-denylist.txt"),
  };
  for (let i = 0; i < argv.length; i += 1) {
    const flag = argv[i];
    const value = argv[i + 1];
    if ((flag === "--lockfile" || flag === "--denylist") && value !== undefined) {
      options[flag.slice(2)] = resolve(value);
      i += 1;
    } else {
      throw new Error(`Unknown or incomplete argument: ${flag}`);
    }
  }
  return options;
}

/**
 * Splits "name@reference" at the first "@" after the scope marker. The
 * reference may itself contain "@" (git URLs, npm: aliases).
 */
function splitKey(spec) {
  const at = spec.indexOf("@", 1);
  if (at <= 0) return null;
  return { name: spec.slice(0, at), reference: spec.slice(at + 1) };
}

/** Removes the peer-dependency suffix: "a@1.0.0(b@2.0.0)" -> "a@1.0.0". */
function stripPeers(spec) {
  const paren = spec.indexOf("(");
  return paren === -1 ? spec : spec.slice(0, paren);
}

function unquote(text) {
  const trimmed = text.trim();
  if (
    trimmed.length >= 2 &&
    (trimmed[0] === "'" || trimmed[0] === '"') &&
    trimmed[trimmed.length - 1] === trimmed[0]
  ) {
    return trimmed.slice(1, -1);
  }
  return trimmed;
}

function readDenylist(path) {
  const denied = new Set();
  for (const line of readFileSync(path, "utf8").split(/\r?\n/)) {
    const entry = line.trim();
    if (entry === "" || entry.startsWith("#")) continue;
    const parts = splitKey(entry);
    if (parts === null || !SEMVER.test(parts.reference)) {
      throw new Error(`Malformed denylist entry: ${entry}`);
    }
    denied.add(`${parts.name}@${parts.reference}`);
  }
  return denied;
}

/**
 * Minimal line-based reader for the pnpm v9 lockfile layout. It collects every
 * key under `packages:` and `snapshots:`, the `name:` and `version:` lines of
 * each `packages:` entry, the dependency edges of each snapshot and the direct
 * dependencies of each importer.
 */
function readLockfile(path) {
  const text = readFileSync(path, "utf8");
  const lockfileVersion = /^lockfileVersion:\s*'?([^'\s]+)'?/m.exec(text)?.[1];
  if (lockfileVersion === undefined || !lockfileVersion.startsWith("9")) {
    throw new Error(`Unsupported lockfile version: ${lockfileVersion ?? "missing"}`);
  }

  const keys = []; // { key, section }
  const packageFields = new Map(); // packages key -> { name?, version? }
  const edges = new Map(); // snapshot key -> [child key]
  const importers = new Map(); // importer path -> [child key]

  let section = null;
  let currentKey = null;
  let inDependencyBlock = false;
  let importerDepName = null;

  for (const line of text.split(/\r?\n/)) {
    if (line.trim() === "" || line.trimStart().startsWith("#")) continue;
    const indent = line.length - line.trimStart().length;
    const content = line.trim();

    if (indent === 0) {
      section = content.endsWith(":") ? content.slice(0, -1) : null;
      currentKey = null;
      continue;
    }

    if (section === "packages" || section === "snapshots") {
      if (indent === 2 && content.endsWith(":")) {
        currentKey = unquote(content.slice(0, -1));
        keys.push({ key: currentKey, section });
        if (section === "packages") packageFields.set(currentKey, {});
        inDependencyBlock = false;
      } else if (indent === 2 && content.endsWith(": {}")) {
        currentKey = unquote(content.slice(0, -": {}".length));
        keys.push({ key: currentKey, section });
        if (section === "packages") packageFields.set(currentKey, {});
        inDependencyBlock = false;
      } else if (indent === 4 && currentKey !== null) {
        if (section === "packages") {
          const field = /^(name|version):\s*(.+)$/.exec(content);
          if (field !== null) packageFields.get(currentKey)[field[1]] = unquote(field[2]);
        } else {
          inDependencyBlock = content === "dependencies:" || content === "optionalDependencies:";
        }
      } else if (section === "snapshots" && indent === 6 && inDependencyBlock) {
        const colon = content.indexOf(": ");
        if (colon !== -1) {
          const name = unquote(content.slice(0, colon));
          const reference = unquote(content.slice(colon + 2));
          const child = reference.startsWith("npm:")
            ? reference.slice("npm:".length)
            : `${name}@${reference}`;
          if (!edges.has(currentKey)) edges.set(currentKey, []);
          edges.get(currentKey).push(child);
        }
      }
    } else if (section === "importers") {
      if (indent === 2 && content.endsWith(":")) {
        currentKey = unquote(content.slice(0, -1));
        importers.set(currentKey, []);
      } else if (indent === 6 && content.endsWith(":")) {
        importerDepName = unquote(content.slice(0, -1));
      } else if (indent === 8 && content.startsWith("version:") && importerDepName !== null) {
        const reference = unquote(content.slice("version:".length));
        if (!WORKSPACE_LINK.test(reference)) {
          const child = reference.startsWith("npm:")
            ? reference.slice("npm:".length)
            : `${importerDepName}@${reference}`;
          keys.push({ key: child, section: `importers/${currentKey}` });
          importers.get(currentKey)?.push(child);
        }
      }
    }
  }

  return { keys, packageFields, edges, importers };
}

/**
 * Resolves a lockfile key to { name, version }, { skip: true } for workspace
 * links, or { error } when the version cannot be determined.
 */
function resolveKey(lock, rawKey) {
  const base = stripPeers(unquote(rawKey));
  const parts = splitKey(base);
  if (parts === null) return { error: `cannot read the package name of "${base}"` };
  if (parts.reference.startsWith("npm:")) {
    return resolveKey(lock, parts.reference.slice("npm:".length));
  }
  if (WORKSPACE_LINK.test(parts.reference)) return { skip: true };
  if (SEMVER.test(parts.reference)) return { name: parts.name, version: parts.reference };

  // Tarball URL, git or codeload source, or file: source: the packages entry
  // records the real version on its own `version:` line.
  const fields = lock.packageFields.get(base);
  if (fields?.version !== undefined && SEMVER.test(fields.version)) {
    return { name: fields.name ?? parts.name, version: fields.version };
  }
  return { error: `cannot determine the version of "${base}"` };
}

/** Breadth-first search from the importers to the first snapshot matching `target`. */
function findDependencyPath(lock, target) {
  for (const [importer, roots] of lock.importers) {
    const queue = roots.map((key) => [key]);
    const seen = new Set();
    while (queue.length > 0) {
      const path = queue.shift();
      const key = path[path.length - 1];
      if (seen.has(key)) continue;
      seen.add(key);
      const resolved = resolveKey(lock, key);
      if (resolved.version !== undefined && `${resolved.name}@${resolved.version}` === target) {
        return [`importer ${importer === "." ? "(root)" : importer}`, ...path.map(stripPeers)];
      }
      for (const child of lock.edges.get(key) ?? []) {
        queue.push([...path, child]);
      }
    }
  }
  return null;
}

function main() {
  let denied;
  let lock;
  try {
    const options = parseArgs(process.argv.slice(2));
    denied = readDenylist(options.denylist);
    lock = readLockfile(options.lockfile);
  } catch (error) {
    console.error(`deps:check: ${error instanceof Error ? error.message : String(error)}`);
    return 2;
  }

  const resolved = new Map(); // name@version -> Set(section)
  const unreadable = new Set();
  for (const { key, section } of lock.keys) {
    const result = resolveKey(lock, key);
    if (result.skip === true) continue;
    if (result.error !== undefined) {
      unreadable.add(`${result.error} (${section})`);
      continue;
    }
    const spec = `${result.name}@${result.version}`;
    if (!resolved.has(spec)) resolved.set(spec, new Set());
    resolved.get(spec).add(section);
  }

  const matches = [...resolved.keys()].filter((spec) => denied.has(spec)).sort();

  if (matches.length > 0) {
    console.error(
      `deps:check: ${matches.length} denied package version(s) found in pnpm-lock.yaml.`,
    );
    for (const spec of matches) {
      const { name, reference } = splitKey(spec);
      console.error("");
      console.error(`  package:  ${name}`);
      console.error(`  version:  ${reference}`);
      console.error(`  found in: ${[...resolved.get(spec)].sort().join(", ")}`);
      const path = findDependencyPath(lock, spec);
      if (path !== null) {
        console.error(`  introduced by: ${path[1]}`);
        console.error(`  path:     ${path.join(" > ")}`);
      }
    }
    console.error("");
    console.error(
      "Do not run any package code. Pin a known-good version with a pnpm override and re-run " +
        "`pnpm deps:check`. If the version was installed with lifecycle scripts enabled, treat " +
        "the environment as potentially compromised.",
    );
  }

  if (unreadable.size > 0) {
    console.error(
      `deps:check: ${unreadable.size} lockfile entr${unreadable.size === 1 ? "y" : "ies"} ` +
        "could not be checked:",
    );
    for (const message of [...unreadable].sort()) console.error(`  ${message}`);
  }

  if (matches.length > 0) return 1;
  if (unreadable.size > 0) return 2;

  console.log(
    `deps:check: ${resolved.size} package versions in pnpm-lock.yaml checked against ` +
      `${denied.size} denylist entries. No denied version found.`,
  );
  return 0;
}

process.exitCode = main();
