<#
.SYNOPSIS
    Starts (or stops) AFF4-L Coverage Lab locally on Windows for the course
    presentation and for feature tests before a Vercel deployment.

.DESCRIPTION
    Two modes (docs/operations/windows-demo.md):

      Offline   (default, the presentation) the local PostgreSQL 17 service,
                container files in a local directory (COVERAGE_STORAGE_BACKEND=local),
                settings from .env.
      Supabase  the real Supabase project: the api connects through the
                transaction pooler as on Vercel, migrations use the session
                pooler (COVERAGE_ADMIN_DATABASE_URL), Storage is the private
                bucket and the web is built with VITE_COVERAGE_STORAGE_ORIGIN,
                so uploads go to signed URLs. Settings from .env.supabase.

    Both modes run the same three processes, each in its own window:
      api           uvicorn coverage_api.main:app on 127.0.0.1:8000
      process loop  python -m coverage_api.manage process-loop (what pg_cron
                    triggers on Vercel)
      web           vite preview on http://localhost:4173, which proxies /api
                    to the api, so the browser sees one origin

    Before starting, unless -SkipSetup is given, it runs:
      uv sync --all-packages --locked
      pnpm install --frozen-lockfile --ignore-scripts
      pnpm deps:check                  (before any npm package code runs)
      alembic upgrade head             (uv run --package coverage-db)
      manage seed-demo                 (the public demo run set)
      pnpm --filter web build

    Verifiers run inside the api process: every run is recorded as not
    sandboxed (sandboxed: false), as on Vercel (ADR 0006).

    Configuration values are never printed; only the names of missing or
    invalid settings are. The variables are set for the started processes only
    and removed from this console again afterwards.

.PARAMETER Mode
    Offline (default) or Supabase.

.PARAMETER EnvFile
    The settings file. Default: .env (Offline) or .env.supabase (Supabase),
    at the repository root. Both are git-ignored.

.PARAMETER SkipSetup
    Start the processes without the sync, install, migrate, seed and build steps.

.PARAMETER Clean
    Offline mode only. After the migrations (or at once with -SkipSetup), empty
    the database and the stored files (manage reset-db) instead of seeding the
    demonstration run set, so the application opens empty. Asks no question:
    use it deliberately.

.PARAMETER KeepUsers
    With -Clean only: keep the accounts (sessions end).

.PARAMETER NoSeed
    Skip seeding the demonstration run set during setup, without clearing.

.PARAMETER OpenBrowser
    Open http://localhost:4173 when everything is up.

.PARAMETER Stop
    Stop every process started by this script (all three windows).

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File infra\dev\start-demo.ps1

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File infra\dev\start-demo.ps1 -Clean -KeepUsers

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File infra\dev\start-demo.ps1 -Mode Supabase

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File infra\dev\start-demo.ps1 -Stop
#>
[CmdletBinding()]
param(
    [ValidateSet('Offline', 'Supabase')] [string] $Mode = 'Offline',
    [string] $EnvFile,
    [switch] $SkipSetup,
    [switch] $Clean,
    [switch] $KeepUsers,
    [switch] $NoSeed,
    [switch] $OpenBrowser,
    [switch] $Stop
)

Set-StrictMode -Version 3.0
$ErrorActionPreference = 'Stop'

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$StateDir = Join-Path $env:LOCALAPPDATA 'coverage-lab-demo'
$StateFile = Join-Path $StateDir 'processes.json'
$ApiHealth = 'http://127.0.0.1:8000/api/health'
$WebUrl = 'http://localhost:4173'
$Wanted = @{ Uv = '0.11.21'; NodePrefix = 'v24.21.'; Pnpm = '10.19.0' }

function Write-Step([string] $Text) { Write-Host ''; Write-Host "== $Text ==" -ForegroundColor Cyan }
function Exit-WithError([string] $Text) { Write-Host "ERROR: $Text" -ForegroundColor Red; exit 1 }

# --- Stop ---------------------------------------------------------------------
function Get-DemoState {
    if (-not (Test-Path -LiteralPath $StateFile)) { return @() }
    return @(Get-Content -LiteralPath $StateFile -Raw | ConvertFrom-Json)
}

function Stop-DemoProcesses {
    # @() because PowerShell returns an empty array from a function as $null.
    $entries = @(Get-DemoState)
    if ($entries.Count -eq 0) {
        Write-Host 'No demo processes are recorded.'
        return
    }
    foreach ($entry in $entries) {
        $process = Get-Process -Id $entry.Pid -ErrorAction SilentlyContinue
        if ($null -ne $process) {
            # /T ends the whole tree: uv, uvicorn, python and node children.
            & taskkill.exe /PID $entry.Pid /T /F | Out-Null
            Write-Host "Stopped $($entry.Name) (process $($entry.Pid))."
        }
        else {
            Write-Host "$($entry.Name) (process $($entry.Pid)) was not running."
        }
    }
    Remove-Item -LiteralPath $StateFile -Force
}

