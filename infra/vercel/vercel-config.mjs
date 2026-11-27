#!/usr/bin/env node
// Generates the root vercel.json: one Vercel project, one origin, two services
// (docs/adr/0005-hosting.md, docs/operations/deployment.md).
//
//   node infra/vercel/vercel-config.mjs          write vercel.json for VITE_COVERAGE_STORAGE_ORIGIN
//   node infra/vercel/vercel-config.mjs --check  exit 1 if vercel.json does not match it
//
// The web's security headers come from apps/web/security-headers.mjs, the
// single source that `vite preview` also sends (an e2e test compares them), so
// the Content-Security-Policy is never written twice. Its connect-src lists
// 'self' plus the Supabase project origin (VITE_COVERAGE_STORAGE_ORIGIN),
// because the browser uploads containers straight to Supabase Storage with a
// signed URL. Vercel reads vercel.json before the build and cannot evaluate
// JavaScript or environment variables in it, so the file is generated for the
// owner's Supabase project and committed; the install step of the web service
// runs --check, so a deployment whose VITE_COVERAGE_STORAGE_ORIGIN differs
// from the committed headers fails instead of shipping a policy that blocks
// uploads.
//
// Exit codes: 0 written or up to date, 1 out of date, 2 invalid input or usage.
// Plain Node.js, no packages: it runs before `pnpm install`.

import { readFileSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { normalizeStorageOrigin, securityHeaders } from "../../apps/web/security-headers.mjs";

const repoRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..", "..");
const PNPM_VERSION = "10.19.0";

/**
 * The Supabase project origin, required for a deployment (an empty value means
 * "local storage" to the web app, which only the Windows modes use).
 * @param {string | undefined} value
 * @returns {string}
 */
export function storageOrigin(value) {
  const origin = normalizeStorageOrigin(value);
  if (origin === "") {
    throw new TypeError(
      "VITE_COVERAGE_STORAGE_ORIGIN must be set to the Supabase project origin (https://<ref>.supabase.co)",
    );
  }
  return origin;
}

/**
 * @param {string} origin the Supabase project origin
 */
export function vercelConfig(origin) {
  const install = [
    // Fail early when Vercel picked another pnpm than the repository pins.
    `test "$(pnpm --version)" = "${PNPM_VERSION}"`,
    "node ../../infra/vercel/vercel-config.mjs --check",
    "pnpm install --frozen-lockfile --ignore-scripts",
    // The denylist check runs before any package code.
    "pnpm --workspace-root run deps:check",
  ].join(" && ");
  return {
    $schema: "https://openapi.vercel.sh/vercel.json",
    services: {
      web: {
        root: "apps/web/",
        framework: "vite",
        installCommand: install,
        buildCommand: "pnpm --filter web build",
        outputDirectory: "dist",
        // Single-page app: every path outside the hashed assets serves index.html.
        rewrites: [{ source: "/((?!assets/).*)", destination: "/index.html" }],
        headers: [
          { source: "/(.*)", headers: securityHeaders(origin) },
          {
            source: "/assets/(.*)",
            headers: [{ key: "Cache-Control", value: "public, max-age=31536000, immutable" }],
          },
        ],
      },
      api: {
        root: "apps/api/",
        framework: "fastapi",
        entrypoint: "vercel_app:app",
        functions: {
          "vercel_app.py": {
            // The Hobby maximum; the batch that processes queued runs keeps its
            // own time budget well below this (ADR 0006).
            maxDuration: 300,
            excludeFiles: "{tests/**,**/__pycache__/**}",
          },
        },
      },
    },
    // Public routing: the api keeps its /api prefix (Vercel passes the
    // original path to the service); everything else is the web.
    rewrites: [
      { source: "/api/(.*)", destination: { service: "api" } },
      { source: "/(.*)", destination: { service: "web" } },
    ],
  };
}

/**
 * The storage origin written in a vercel.json's connect-src, or "" if none.
 * @param {string} text
 */
function committedOrigin(text) {
  const match = /connect-src 'self' (https:\/\/[^;" ]+)/.exec(text);
  return match === null ? "" : match[1];
}

function main(argv) {
  let output = resolve(repoRoot, "vercel.json");
  let mode = "write";
  for (let i = 0; i < argv.length; i += 1) {
    if (argv[i] === "--check") mode = "check";
    // CI: regenerate from the origin already in the committed file, so a change
    // to apps/web/security-headers.mjs without a regenerated vercel.json fails.
    else if (argv[i] === "--check-committed") mode = "check-committed";
    else if (argv[i] === "--output" && argv[i + 1] !== undefined) {
      output = resolve(argv[i + 1]);
      i += 1;
    } else {
      console.error(`vercel config: unknown or incomplete argument ${argv[i]}`);
      return 2;
    }
  }

  let current = "";
  try {
    current = readFileSync(output, "utf8").replace(/\r\n/g, "\n");
  } catch {
    // A missing file is reported as out of date below.
  }

  let origin;
  try {
    origin = storageOrigin(
      mode === "check-committed" ? committedOrigin(current) : process.env.VITE_COVERAGE_STORAGE_ORIGIN,
    );
  } catch (error) {
    console.error(`vercel config: ${error instanceof Error ? error.message : String(error)}`);
    return 2;
  }

  const text = `${JSON.stringify(vercelConfig(origin), null, 2)}\n`;
  if (mode === "write") {
    writeFileSync(output, text);
    console.log(`vercel config: wrote ${output} with connect-src 'self' ${origin}.`);
    return 0;
  }
  if (current !== text) {
    const source =
      mode === "check-committed"
        ? "the generator and apps/web/security-headers.mjs"
        : `VITE_COVERAGE_STORAGE_ORIGIN (${origin})`;
    console.error(
      `vercel config: ${output} does not match ${source}. ` +
        "Run `node infra/vercel/vercel-config.mjs` with VITE_COVERAGE_STORAGE_ORIGIN set and commit vercel.json.",
    );
    return 1;
  }
  console.log(`vercel config: ${output} matches ${origin}.`);
  return 0;
}

if (process.argv[1] !== undefined && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  process.exitCode = main(process.argv.slice(2));
}
