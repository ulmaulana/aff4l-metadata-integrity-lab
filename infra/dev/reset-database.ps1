<#
.SYNOPSIS
    Empties the AFF4-L Coverage Lab database and stored files so a demonstration
    can start from a clean, empty state.

.DESCRIPTION
    Clears all application rows, Procrastinate queue tables and stored objects
    (container files, attachments and, unless -KeepUsers is given, the erasure
    ledger) while keeping the migrated Alembic schema intact.

    Supports both Windows demo modes (docs/operations/windows-demo.md):
      Offline   (default) local PostgreSQL 17 service and local storage directory,
                configured in .env.
      Supabase  test Supabase project and Storage bucket, configured in
                .env.supabase.

    Configuration values are never printed; only the names of missing or invalid
    settings are. Process environment variables are restored before exiting.

.PARAMETER Mode
    Offline (default) or Supabase.

.PARAMETER EnvFile
    The settings file. Default: .env (Offline) or .env.supabase (Supabase), at
    the repository root.

.PARAMETER KeepUsers
    Keep accounts, active sessions, sign-in states and the erasure ledger while
    clearing all containers, mutations, runs, run sets, demo data and files.

.PARAMETER SeedDemo
    Rebuild the public demonstration run set immediately after clearing the
    database. Without this switch the database stays completely empty.

.PARAMETER Force
    Skip the interactive confirmation prompt.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File infra\dev\reset-database.ps1

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File infra\dev\reset-database.ps1 -Force

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File infra\dev\reset-database.ps1 -KeepUsers -Force
#>
[CmdletBinding()]
param(
    [ValidateSet('Offline', 'Supabase')] [string] $Mode = 'Offline',
    [string] $EnvFile,
    [switch] $KeepUsers,
    [switch] $SeedDemo,
    [switch] $Force
)

Set-StrictMode -Version 3.0
$ErrorActionPreference = 'Stop'

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path

function Write-Step([string] $Text) { Write-Host ''; Write-Host "== $Text ==" -ForegroundColor Cyan }
function Exit-WithError([string] $Text) { Write-Host "ERROR: $Text" -ForegroundColor Red; exit 1 }

# --- Settings file ----------------------------------------------------------------
if (-not $EnvFile) {
    if ($Mode -eq 'Offline') { $EnvFile = Join-Path $RepoRoot '.env' }
    else { $EnvFile = Join-Path $RepoRoot '.env.supabase' }
}
if (-not (Test-Path -LiteralPath $EnvFile -PathType Leaf)) {
    Exit-WithError "Settings file not found: $EnvFile. Copy .env.example and fill it in (docs/operations/windows-demo.md)."
}

function Read-EnvFile([string] $Path) {
    $values = [ordered]@{}
    foreach ($raw in Get-Content -LiteralPath $Path) {
        $line = $raw.Trim()
        if ($line -eq '' -or $line.StartsWith('#')) { continue }
        if ($line.StartsWith('export ')) { $line = $line.Substring(7).TrimStart() }
        $index = $line.IndexOf('=')
        if ($index -lt 1) { continue }
        $key = $line.Substring(0, $index).Trim()
        $value = $line.Substring($index + 1).Trim()
        if ($value.Length -ge 2 -and (($value[0] -eq '"' -and $value[-1] -eq '"') -or ($value[0] -eq "'" -and $value[-1] -eq "'"))) {
            $value = $value.Substring(1, $value.Length - 2)
        }
        else {
            $value = ($value -replace '\s+#.*$', '').Trim()
        }
        $values[$key] = $value
    }
    return $values
}

$Settings = Read-EnvFile $EnvFile
function Get-Setting([string] $Key) {
    if ($Settings.Contains($Key)) { return [string]$Settings[$Key] }
    return ''
}

function Get-UrlHost([string] $Url) {
    $match = [regex]::Match($Url, '^[a-z+]+://(?:[^@/]*@)?([^:/?]+)')
    if ($match.Success) { return $match.Groups[1].Value.ToLowerInvariant() }
    return ''
}

# --- Prerequisites ----------------------------------------------------------------
Write-Step "Checking environment ($Mode mode)"
$problems = New-Object System.Collections.Generic.List[string]

if (-not (Get-Command 'uv' -ErrorAction SilentlyContinue)) {
    $problems.Add('uv was not found on PATH')
}

