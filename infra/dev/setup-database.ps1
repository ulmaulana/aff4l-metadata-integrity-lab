<#
.SYNOPSIS
    Creates the development role and databases for AFF4-L Coverage Lab on the
    local PostgreSQL 17 Windows service (postgresql-x64-17).

.DESCRIPTION
    Creates, only if they do not exist yet:
      - the login role "coverage"
      - the database "coverage" (development) owned by that role
      - the database "coverage_test" (tests marked "postgres") owned by that role
    Existing databases are never changed, dropped or emptied. An existing role
    keeps its password unless -ResetRolePassword is given.

    The script prompts for the PostgreSQL superuser password; it is kept in
    memory, handed to psql.exe through the PGPASSWORD variable of this process
    only, and removed when the script ends. Passwords never appear on a command
    line.

    At the end it prints the COVERAGE_DATABASE_URL and
    COVERAGE_TEST_DATABASE_URL lines to put into the git-ignored .env file.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File infra\dev\setup-database.ps1

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File infra\dev\setup-database.ps1 -ResetRolePassword
#>
[CmdletBinding()]
param(
    [string] $PsqlPath = 'C:\Program Files\PostgreSQL\17\bin\psql.exe',
    [string] $DbHost = '127.0.0.1',
    [ValidateRange(1, 65535)] [int] $Port = 5432,
    [string] $SuperUser = 'postgres',
    [ValidatePattern('^[a-z_][a-z0-9_]{0,62}$')] [string] $Role = 'coverage',
    [ValidatePattern('^[a-z_][a-z0-9_]{0,62}$')] [string] $Database = 'coverage',
    [ValidatePattern('^[a-z_][a-z0-9_]{0,62}$')] [string] $TestDatabase = 'coverage_test',
    [switch] $ResetRolePassword
)

Set-StrictMode -Version 3.0
$ErrorActionPreference = 'Stop'

if (-not (Test-Path -LiteralPath $PsqlPath -PathType Leaf)) {
    throw "psql.exe not found at '$PsqlPath'. Pass -PsqlPath."
}
if ($Database -eq $TestDatabase) {
    throw 'Database and TestDatabase must differ.'
}

