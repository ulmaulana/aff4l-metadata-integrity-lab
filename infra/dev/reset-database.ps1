<#
.SYNOPSIS
    Empties the local AFF4-L Coverage Lab database and container files, so
    development or a presentation can start from a clean state.

.DESCRIPTION
    Runs `manage reset-db` (docs/operations/windows-demo.md) against the local
    PostgreSQL 17 service and the local storage directory from .env: every
    table of the `coverage` schema and the job queue is emptied, identities
    restart, and the stored container files are removed. The schema and the
    migration state stay, so the database is at the same migration head
    afterwards. Accounts are removed too, unless -KeepUsers is given.

    This is for the local Offline setup only. The command refuses a database
    that is not on this machine and any storage other than the local
    directory, so it cannot empty Supabase.

    Stop the api and the process loop first (start-demo.ps1 -Stop), or the
    reset waits for their locks and gives up after 10 seconds.

    Configuration values are never printed; only the names of missing or
    invalid settings are. Process environment variables are restored on exit.

.PARAMETER EnvFile
    The settings file. Default: .env at the repository root.

.PARAMETER KeepUsers
    Keep the accounts (usernames, display names, password hashes, roles).
    Sessions end, so everyone signs in again.

.PARAMETER SeedDemo
    Build the public demonstration run set again right after the reset.
    The process loop still has to run its queued runs.

.PARAMETER Force
    Skip the confirmation prompt (you otherwise type RESET).

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File infra\dev\reset-database.ps1

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File infra\dev\reset-database.ps1 -KeepUsers -Force
#>
[CmdletBinding()]
param(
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
if (-not $EnvFile) { $EnvFile = Join-Path $RepoRoot '.env' }
if (-not (Test-Path -LiteralPath $EnvFile -PathType Leaf)) {
    Exit-WithError "Settings file not found: $EnvFile. Copy .env.example and fill it in (docs/operations/windows-demo.md)."
}

# KEY=VALUE lines as python-dotenv reads them (the same reader as start-demo.ps1).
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
    $match = [regex]::Match($Url, '^[a-z+]+://(?:[^@/]*@)?(\[[^\]]+\]|[^:/?]+)')
    if ($match.Success) { return $match.Groups[1].Value.ToLowerInvariant() }
    return ''
}

# --- Checks (the command repeats the local-only check in Python) -------------------
Write-Step 'Checking the local setup'
$problems = New-Object System.Collections.Generic.List[string]

if (-not (Get-Command 'uv' -ErrorAction SilentlyContinue)) { $problems.Add('uv was not found on PATH') }

$service = Get-Service -Name 'postgresql-x64-17' -ErrorAction SilentlyContinue
if ($null -eq $service) { $problems.Add('the Windows service postgresql-x64-17 is not installed') }
elseif ($service.Status -ne 'Running') { $problems.Add("the service postgresql-x64-17 is $($service.Status); start it first (Services, or Start-Service as administrator)") }
else { Write-Host '  PostgreSQL service postgresql-x64-17: Running' }

if (-not (Get-Setting 'COVERAGE_DATABASE_URL')) { $problems.Add("COVERAGE_DATABASE_URL is missing in $(Split-Path -Leaf $EnvFile)") }
if (-not (Get-Setting 'COVERAGE_STORAGE_DIR')) { $problems.Add("COVERAGE_STORAGE_DIR is missing in $(Split-Path -Leaf $EnvFile)") }
$backend = Get-Setting 'COVERAGE_STORAGE_BACKEND'
if ($backend -and $backend -ne 'local') { $problems.Add('COVERAGE_STORAGE_BACKEND must be local; this script never resets Supabase') }
$dbHost = Get-UrlHost (Get-Setting 'COVERAGE_DATABASE_URL')
if ($dbHost -and @('127.0.0.1', 'localhost', '[::1]') -notcontains $dbHost) {
    $problems.Add('COVERAGE_DATABASE_URL must point at 127.0.0.1 or localhost; this script never resets a remote database')
}

if ($problems.Count -gt 0) {
    foreach ($problem in $problems) { Write-Host "  - $problem" -ForegroundColor Red }
    Exit-WithError 'Fix the items above and try again.'
}

if (-not $Force) {
    $scope = if ($KeepUsers) { 'all lab data, queue jobs and stored files (accounts are kept, sessions end)' }
    else { 'all database rows including accounts, queue jobs and stored files' }
    Write-Host ''
    Write-Host "This will clear $scope ($(Split-Path -Leaf $EnvFile))." -ForegroundColor Yellow
    $confirmation = Read-Host 'Type RESET to continue'
    if ($confirmation -cne 'RESET') {
        Write-Host 'Cancelled. Nothing was changed.'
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
    Set-RunEnvironment 'COVERAGE_STORAGE_BACKEND' 'local'

    Write-Step 'Resetting the database and the stored files'
    $argsList = @('run', '--locked', '--package', 'coverage-api', 'python', '-m', 'coverage_api.manage', 'reset-db', '--yes')
    if ($KeepUsers) { $argsList += '--keep-users' }
    if ($SeedDemo) { $argsList += '--seed-demo' }
    Write-Host ('$ uv ' + ($argsList -join ' '))
    & uv @argsList
    if ($LASTEXITCODE -ne 0) { throw "reset-db failed (exit $LASTEXITCODE); its message is printed above" }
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
if ($KeepUsers) {
    Write-Host 'Reset complete. Lab data is empty; accounts were kept and everyone must sign in again.' -ForegroundColor Green
}
else {
    Write-Host 'Reset complete. The database and the stored files are empty; register a new account to begin.' -ForegroundColor Green
}
if ($SeedDemo) { Write-Host 'The demonstration run set was queued; the process loop runs it.' }