if ($Mode -eq 'Offline') {
    $service = Get-Service -Name 'postgresql-x64-17' -ErrorAction SilentlyContinue
    if ($null -eq $service) { $problems.Add('the Windows service postgresql-x64-17 is not installed') }
    elseif ($service.Status -ne 'Running') { $problems.Add("the service postgresql-x64-17 is $($service.Status); start it first (Services, or Start-Service as administrator)") }
    else { Write-Host '  PostgreSQL service postgresql-x64-17: Running' }

    if (-not (Get-Setting 'COVERAGE_DATABASE_URL')) { $problems.Add("COVERAGE_DATABASE_URL is missing in $(Split-Path -Leaf $EnvFile)") }
    if (-not (Get-Setting 'COVERAGE_STORAGE_DIR')) { $problems.Add("COVERAGE_STORAGE_DIR is missing in $(Split-Path -Leaf $EnvFile)") }
    $backend = Get-Setting 'COVERAGE_STORAGE_BACKEND'
    if ($backend -and $backend -ne 'local') { $problems.Add('COVERAGE_STORAGE_BACKEND must be local in Offline mode') }
    $dbHost = Get-UrlHost (Get-Setting 'COVERAGE_DATABASE_URL')
    if ($dbHost -and $dbHost -ne '127.0.0.1' -and $dbHost -ne 'localhost') {
        $problems.Add('Offline mode uses the local PostgreSQL service: COVERAGE_DATABASE_URL must point at 127.0.0.1 or localhost')
    }
}
else {
    foreach ($key in @('COVERAGE_DATABASE_URL', 'COVERAGE_SUPABASE_URL', 'COVERAGE_SUPABASE_SERVICE_KEY', 'COVERAGE_STORAGE_BUCKET')) {
        if (-not (Get-Setting $key)) { $problems.Add("$key is missing in $(Split-Path -Leaf $EnvFile)") }
    }
    if ((Get-Setting 'COVERAGE_STORAGE_BACKEND') -ne 'supabase') {
        $problems.Add('COVERAGE_STORAGE_BACKEND must be supabase in Supabase mode')
    }
}

if ($problems.Count -gt 0) {
    foreach ($problem in $problems) { Write-Host "  - $problem" -ForegroundColor Red }
    Exit-WithError 'Fix the items above and try again.'
}

if (-not $Force) {
    $scope = if ($KeepUsers) { 'all containers, mutations, runs, run sets, queue jobs and stored files (keeping accounts and sessions)' }
    else { 'all database rows, queue jobs and stored files' }
    Write-Host ''
    Write-Host "This will clear $scope in $Mode mode ($(Split-Path -Leaf $EnvFile))." -ForegroundColor Yellow
    $confirmation = Read-Host 'Type RESET to continue'
    if ($confirmation -cne 'RESET') {
        Write-Host 'Cancelled.'
        exit 0
    }
}

# --- Environment for this run (restored in finally) --------------------------------
$Saved = @{}
function Set-RunEnvironment([string] $Key, [string] $Value) {
    if (-not $Saved.ContainsKey($Key)) { $Saved[$Key] = [Environment]::GetEnvironmentVariable($Key, 'Process') }
    [Environment]::SetEnvironmentVariable($Key, $Value, 'Process')
}
function Restore-Environment {
    foreach ($key in $Saved.Keys) { [Environment]::SetEnvironmentVariable($key, $Saved[$key], 'Process') }
}

$failed = $false
Push-Location $RepoRoot
try {
    foreach ($key in $Settings.Keys) { Set-RunEnvironment $key ([string]$Settings[$key]) }
    if ($Mode -eq 'Offline') { Set-RunEnvironment 'COVERAGE_STORAGE_BACKEND' 'local' }

    Write-Step 'Resetting database and storage'
    $argsList = @('run', '--locked', '--package', 'coverage-api', 'python', '-m', 'coverage_api.manage', 'reset-db', '--yes')
    if ($KeepUsers) { $argsList += '--keep-users' }
    if ($SeedDemo) { $argsList += '--seed-demo' }
    Write-Host ('$ uv ' + ($argsList -join ' '))
    & uv @argsList
    if ($LASTEXITCODE -ne 0) { throw "reset-db failed (exit $LASTEXITCODE)" }
}
catch {
    Write-Host "ERROR: $($_.Exception.Message)" -ForegroundColor Red
    $failed = $true
}
finally {
    Restore-Environment
    Pop-Location
}
if ($failed) { exit 1 }

Write-Host ''
if ($SeedDemo) {
    Write-Host "Database reset complete ($Mode mode) with a fresh public demonstration run set." -ForegroundColor Green
}
elseif ($KeepUsers) {
    Write-Host "Database reset complete ($Mode mode). Lab data is empty; accounts and sessions were kept." -ForegroundColor Green
}
else {
    Write-Host "Database reset complete ($Mode mode). The database and storage are now empty." -ForegroundColor Green
}