function ConvertTo-PlainText {
    param([Parameter(Mandatory)] [System.Security.SecureString] $Secure)
    $pointer = [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($Secure)
    try {
        return [System.Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer)
    }
    finally {
        [System.Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer)
    }
}

function New-RolePassword {
    $bytes = New-Object byte[] 32
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
    return -join ($bytes | ForEach-Object { $_.ToString('x2') })
}

# Runs SQL (read from standard input by psql) and returns psql's output lines.
function Invoke-Psql {
    param(
        [Parameter(Mandatory)] [string] $User,
        [Parameter(Mandatory)] [string] $Password,
        [Parameter(Mandatory)] [string] $Dbname,
        [Parameter(Mandatory)] [string] $Sql
    )
    $previous = $env:PGPASSWORD
    $env:PGPASSWORD = $Password
    try {
        $output = $Sql | & $PsqlPath --no-psqlrc --quiet --tuples-only --no-align `
            --set ON_ERROR_STOP=1 --host $DbHost --port $Port --username $User --dbname $Dbname
        if ($LASTEXITCODE -ne 0) {
            throw "psql exited with code $LASTEXITCODE (user '$User', database '$Dbname')."
        }
        return $output
    }
    finally {
        $env:PGPASSWORD = $previous
    }
}

# psql reads the script through a pipe; send plain ASCII/UTF-8 without a BOM.
$OutputEncoding = New-Object System.Text.UTF8Encoding $false

$superPassword = ConvertTo-PlainText (Read-Host -AsSecureString "Password for PostgreSQL superuser '$SuperUser' on ${DbHost}:$Port")

$roleExists = (Invoke-Psql -User $SuperUser -Password $superPassword -Dbname 'postgres' -Sql @"
\set role_name '$Role'
SELECT count(*) FROM pg_catalog.pg_roles WHERE rolname = :'role_name';
"@ | Select-Object -Last 1).Trim() -eq '1'

$rolePassword = $null
if (-not $roleExists -or $ResetRolePassword) {
    $entered = ConvertTo-PlainText (Read-Host -AsSecureString "New password for role '$Role' (leave empty to generate one)")
    if ([string]::IsNullOrEmpty($entered)) {
        $rolePassword = New-RolePassword
        $generated = $true
    }
    else {
        $confirm = ConvertTo-PlainText (Read-Host -AsSecureString 'Repeat the password')
        if ($entered -cne $confirm) { throw 'Passwords do not match.' }
        $rolePassword = $entered
        $generated = $false
    }
    # Quote for a psql \set value: double any single quote, refuse backslashes.
    if ($rolePassword.Contains('\')) { throw 'The role password must not contain a backslash.' }
    $quotedPassword = $rolePassword.Replace("'", "''")
}

$statements = New-Object System.Text.StringBuilder
[void]$statements.AppendLine("\set role_name '$Role'")
[void]$statements.AppendLine("\set db_name '$Database'")
[void]$statements.AppendLine("\set test_db_name '$TestDatabase'")
if ($null -ne $rolePassword) {
    [void]$statements.AppendLine("\set role_password '$quotedPassword'")
    [void]$statements.AppendLine("SET password_encryption = 'scram-sha-256';")
    [void]$statements.AppendLine(@"
SELECT format('CREATE ROLE %I LOGIN', :'role_name')
WHERE NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = :'role_name') \gexec
SELECT format('ALTER ROLE %I WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD %L',
              :'role_name', :'role_password') \gexec
"@)
}
[void]$statements.AppendLine(@"
SELECT format('CREATE DATABASE %I OWNER %I TEMPLATE template0 ENCODING %L', :'db_name', :'role_name', 'UTF8')
WHERE NOT EXISTS (SELECT 1 FROM pg_catalog.pg_database WHERE datname = :'db_name') \gexec
SELECT format('CREATE DATABASE %I OWNER %I TEMPLATE template0 ENCODING %L', :'test_db_name', :'role_name', 'UTF8')
WHERE NOT EXISTS (SELECT 1 FROM pg_catalog.pg_database WHERE datname = :'test_db_name') \gexec
SELECT datname || ' owner=' || pg_catalog.pg_get_userbyid(datdba)
FROM pg_catalog.pg_database WHERE datname IN (:'db_name', :'test_db_name') ORDER BY datname;
"@)

Write-Host "Creating missing role/databases on ${DbHost}:$Port ..."
$report = Invoke-Psql -User $SuperUser -Password $superPassword -Dbname 'postgres' -Sql $statements.ToString()
$report | Where-Object { $_ } | ForEach-Object { Write-Host "  $_" }

foreach ($name in @($Database, $TestDatabase)) {
    $owner = ($report | Where-Object { $_ -like "$name owner=*" } | Select-Object -First 1)
    if ($owner -and $owner -ne "$name owner=$Role") {
        Write-Warning "Database '$name' already existed with a different owner and was left unchanged ($owner)."
    }
}

if ($null -ne $rolePassword) {
    # Confirm that the role can sign in to both databases.
    foreach ($name in @($Database, $TestDatabase)) {
        $who = Invoke-Psql -User $Role -Password $rolePassword -Dbname $name -Sql 'SELECT current_user;'
        Write-Host "  signed in to '$name' as $(($who | Select-Object -Last 1).Trim())"
    }
}
$superPassword = $null

$passwordText = '<existing password of role ' + $Role + '>'
if ($null -ne $rolePassword) {
    $passwordText = [System.Uri]::EscapeDataString($rolePassword)
}
Write-Host ''
Write-Host 'Add these lines to the git-ignored .env file at the repository root:'
Write-Host "COVERAGE_DATABASE_URL=postgresql+psycopg://${Role}:$passwordText@${DbHost}:$Port/$Database"
Write-Host "COVERAGE_ADMIN_DATABASE_URL=postgresql+psycopg://${Role}:$passwordText@${DbHost}:$Port/$Database"
Write-Host "COVERAGE_TEST_DATABASE_URL=postgresql+psycopg://${Role}:$passwordText@${DbHost}:$Port/$TestDatabase"
if ($null -ne $rolePassword -and $generated) {
    Write-Host '(The password was generated and is shown only once.)'
}
Write-Host 'Then apply the schema: uv run --package coverage-db alembic upgrade head'
