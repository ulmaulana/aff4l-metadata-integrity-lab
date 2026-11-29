#!/usr/bin/env node
// `pnpm dev`: the whole lab in one terminal for development.
//
// 1. Checks .env, checks pnpm-lock.yaml against the npm denylist and installs
//    dependencies once if they are missing (npm packages with --ignore-scripts).
// 2. Makes sure the local database answers; on Windows it starts the lab
//    cluster in %LOCALAPPDATA%\coverage-lab-demo\pgdata when that exists.
// 3. Applies the migrations.
// 4. Starts the api (Uvicorn with reload), the queue loop and the web (Vite)
//    with their output in this terminal, each line labelled.
// 5. Seeds the public demonstration run set once, then opens the browser.
//
// Ctrl+C stops the api, the queue loop and the web. The database keeps running.
// Runs execute inside the api process and are recorded as not sandboxed
// (docs/adr/0006-run-execution.md). Plain Node, no dependencies.

import { spawn, spawnSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import net from "node:net";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
const isWindows = process.platform === "win32";
const openBrowser = !process.argv.includes("--no-open");
const API_ORIGIN = "http://127.0.0.1:8000";
const POSTGRES_BIN =
  process.env.COVERAGE_POSTGRES_BIN ?? "C:\\Program Files\\PostgreSQL\\17\\bin\\postgres.exe";
const LAB_DATA_DIR = path.join(process.env.LOCALAPPDATA ?? "", "coverage-lab-demo", "pgdata");

const colors = { dev: 90, db: 35, api: 36, queue: 33, web: 32 };
const children = [];
let stopping = false;

function say(label, text) {
  const color = colors[label] ?? 37;
  for (const line of String(text).split(/\r?\n/)) {
    if (line.length > 0) process.stdout.write(`\x1b[${color}m[${label}]\x1b[0m ${line}\n`);
  }
}

function fail(text) {
  say("dev", `ERROR: ${text}`);
  stopAll(1);
}

function readEnvFile(file) {
  const values = {};
  for (const raw of readFileSync(file, "utf8").split(/\r?\n/)) {
    const line = raw.trim();
    if (!line || line.startsWith("#") || !line.includes("=")) continue;
    const index = line.indexOf("=");
    values[line.slice(0, index).trim()] = line.slice(index + 1).trim();
  }
  return values;
}

/** pnpm runs this script, so call the same pnpm entry point instead of a .cmd shim. */
function pnpmCommand(args) {
  const entry = process.env.npm_execpath;
  return entry ? [process.execPath, [entry, ...args]] : [isWindows ? "pnpm.cmd" : "pnpm", args];
}

function runStep(label, command, args) {
  say("dev", `${label}: ${[command, ...args].join(" ")}`);
  const result = spawnSync(command, args, { cwd: root, stdio: "inherit", shell: false });
  if (result.error) fail(`${label} could not start: ${result.error.message}`);
  if (result.status !== 0) fail(`${label} failed with exit code ${result.status}`);
}

function portOpen(host, port) {
  return new Promise((resolve) => {
    const socket = net.connect({ host, port });
    socket.setTimeout(1500);
    socket.once("connect", () => {
      socket.destroy();
      resolve(true);
    });
    socket.once("timeout", () => {
      socket.destroy();
      resolve(false);
    });
    socket.once("error", () => resolve(false));
  });
}

async function waitFor(check, seconds) {
  const deadline = Date.now() + seconds * 1000;
  while (Date.now() < deadline) {
    if (await check()) return true;
    await new Promise((resolve) => setTimeout(resolve, 500));
  }
  return false;
}

async function httpOk(url) {
  try {
    const response = await fetch(url, { signal: AbortSignal.timeout(3000) });
    return response.ok;
  } catch {
    return false;
  }
}

/** An open port is not enough: right after a start PostgreSQL answers "starting up". */
async function waitUntilAccepting(host, port) {
  const pgIsReady = path.join(
    path.dirname(POSTGRES_BIN),
    isWindows ? "pg_isready.exe" : "pg_isready",
  );
  if (existsSync(pgIsReady)) {
    const accepting = () =>
      spawnSync(pgIsReady, ["-q", "-h", host, "-p", String(port)], {
        stdio: "ignore",
        windowsHide: true,
      }).status === 0;
    if (!(await waitFor(async () => accepting(), 60)))
      fail(`the database on ${host}:${port} did not accept connections within 60 s`);
  }
  say("db", `database accepts connections on ${host}:${port}`);
}

/**
 * PostgreSQL on Windows starts one process per connection, and each inherits
 * the server's console. Started without a console (Node's `detached`), every
 * connection would open a new console window. Start-Process -WindowStyle Hidden
 * gives the server one hidden console of its own, which its connection
 * processes share; being outside this terminal, Ctrl+C here does not stop it.
 */
function startHiddenOnWindows(file, argumentLine) {
  const quote = (value) => `'${value.replaceAll("'", "''")}'`;
  const command =
    `Start-Process -FilePath ${quote(file)} -ArgumentList ${quote(argumentLine)} ` +
    "-WindowStyle Hidden";
  const result = spawnSync(
    "powershell.exe",
    ["-NoProfile", "-NonInteractive", "-Command", command],
    { stdio: "ignore", windowsHide: true },
  );
  if (result.status !== 0) fail(`could not start ${path.basename(file)}`);
}

async function ensureDatabase(databaseUrl) {
  let url;
  try {
    url = new URL(databaseUrl.replace(/^postgresql\+psycopg:/, "postgresql:"));
  } catch {
    fail("COVERAGE_DATABASE_URL in .env is not a valid URL");
  }
  const host = url.hostname;
  const port = Number(url.port || 5432);
  if (!["127.0.0.1", "localhost", "::1"].includes(host)) {
    say("db", `remote database ${host}:${port}; not starting anything`);
    return;
  }
  if (await portOpen(host, port)) {
    await waitUntilAccepting(host, port);
    return;
  }
  if (isWindows && existsSync(LAB_DATA_DIR) && existsSync(POSTGRES_BIN)) {
    say("db", `starting the lab cluster in ${LAB_DATA_DIR}`);
    startHiddenOnWindows(POSTGRES_BIN, `-D "${LAB_DATA_DIR}"`);
    if (await waitFor(() => portOpen(host, port), 30)) {
      await waitUntilAccepting(host, port);
      return;
    }
  }
  fail(
    `no database on ${host}:${port}. Start PostgreSQL 17 (docs/operations/windows-demo.md, ` +
      "section 2) or fix COVERAGE_DATABASE_URL in .env.",
  );
}

/**
 * The queue loop polls every 5 s and Procrastinate logs its own start and stop
 * each time. Hide that housekeeping and idle batches; keep warnings, errors,
 * tracebacks and every batch that did something.
 */
const BATCH_COUNTS = [
  "executed",
  "deferred_busy",
  "skipped",
  "recovered",
  "failed_after_cut_off",
  "queued_remaining",
];

function isHousekeeping(line) {
  if (!line.startsWith("{")) return false;
  let event;
  try {
    event = JSON.parse(line);
  } catch {
    return false;
  }
  const idleBatch = BATCH_COUNTS.every((key) => !event[key]) && !event.stopped_by_budget;
  if (event.command === "process-loop") return idleBatch;
  if (!["debug", "info"].includes(event.level)) return false;
  if (String(event.logger ?? "").startsWith("procrastinate")) return true;
  return event.event === "batch_processed" && idleBatch;
}

function lineWriter(label, isNoise) {
  let pending = "";
  return (chunk) => {
    pending += chunk.toString("utf8");
    const lines = pending.split(/\r?\n/);
    pending = lines.pop() ?? "";
    for (const line of lines) if (!isNoise(line)) say(label, line);
  };
}

function startService(label, command, args, isNoise = () => false) {
  const child = spawn(command, args, { cwd: root, shell: false, windowsHide: true });
  child.stdout.on("data", lineWriter(label, isNoise));
  child.stderr.on("data", lineWriter(label, isNoise));
  child.on("error", (error) => fail(`${label} could not start: ${error.message}`));
  child.on("exit", (code) => {
    // On Ctrl+C every process in the console gets the event; give our own
    // SIGINT handler a moment so a child that exits first is not a failure.
    setTimeout(() => {
      if (!stopping) fail(`${label} stopped unexpectedly (exit code ${code})`);
    }, 500);
  });
  children.push(child);
  return child;
}

function killTree(child) {
  if (child.exitCode !== null || child.pid === undefined) return;
  if (isWindows) {
    spawnSync("taskkill", ["/pid", String(child.pid), "/T", "/F"], { stdio: "ignore" });
  } else {
    child.kill("SIGTERM");
  }
}

function stopAll(code) {
  if (stopping) return;
  stopping = true;
  for (const child of children) killTree(child);
  if (code === 0)
    say("dev", "stopped the api, the queue loop and the web; the database keeps running");
  process.exit(code);
}

function open(url) {
  if (isWindows)
    spawn("cmd", ["/c", "start", "", url], { stdio: "ignore", detached: true }).unref();
  else
    spawn(process.platform === "darwin" ? "open" : "xdg-open", [url], {
      stdio: "ignore",
      detached: true,
    }).unref();
}

async function main() {
  process.on("SIGINT", () => stopAll(0));
  process.on("SIGTERM", () => stopAll(0));

  const envFile = path.join(root, ".env");
  if (!existsSync(envFile)) {
    fail(
      "no .env at the repository root. Copy .env.example to .env and fill it in (docs/operations/windows-demo.md).",
    );
  }
  const settings = readEnvFile(envFile);
  for (const key of ["COVERAGE_DATABASE_URL", "COVERAGE_PUBLIC_URL"]) {
    if (!settings[key]) fail(`${key} is missing in .env`);
  }
  const publicUrl = new URL(settings.COVERAGE_PUBLIC_URL);
  const webPort = publicUrl.port || "4173";

  if (!existsSync(path.join(root, ".venv")))
    runStep("python dependencies", "uv", ["sync", "--all-packages", "--locked"]);
  // The lockfile against the npm denylist before anything is installed or any
  // package code runs (CLAUDE.md); plain Node, no package involved.
  runStep("npm denylist check", process.execPath, [
    path.join("infra", "scripts", "check-npm-denylist.mjs"),
  ]);
  if (!existsSync(path.join(root, "node_modules"))) {
    const [command, args] = pnpmCommand(["install", "--frozen-lockfile", "--ignore-scripts"]);
    runStep("javascript dependencies", command, args);
  }

  await ensureDatabase(settings.COVERAGE_DATABASE_URL);
  runStep("migrations", "uv", ["run", "--package", "coverage-db", "alembic", "upgrade", "head"]);

  if (await portOpen("127.0.0.1", 8000))
    fail("port 8000 is in use; stop the other api first (start-demo.ps1 -Stop)");
  if ((await portOpen("127.0.0.1", Number(webPort))) || (await portOpen("::1", Number(webPort)))) {
    fail(`port ${webPort} is in use; stop the other web server first (start-demo.ps1 -Stop)`);
  }
  startService(
    "api",
    "uv",
    [
      "run",
      "--package",
      "coverage-api",
      "uvicorn",
      "coverage_api.main:app",
      "--host",
      "127.0.0.1",
      "--port",
      "8000",
      "--reload",
      "--reload-dir",
      "apps/api/src",
      "--reload-dir",
      "packages/core/src",
      "--reload-dir",
      "packages/db/src",
    ],
    isHousekeeping,
  );
  startService(
    "queue",
    "uv",
    ["run", "--package", "coverage-api", "python", "-m", "coverage_api.manage", "process-loop"],
    isHousekeeping,
  );
  const [webCommand, webArgs] = pnpmCommand([
    "--filter",
    "web",
    "exec",
    "vite",
    "--host",
    "localhost",
    "--port",
    webPort,
    "--strictPort",
  ]);
  startService("web", webCommand, webArgs);

  if (!(await waitFor(() => httpOk(`${API_ORIGIN}/api/health`), 90)))
    fail("the api did not become healthy within 90 s");
  if (!(await waitFor(() => httpOk(`http://localhost:${webPort}/`), 60)))
    fail("the web did not answer within 60 s");

  try {
    const demo = await fetch(`${API_ORIGIN}/api/demo`, { signal: AbortSignal.timeout(5000) });
    if (demo.status === 404)
      runStep("demo run set", "uv", [
        "run",
        "--package",
        "coverage-api",
        "python",
        "-m",
        "coverage_api.manage",
        "seed-demo",
      ]);
  } catch {
    say(
      "dev",
      "could not check the demo run set; seed it later with `uv run --package coverage-api python -m coverage_api.manage seed-demo`",
    );
  }

  const appUrl = `http://localhost:${webPort}`;
  say("dev", `AFF4-L Coverage Lab is running: ${appUrl}  (Ctrl+C stops it)`);
  say("dev", "runs execute inside the api process and are recorded as not sandboxed");
  if (openBrowser) open(appUrl);
}

main().catch((error) => fail(error instanceof Error ? error.message : String(error)));
