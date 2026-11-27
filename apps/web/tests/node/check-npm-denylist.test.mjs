// @vitest-environment node
// Regression tests for infra/scripts/check-npm-denylist.mjs. Each case writes a
// scratch pnpm v9 lockfile to a temporary directory and runs the checker
// against the real infra/npm-denylist.txt. The lockfiles are fixtures; no
// package is downloaded or run.

import { spawnSync } from "node:child_process";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { afterAll, describe, expect, it } from "vitest";

const repoRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..", "..", "..", "..");
const checker = join(repoRoot, "infra", "scripts", "check-npm-denylist.mjs");
const scratch = mkdtempSync(join(tmpdir(), "deps-check-"));

afterAll(() => {
  rmSync(scratch, { recursive: true, force: true });
});

const HEADER = [
  "lockfileVersion: '9.0'",
  "",
  "settings:",
  "  autoInstallPeers: true",
  "  excludeLinksFromLockfile: false",
  "",
].join("\n");

function lockfile(body) {
  return `${HEADER}\n${body.trim()}\n`;
}

let counter = 0;
function runChecker(text, args = []) {
  counter += 1;
  const path = join(scratch, `pnpm-lock-${String(counter)}.yaml`);
  writeFileSync(path, text);
  const result = spawnSync(process.execPath, [checker, "--lockfile", path, ...args], {
    encoding: "utf8",
  });
  return { status: result.status, output: `${result.stdout}${result.stderr}` };
}

const KEYV_TARBALL = "https://registry.npmjs.org/keyv/-/keyv-6.0.0.tgz";
const CACHEABLE_CODELOAD = "https://codeload.github.com/jaredwray/cacheable/tar.gz/0123abc";

describe("check-npm-denylist", () => {
  it("finds a denied version behind a tarball URL and prints its path", () => {
    const { status, output } = runChecker(
      lockfile(`
importers:

  .:
    dependencies:
      cache-user:
        specifier: 1.0.0
        version: 1.0.0

packages:

  cache-user@1.0.0:
    resolution: {integrity: sha512-AAAA}

  keyv@${KEYV_TARBALL}:
    resolution: {tarball: ${KEYV_TARBALL}}
    version: 6.0.0

snapshots:

  cache-user@1.0.0:
    dependencies:
      keyv: ${KEYV_TARBALL}

  keyv@${KEYV_TARBALL}: {}
`),
    );
    expect(status).toBe(1);
    expect(output).toContain("package:  keyv");
    expect(output).toContain("version:  6.0.0");
    expect(output).toContain(`path:     importer (root) > cache-user@1.0.0 > keyv@${KEYV_TARBALL}`);
  });

  it("finds a denied version from a codeload source", () => {
    const { status, output } = runChecker(
      lockfile(`
importers:

  .:
    dependencies:
      cacheable:
        specifier: github:jaredwray/cacheable#0123abc
        version: ${CACHEABLE_CODELOAD}

packages:

  cacheable@${CACHEABLE_CODELOAD}:
    resolution: {tarball: ${CACHEABLE_CODELOAD}}
    version: 2.5.1

snapshots:

  cacheable@${CACHEABLE_CODELOAD}: {}
`),
    );
    expect(status).toBe(1);
    expect(output).toContain("package:  cacheable");
    expect(output).toContain("version:  2.5.1");
  });

  it("finds a denied version from a file: source", () => {
    const { status, output } = runChecker(
      lockfile(`
importers:

  .:
    dependencies:
      ecto:
        specifier: file:vendor/ecto-5.0.1.tgz
        version: file:vendor/ecto-5.0.1.tgz

packages:

  ecto@file:vendor/ecto-5.0.1.tgz:
    resolution: {integrity: sha512-BBBB, tarball: file:vendor/ecto-5.0.1.tgz}
    version: 5.0.1

snapshots:

  ecto@file:vendor/ecto-5.0.1.tgz: {}
`),
    );
    expect(status).toBe(1);
    expect(output).toContain("package:  ecto");
    expect(output).toContain("version:  5.0.1");
  });

  it("still finds denied registry versions with peer suffixes", () => {
    const { status, output } = runChecker(
      lockfile(`
importers:

  .:
    devDependencies:
      file-entry-cache:
        specifier: 11.1.5
        version: 11.1.5

packages:

  file-entry-cache@11.1.5:
    resolution: {integrity: sha512-CCCC}

  flat-cache@6.1.24:
    resolution: {integrity: sha512-DDDD}

snapshots:

  file-entry-cache@11.1.5:
    dependencies:
      flat-cache: 6.1.24(peer@1.0.0)

  flat-cache@6.1.24(peer@1.0.0): {}
`),
    );
    expect(status).toBe(1);
    expect(output).toContain(
      "path:     importer (root) > file-entry-cache@11.1.5 > flat-cache@6.1.24",
    );
  });

  it("passes allowed versions from registry, tarball, git and workspace sources", () => {
    const keyvAllowed = "https://registry.npmjs.org/keyv/-/keyv-5.6.0.tgz";
    const gitSource = "git+ssh://git@github.com/example/pkg.git#0123abc";
    const { status, output } = runChecker(
      lockfile(`
importers:

  .:
    dependencies:
      keyv:
        specifier: ${keyvAllowed}
        version: ${keyvAllowed}
      local-types:
        specifier: workspace:*
        version: link:packages/local-types
      pkg:
        specifier: ${gitSource}
        version: ${gitSource}
      react:
        specifier: 19.3.1
        version: 19.3.1

packages:

  keyv@${keyvAllowed}:
    resolution: {tarball: ${keyvAllowed}}
    version: 5.6.0

  pkg@${gitSource}:
    resolution: {commit: 0123abc, repo: git@github.com:example/pkg.git, type: git}
    version: 1.2.3

  react@19.3.1:
    resolution: {integrity: sha512-EEEE}

snapshots:

  keyv@${keyvAllowed}: {}

  pkg@${gitSource}: {}

  react@19.3.1: {}
`),
    );
    expect(output).toContain("No denied version found.");
    expect(status).toBe(0);
  });

  it("exits 2 when a non-registry entry has no version line", () => {
    const { status, output } = runChecker(
      lockfile(`
importers:

  .:
    dependencies:
      mystery:
        specifier: https://example.org/mystery.tgz
        version: https://example.org/mystery.tgz

packages:

  mystery@https://example.org/mystery.tgz:
    resolution: {tarball: https://example.org/mystery.tgz}

snapshots:

  mystery@https://example.org/mystery.tgz: {}
`),
    );
    expect(status).toBe(2);
    expect(output).toContain(
      'cannot determine the version of "mystery@https://example.org/mystery.tgz"',
    );
  });

  it("exits 2 for a lockfile it cannot read", () => {
    const { status } = runChecker("lockfileVersion: '6.0'\n");
    expect(status).toBe(2);
  });

  it("passes the repository lockfile", () => {
    const result = spawnSync(process.execPath, [checker], { encoding: "utf8" });
    expect(result.stdout).toContain("No denied version found.");
    expect(result.status).toBe(0);
  });
});