if ($Stop) {
    Stop-DemoProcesses
    exit 0
}

if ($KeepUsers -and -not $Clean) { Exit-WithError '-KeepUsers can only be used together with -Clean.' }
if ($Clean -and $Mode -ne 'Offline') { Exit-WithError '-Clean works in Offline mode only; it never empties a Supabase project.' }

# --- Settings file ----------------------------------------------------------------
if (-not $EnvFile) {
    if ($Mode -eq 'Offline') { $EnvFile = Join-Path $RepoRoot '.env' }
    else { $EnvFile = Join-Path $RepoRoot '.env.supabase' }
}
if (-not (Test-Path -LiteralPath $EnvFile -PathType Leaf)) {
    Exit-WithError "Settings file not found: $EnvFile. Copy .env.example and fill it in (docs/operations/windows-demo.md)."
}

# KEY=VALUE lines as python-dotenv reads them: comments, blank lines, optional
# quotes, and " # comment" after an unquoted value.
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

# --- Prerequisites ------------------------------------------------------------------
Write-Step "Prerequisites ($Mode mode)"
$problems = New-Object System.Collections.Generic.List[string]

function Get-ToolOutput([string] $Command, [string[]] $Arguments) {
    if (-not (Get-Command $Command -ErrorAction SilentlyContinue)) { return $null }
    $output = & $Command @Arguments 2>$null
    if ($LASTEXITCODE -ne 0) { return $null }
    return ([string]($output | Select-Object -First 1)).Trim()
}

$uv = Get-ToolOutput 'uv' @('--version')
if ($null -eq $uv -or ($uv -split ' ')[1] -ne $Wanted.Uv) { $problems.Add("uv $($Wanted.Uv) is required (found: $uv)") }
else { Write-Host "  $uv" }
$node = Get-ToolOutput 'node' @('--version')
if ($null -eq $node -or -not $node.StartsWith($Wanted.NodePrefix)) { $problems.Add("Node.js 24.21 is required (found: $node)") }
else { Write-Host "  Node.js $node" }
$pnpm = Get-ToolOutput 'pnpm' @('--version')
if ($pnpm -ne $Wanted.Pnpm) { $problems.Add("pnpm $($Wanted.Pnpm) is required (found: $pnpm)") }
else { Write-Host "  pnpm $pnpm" }

$openssl = Get-Setting 'COVERAGE_OPENSSL'
if (-not $openssl) { $openssl = 'openssl' }
$opensslVersion = Get-ToolOutput $openssl @('version')
if ($null -eq $opensslVersion) { $problems.Add('the openssl command line was not found; set COVERAGE_OPENSSL or add it to PATH') }
else { Write-Host "  $opensslVersion" }

if ($Mode -eq 'Offline') {
    # Only the status is read; this script never starts or changes the service.
    $service = Get-Service -Name 'postgresql-x64-17' -ErrorAction SilentlyContinue
    if ($null -eq $service) { $problems.Add('the Windows service postgresql-x64-17 is not installed') }
    elseif ($service.Status -ne 'Running') { $problems.Add("the service postgresql-x64-17 is $($service.Status); start it first (Services, or Start-Service as administrator)") }
    else { Write-Host '  PostgreSQL service postgresql-x64-17: Running' }
}

foreach ($port in @(8000, 4173)) {
    $listener = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
    if ($null -ne $listener) { $problems.Add("port $port is already in use (another demo? run -Stop)") }
}
$running = @(Get-DemoState | Where-Object { $null -ne (Get-Process -Id $_.Pid -ErrorAction SilentlyContinue) })
if ($running.Count -gt 0) { $problems.Add('demo processes from an earlier start are still running; run -Stop first') }

# --- Settings check (names only, never values) ----------------------------------------
function Test-Required([string[]] $Keys) {
    foreach ($key in $Keys) {
        if (-not (Get-Setting $key)) { $problems.Add("$key is missing in $(Split-Path -Leaf $EnvFile)") }
    }
}
function Get-UrlPort([string] $Url) {
    $match = [regex]::Match($Url, '^[a-z+]+://[^/]*:(\d+)/')
    if ($match.Success) { return [int]$match.Groups[1].Value }
    return 5432
}
function Get-UrlHost([string] $Url) {
    $match = [regex]::Match($Url, '^[a-z+]+://(?:[^@/]*@)?([^:/?]+)')
    if ($match.Success) { return $match.Groups[1].Value.ToLowerInvariant() }
    return ''
}

