<#
.SYNOPSIS
    Runs the AFF4-L Coverage Lab CI checks on the Windows development machine.

.DESCRIPTION
    Same steps and order as infra/ci/ci.sh. Stops at the first failure. Steps
    that need something this machine may not have are reported as SKIPPED in
    the summary instead of passing silently:
      - the Alembic CLI and the backup/restore drill need
        COVERAGE_CI_DATABASE_URL and COVERAGE_CI_ADMIN_DATABASE_URL (a throwaway
        database; never the development database) and Git Bash for the drill
      - cargo build / cargo test and the harness smoke test need a Rust
        toolchain (the Linux CI always runs them)

    Requires COVERAGE_TEST_DATABASE_URL (tests marked "postgres" are never
    skipped). Create the databases with infra/dev/setup-database.ps1.

.EXAMPLE
    $env:COVERAGE_TEST_DATABASE_URL = 'postgresql+psycopg://coverage:<password>@127.0.0.1:5432/coverage_test'
    powershell -ExecutionPolicy Bypass -File infra\ci\ci.ps1
#>
[CmdletBinding()]
param()

Set-StrictMode -Version 3.0
$ErrorActionPreference = 'Stop'

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$Summary = New-Object System.Collections.Generic.List[string]
$Expected = @{ Uv = '0.11.21'; Node = 'v24.21.0'; Pnpm = '10.19.0' }

function Write-Summary {
    Write-Host ''
    Write-Host '== CI summary =='
    foreach ($line in $Summary) { Write-Host "  $line" }
}

function Invoke-Step {
    param(
        [Parameter(Mandatory)] [string] $Name,
        [Parameter(Mandatory)] [string] $FilePath,
        [string[]] $Arguments = @(),
        [string] $WorkingDirectory = $RepoRoot
    )
    Write-Host ''
    Write-Host "== $Name =="
    Write-Host ("$ " + $FilePath + ' ' + ($Arguments -join ' '))
    $watch = [System.Diagnostics.Stopwatch]::StartNew()
    Push-Location $WorkingDirectory
    try {
        & $FilePath @Arguments
        $code = $LASTEXITCODE
    }
    finally {
        Pop-Location
    }
    $seconds = [int]$watch.Elapsed.TotalSeconds
    if ($code -ne 0) {
        $Summary.Add(('FAILED  {0,4}s  {1} (exit {2})' -f $seconds, $Name, $code))
        Write-Summary
        Write-Host ''
        Write-Host "CI FAILED at step: $Name" -ForegroundColor Red
        exit $code
    }
    $Summary.Add(('ok      {0,4}s  {1}' -f $seconds, $Name))
}

function Skip-Step {
    param([string] $Name, [string] $Reason)
    Write-Host ''
    Write-Host "== $Name =="
    Write-Host "SKIPPED: $Reason" -ForegroundColor Yellow
    $Summary.Add("SKIPPED        $Name ($Reason)")
}

function Assert-Version {
    param([string] $Tool, [string] $Actual, [string] $Wanted)
    if ($Actual -ne $Wanted) { throw "$Tool $Wanted required, found '$Actual'" }
}

function Find-GitBash {
    $candidates = @(
        (Join-Path $env:ProgramFiles 'Git\bin\bash.exe'),
        (Join-Path ${env:ProgramFiles(x86)} 'Git\bin\bash.exe')
    )
    foreach ($candidate in $candidates) {
        if ($candidate -and (Test-Path -LiteralPath $candidate -PathType Leaf)) { return $candidate }
    }
    return $null
}

# --- Toolchain checks ---------------------------------------------------------
Assert-Version 'uv' ((& uv --version) -split ' ')[1] $Expected.Uv
Assert-Version 'Node.js' (& node --version) $Expected.Node
Assert-Version 'pnpm' (& pnpm --version) $Expected.Pnpm
if (-not $env:COVERAGE_TEST_DATABASE_URL) {
    throw 'COVERAGE_TEST_DATABASE_URL must point at a PostgreSQL test database (see infra/dev/setup-database.ps1).'
}
if (-not $env:CI) { $env:CI = 'true' }
$HaveCiDatabase = [bool]($env:COVERAGE_CI_DATABASE_URL -and $env:COVERAGE_CI_ADMIN_DATABASE_URL)
$GitBash = Find-GitBash