Test-Required @('COVERAGE_DATABASE_URL', 'COVERAGE_PUBLIC_URL')
if ((Get-Setting 'COVERAGE_PUBLIC_URL') -and (Get-Setting 'COVERAGE_PUBLIC_URL').TrimEnd('/') -ne $WebUrl) {
    $problems.Add("COVERAGE_PUBLIC_URL must be $WebUrl (the web preview origin, which the api requires as the Origin of every form)")
}
if ($Settings.Contains('COVERAGE_RUNNER_SOCKET')) { $problems.Add('COVERAGE_RUNNER_SOCKET is obsolete (ADR 0006); remove it') }

$backend = (Get-Setting 'COVERAGE_STORAGE_BACKEND')
if ($Mode -eq 'Offline') {
    if ($backend -and $backend -ne 'local') { $problems.Add('COVERAGE_STORAGE_BACKEND must be local in Offline mode') }
    Test-Required @('COVERAGE_STORAGE_DIR')
    $dbHost = Get-UrlHost (Get-Setting 'COVERAGE_DATABASE_URL')
    if ($dbHost -and $dbHost -ne '127.0.0.1' -and $dbHost -ne 'localhost') {
        $problems.Add('Offline mode uses the local PostgreSQL service: COVERAGE_DATABASE_URL must point at 127.0.0.1 or localhost')
    }
    $storageOrigin = ''
}
else {
    Test-Required @('COVERAGE_ADMIN_DATABASE_URL', 'COVERAGE_SUPABASE_URL', 'COVERAGE_SUPABASE_SERVICE_KEY', 'COVERAGE_STORAGE_BUCKET', 'VITE_COVERAGE_STORAGE_ORIGIN')
    if ($backend -ne 'supabase') { $problems.Add('COVERAGE_STORAGE_BACKEND must be supabase in Supabase mode') }
    if ((Get-Setting 'COVERAGE_DATABASE_URL') -and (Get-UrlPort (Get-Setting 'COVERAGE_DATABASE_URL')) -ne 6543) {
        $problems.Add('COVERAGE_DATABASE_URL must use the transaction pooler (port 6543), as the Vercel function does')
    }
    if ((Get-Setting 'COVERAGE_ADMIN_DATABASE_URL') -and (Get-UrlPort (Get-Setting 'COVERAGE_ADMIN_DATABASE_URL')) -ne 5432) {
        $problems.Add('COVERAGE_ADMIN_DATABASE_URL must use the session pooler (port 5432)')
    }
    $storageOrigin = (Get-Setting 'VITE_COVERAGE_STORAGE_ORIGIN').TrimEnd('/')
    if ($storageOrigin -and (Get-Setting 'COVERAGE_SUPABASE_URL').TrimEnd('/') -ne $storageOrigin) {
        $problems.Add('VITE_COVERAGE_STORAGE_ORIGIN must equal COVERAGE_SUPABASE_URL (the project origin)')
    }
}
$obsolete = @('COVERAGE_GITHUB_CLIENT_ID', 'COVERAGE_GITHUB_CLIENT_SECRET', 'COVERAGE_GOOGLE_CLIENT_ID', 'COVERAGE_GOOGLE_CLIENT_SECRET', 'COVERAGE_ADMIN_SUBJECTS') | Where-Object { $Settings.Contains($_) }
if ($obsolete) {
    Write-Host "  NOTE: $($obsolete -join ', ') are no longer used (local accounts, ADR 0007) and are ignored; remove them from $(Split-Path -Leaf $EnvFile)." -ForegroundColor Yellow
}

if ($problems.Count -gt 0) {
    foreach ($problem in $problems) { Write-Host "  - $problem" -ForegroundColor Red }
    Exit-WithError 'Fix the items above and start again.'
}
Write-Host "  Settings from $(Split-Path -Leaf $EnvFile): complete"

# --- Environment for this run (restored in finally) ----------------------------------
$Saved = @{}
function Set-RunEnvironment([string] $Key, [string] $Value) {
    if (-not $Saved.ContainsKey($Key)) { $Saved[$Key] = [Environment]::GetEnvironmentVariable($Key, 'Process') }
    [Environment]::SetEnvironmentVariable($Key, $Value, 'Process')
}
function Restore-Environment {
    foreach ($key in $Saved.Keys) { [Environment]::SetEnvironmentVariable($key, $Saved[$key], 'Process') }
}

function Invoke-Checked([string] $Name, [string] $Command, [string[]] $Arguments) {
    Write-Step $Name
    Write-Host ("$ " + $Command + ' ' + ($Arguments -join ' '))
    & $Command @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Name failed (exit $LASTEXITCODE)" }
}

function Start-DemoWindow([string] $Name, [string] $CommandLine) {
    $title = "AFF4-L Coverage Lab ($Mode): $Name"
    $script = "`$Host.UI.RawUI.WindowTitle = '$title'; $CommandLine"
    $process = Start-Process -FilePath 'powershell.exe' -WorkingDirectory $RepoRoot -PassThru `
        -ArgumentList @('-NoExit', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', $script)
    Write-Host "  started $Name (process $($process.Id))"
    return [pscustomobject]@{ Name = $Name; Pid = $process.Id }
}

function Wait-Http([string] $Url, [int] $Seconds) {
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $deadline) {
        try {
            $response = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 3
            if ($response.StatusCode -eq 200) { return $true }
        }
        catch { Start-Sleep -Milliseconds 1000 }
    }
    return $false
}

$started = New-Object System.Collections.Generic.List[object]
$failed = $false
Push-Location $RepoRoot
try {
    foreach ($key in $Settings.Keys) { Set-RunEnvironment $key ([string]$Settings[$key]) }
    if ($Mode -eq 'Offline') { Set-RunEnvironment 'COVERAGE_STORAGE_BACKEND' 'local' }
    # The web build reads this one; empty keeps uploads on the local origin.
    Set-RunEnvironment 'VITE_COVERAGE_STORAGE_ORIGIN' $storageOrigin

    $resetArgs = @('run', '--locked', '--package', 'coverage-api', 'python', '-m', 'coverage_api.manage', 'reset-db', '--yes')
    if ($KeepUsers) { $resetArgs += '--keep-users' }

    if (-not $SkipSetup) {
        Invoke-Checked 'Python dependencies' 'uv' @('sync', '--all-packages', '--locked')
        Invoke-Checked 'JavaScript dependencies (no install scripts)' 'pnpm' @('install', '--frozen-lockfile', '--ignore-scripts')
        Invoke-Checked 'npm denylist check' 'pnpm' @('deps:check')
        Invoke-Checked 'Database migrations' 'uv' @('run', '--locked', '--package', 'coverage-db', 'alembic', 'upgrade', 'head')
        if ($Clean) {
            Invoke-Checked 'Resetting the database to an empty state' 'uv' $resetArgs
        }
        elseif (-not $NoSeed) {
            Invoke-Checked 'Public demo run set' 'uv' @('run', '--locked', '--package', 'coverage-api', 'python', '-m', 'coverage_api.manage', 'seed-demo')
        }
        Invoke-Checked 'Web build' 'pnpm' @('--filter', 'web', 'build')
    }
    elseif ($Clean) {
        Invoke-Checked 'Resetting the database to an empty state' 'uv' $resetArgs
    }

    Write-Step 'Starting the api, the process loop and the web'
    $started.Add((Start-DemoWindow 'api' 'uv run --locked --package coverage-api uvicorn coverage_api.main:app --host 127.0.0.1 --port 8000'))
    $started.Add((Start-DemoWindow 'process loop' 'uv run --locked --package coverage-api python -m coverage_api.manage process-loop'))
    $started.Add((Start-DemoWindow 'web' 'pnpm --filter web preview --host 127.0.0.1 --port 4173 --strictPort'))
    New-Item -ItemType Directory -Force -Path $StateDir | Out-Null
    ConvertTo-Json -InputObject @($started.ToArray()) | Set-Content -LiteralPath $StateFile -Encoding utf8

    Write-Step 'Waiting for the api and the web'
    if (-not (Wait-Http $ApiHealth 90)) { throw "the api did not answer at $ApiHealth; see its window" }
    Write-Host "  api healthy: $ApiHealth"
    if (-not (Wait-Http 'http://127.0.0.1:4173/' 60)) { throw 'the web preview did not answer on port 4173; see its window' }
    Write-Host "  web ready: $WebUrl"
}
catch {
    Write-Host "ERROR: $($_.Exception.Message)" -ForegroundColor Red
    if ($started.Count -gt 0) {
        ConvertTo-Json -InputObject @($started.ToArray()) | Set-Content -LiteralPath $StateFile -Encoding utf8
        Write-Host 'Stopping what was started...'
        Stop-DemoProcesses
    }
    $failed = $true
}
finally {
    Restore-Environment
    Pop-Location
}
if ($failed) { exit 1 }

Write-Host ''
Write-Host "AFF4-L Coverage Lab is running in $Mode mode: $WebUrl" -ForegroundColor Green
Write-Host 'Runs are executed inside the api process and recorded as not sandboxed (sandboxed: false).'
Write-Host 'Accounts: register in the browser. Give an account the admin role with:'
Write-Host '  uv run --package coverage-api python -m coverage_api.manage set-admin <username>'
Write-Host 'Stop everything with: powershell -ExecutionPolicy Bypass -File infra\dev\start-demo.ps1 -Stop'
if ($OpenBrowser) { Start-Process $WebUrl }