# --- Python -------------------------------------------------------------------
Invoke-Step 'uv sync' 'uv' @('sync', '--all-packages', '--locked')
Invoke-Step 'ruff check' 'uv' @('run', '--locked', 'ruff', 'check', '.')
Invoke-Step 'ruff format' 'uv' @('run', '--locked', 'ruff', 'format', '--check', '.')
Invoke-Step 'mypy' 'uv' @('run', '--locked', 'mypy', '.')
Invoke-Step 'pytest' 'uv' @('run', '--locked', 'pytest')
if ($HaveCiDatabase) {
    $saved = @{ Db = $env:COVERAGE_DATABASE_URL; Admin = $env:COVERAGE_ADMIN_DATABASE_URL }
    $env:COVERAGE_DATABASE_URL = $env:COVERAGE_CI_DATABASE_URL
    $env:COVERAGE_ADMIN_DATABASE_URL = $env:COVERAGE_CI_DATABASE_URL
    try {
        Invoke-Step 'alembic upgrade head' 'uv' @('run', '--locked', '--package', 'coverage-db', 'alembic', 'upgrade', 'head')
    }
    finally {
        $env:COVERAGE_DATABASE_URL = $saved.Db
        $env:COVERAGE_ADMIN_DATABASE_URL = $saved.Admin
    }
    if ($GitBash) {
        if (-not $env:COVERAGE_PG_BIN) { $env:COVERAGE_PG_BIN = '/c/Program Files/PostgreSQL/17/bin' }
        Invoke-Step 'backup and restore drill' $GitBash @('infra/ci/restore-drill.sh')
    }
    else {
        Skip-Step 'backup and restore drill' 'Git Bash not found'
    }
}
else {
    Skip-Step 'alembic upgrade head' 'COVERAGE_CI_DATABASE_URL and COVERAGE_CI_ADMIN_DATABASE_URL not set'
    Skip-Step 'backup and restore drill' 'COVERAGE_CI_DATABASE_URL and COVERAGE_CI_ADMIN_DATABASE_URL not set'
}

# --- JavaScript ---------------------------------------------------------------
Invoke-Step 'pnpm install' 'pnpm' @('install', '--frozen-lockfile', '--ignore-scripts')
# No package code runs before this check.
Invoke-Step 'npm denylist' 'pnpm' @('deps:check')
Invoke-Step 'vercel.json headers' 'node' @('infra/vercel/vercel-config.mjs', '--check-committed')
Invoke-Step 'prettier' 'pnpm' @('format:check')
Invoke-Step 'DESIGN.md lint' 'pnpm' @('design:lint')
Invoke-Step 'theme check' 'pnpm' @('--filter', 'web', 'theme:check')
Invoke-Step 'eslint' 'pnpm' @('-r', 'lint')
Invoke-Step 'typecheck' 'pnpm' @('-r', 'typecheck')
Invoke-Step 'web unit tests' 'pnpm' @('--filter', 'web', 'test')
Invoke-Step 'web build' 'pnpm' @('--filter', 'web', 'build')
Invoke-Step 'playwright browsers' 'pnpm' @('--filter', 'web', 'exec', 'playwright', 'install')
Invoke-Step 'web e2e' 'pnpm' @('--filter', 'web', 'e2e')

# --- Dependency vulnerability audits -------------------------------------------
Invoke-Step 'pnpm audit' 'pnpm' @('audit', '--prod')
# uv 0.11.21 marks "uv audit" as experimental; the flag acknowledges that.
Invoke-Step 'uv audit' 'uv' @('audit', '--preview-features', 'audit-command', '--locked')

# --- aff4-forensic harness ----------------------------------------------------
$Harness = Join-Path $RepoRoot 'tools\aff4-forensic-harness'
if (Get-Command cargo -ErrorAction SilentlyContinue) {
    Invoke-Step 'cargo build' 'cargo' @('build', '--locked', '--release') $Harness
    Invoke-Step 'cargo test' 'cargo' @('test', '--locked') $Harness
    Skip-Step 'harness smoke test' 'the harness smoke test runs on Linux (infra/ci/harness-smoke.sh)'
}
else {
    $reason = 'no Rust toolchain on this machine; the Linux CI builds, tests and smoke-tests the harness'
    Skip-Step 'cargo build' $reason
    Skip-Step 'cargo test' $reason
    Skip-Step 'harness smoke test' $reason
}

Write-Summary
Write-Host ''
Write-Host 'CI passed (SKIPPED steps above run in the Linux CI)' -ForegroundColor Green
