#requires -Version 5.1

<#
.SYNOPSIS
Start the enterprise-rag-v2 API and web development servers together.

.DESCRIPTION
Uses the repository's checked-in development conventions:
- API: apps/api/.venv/Scripts/python.exe -m app.main (127.0.0.1:5100)
- Web: npm run dev (127.0.0.1:5173)

The script upgrades the local database to the current Alembic head before it
starts a new API process. Existing listeners are retained instead of being
killed, so running it again is safe.

.EXAMPLE
.\start-dev.ps1

.EXAMPLE
.\start-dev.ps1 -NoBrowser -SkipMigrations
#>

[CmdletBinding()]
param(
    [switch]$SkipMigrations,
    [switch]$NoBrowser,
    [switch]$LauncherMode,
    [switch]$StructuredOutput
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$repositoryRoot = $PSScriptRoot
$apiRoot = Join-Path $repositoryRoot 'apps\api'
$webRoot = Join-Path $repositoryRoot 'apps\web'
$python = Join-Path $apiRoot '.venv\Scripts\python.exe'
$packageJson = Join-Path $webRoot 'package.json'
$launcherEventPrefix = 'DHE_LAUNCHER_EVENT '
$launcherRuntimeRoot = if ([string]::IsNullOrWhiteSpace($env:DHE_RUNTIME_LOG_DIR)) {
    Join-Path ([System.IO.Path]::GetTempPath()) 'enterprise-rag-v2-desktop'
}
else {
    [System.IO.Path]::GetFullPath($env:DHE_RUNTIME_LOG_DIR)
}

if ($LauncherMode) {
    $NoBrowser = $true
    $StructuredOutput = $true
}

if ($StructuredOutput) {
    [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
    $OutputEncoding = [System.Text.UTF8Encoding]::new($false)
}

function Write-LauncherEvent {
    param(
        [Parameter(Mandatory = $true)][string]$State,
        [Parameter(Mandatory = $true)][ValidateSet('running', 'success', 'error')][string]$Status,
        [Parameter(Mandatory = $true)][string]$Message,
        [AllowNull()][string]$Service = $null,
        [AllowNull()][string]$ErrorCode = $null,
        [hashtable]$Metadata = @{}
    )

    if (-not $StructuredOutput) {
        return
    }

    $payload = [ordered]@{
        version = 1
        state = $State
        status = $Status
        message = $Message
        service = if ([string]::IsNullOrWhiteSpace($Service)) { $null } else { $Service }
        error_code = if ([string]::IsNullOrWhiteSpace($ErrorCode)) { $null } else { $ErrorCode }
        timestamp = (Get-Date).ToUniversalTime().ToString('o')
        metadata = $Metadata
    }
    Write-Output ($launcherEventPrefix + ($payload | ConvertTo-Json -Compress -Depth 4))
}

function Test-LocalPortOpen {
    param([Parameter(Mandatory = $true)][int]$Port)

    $client = [System.Net.Sockets.TcpClient]::new()
    try {
        $async = $client.BeginConnect('127.0.0.1', $Port, $null, $null)
        if (-not $async.AsyncWaitHandle.WaitOne(500)) {
            return $false
        }
        $client.EndConnect($async)
        return $true
    }
    catch {
        return $false
    }
    finally {
        $client.Dispose()
    }
}

function Wait-ForHttpEndpoint {
    param(
        [Parameter(Mandatory = $true)][string]$Uri,
        [Parameter(Mandatory = $true)][string]$Name,
        [int]$TimeoutSeconds = 30
    )

    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    do {
        try {
            $response = Invoke-WebRequest -UseBasicParsing -Uri $Uri -TimeoutSec 2
            if ($response.StatusCode -ge 200 -and $response.StatusCode -lt 400) {
                Write-Host "$Name is ready: $Uri" -ForegroundColor Green
                return
            }
        }
        catch {
            # The process can still be starting; its own terminal owns details.
        }
        Start-Sleep -Milliseconds 500
    } while ((Get-Date) -lt $deadline)

    throw "$Name did not become ready within $TimeoutSeconds seconds: $Uri"
}

function Start-DevelopmentTerminal {
    param(
        [Parameter(Mandatory = $true)][string]$Title,
        [Parameter(Mandatory = $true)][string]$WorkingDirectory,
        [Parameter(Mandatory = $true)][string]$Command,
        [Parameter(Mandatory = $true)][ValidateSet('api', 'web')][string]$LogName
    )

    $terminalCommand = if ($LauncherMode) {
        $Command
    }
    else {
        "`$host.UI.RawUI.WindowTitle = '$Title'; $Command"
    }
    if (-not $LauncherMode) {
        $arguments = @(
            '-NoExit',
            '-ExecutionPolicy', 'Bypass',
            '-Command', $terminalCommand
        )
        Start-Process -FilePath 'powershell.exe' -WorkingDirectory $WorkingDirectory `
            -ArgumentList $arguments | Out-Null
        return
    }

    $arguments = @(
        '-NoExit',
        '-NoProfile',
        '-ExecutionPolicy', 'Bypass',
        '-Command', $terminalCommand
    )
    New-Item -ItemType Directory -Path $launcherRuntimeRoot -Force | Out-Null
    $stdoutPath = Join-Path $launcherRuntimeRoot "$LogName.stdout.log"
    $stderrPath = Join-Path $launcherRuntimeRoot "$LogName.stderr.log"
    return Start-Process -FilePath 'powershell.exe' -WorkingDirectory $WorkingDirectory `
        -ArgumentList $arguments -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput $stdoutPath -RedirectStandardError $stderrPath
}

Write-LauncherEvent -State 'CHECKING_ENVIRONMENT' -Status 'running' `
    -Message 'Checking the local development environment.' -Service 'environment'
try {
    if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
        throw "Backend virtual environment not found: $python`nCreate apps\\api\\.venv and install dependencies first."
    }
    if (-not (Test-Path -LiteralPath $packageJson -PathType Leaf)) {
        throw "Frontend package.json not found: $packageJson"
    }

    $npm = Get-Command 'npm.cmd' -CommandType Application -ErrorAction SilentlyContinue |
        Select-Object -First 1 -ExpandProperty Source
    if ([string]::IsNullOrWhiteSpace($npm)) {
        throw 'npm.cmd was not found. Install Node.js and try again.'
    }
}
catch {
    Write-LauncherEvent -State 'ENVIRONMENT_ERROR' -Status 'error' `
        -Message 'The local development environment is incomplete. See the detailed log.' -Service 'environment' `
        -ErrorCode 'ENVIRONMENT_ERROR'
    throw
}
Write-LauncherEvent -State 'CHECKING_ENVIRONMENT' -Status 'success' `
    -Message 'The local development environment check passed.' -Service 'environment'

$apiAlreadyRunning = Test-LocalPortOpen -Port 5100
if ($apiAlreadyRunning) {
    if ($LauncherMode) {
        Write-LauncherEvent -State 'CHECKING_DATABASE' -Status 'running' `
            -Message 'Checking the database revision.' -Service 'database'
        if ($SkipMigrations) {
            Write-LauncherEvent -State 'CHECKING_DATABASE' -Status 'success' `
                -Message 'The database revision check was skipped by explicit request.' -Service 'database' `
                -Metadata @{ skipped = $true }
        }
        else {
            Push-Location -LiteralPath $apiRoot
            try {
                & $python -m alembic current --check-heads
                if ($LASTEXITCODE -ne 0) {
                    Write-LauncherEvent -State 'MIGRATION_ERROR' -Status 'error' `
                        -Message 'The database is not at the current Alembic head. Stop the service and run the migration.' `
                        -Service 'database' -ErrorCode 'MIGRATION_ERROR'
                    throw "Database revision check failed with exit code: $LASTEXITCODE"
                }
            }
            finally {
                Pop-Location
            }
            Write-LauncherEvent -State 'CHECKING_DATABASE' -Status 'success' `
                -Message 'The database revision check passed.' -Service 'database'
        }
    }

    Write-LauncherEvent -State 'STARTING_API' -Status 'success' `
        -Message 'An existing API service was detected and will be reused.' -Service 'api' `
        -Metadata @{ reused = $true; created = $false }
    Write-Host 'Backend is already running on 127.0.0.1:5100; keeping the existing process.' -ForegroundColor Yellow
    Write-LauncherEvent -State 'WAITING_FOR_API' -Status 'running' `
        -Message 'Waiting for the API health check.' -Service 'api'
    try {
        Wait-ForHttpEndpoint -Uri 'http://127.0.0.1:5100/healthz' -Name 'Backend'
    }
    catch {
        Write-LauncherEvent -State 'API_TIMEOUT' -Status 'error' `
            -Message 'The API did not pass its health check before the timeout.' -Service 'api' `
            -ErrorCode 'API_TIMEOUT'
        throw
    }
    Write-LauncherEvent -State 'WAITING_FOR_API' -Status 'success' `
        -Message 'The API service is ready.' -Service 'api' -Metadata @{ reused = $true }
}
else {
    Write-LauncherEvent -State 'CHECKING_DATABASE' -Status 'running' `
        -Message 'Checking the database revision.' -Service 'database'
    if (-not $SkipMigrations) {
        Write-Host 'Upgrading the local database to Alembic head...' -ForegroundColor Cyan
        Push-Location -LiteralPath $apiRoot
        try {
            & $python -m alembic upgrade head
            if ($LASTEXITCODE -ne 0) {
                Write-LauncherEvent -State 'MIGRATION_ERROR' -Status 'error' `
                    -Message 'The database migration failed. See the detailed log.' -Service 'database' `
                    -ErrorCode 'MIGRATION_ERROR'
                throw "Database migration failed with exit code: $LASTEXITCODE"
            }
        }
        finally {
            Pop-Location
        }
    }
    Write-LauncherEvent -State 'CHECKING_DATABASE' -Status 'success' `
        -Message $(if ($SkipMigrations) { 'The database migration was skipped by explicit request.' } else { 'The database is at the current revision.' }) `
        -Service 'database' -Metadata @{ skipped = [bool]$SkipMigrations }

    Write-LauncherEvent -State 'STARTING_API' -Status 'running' `
        -Message 'Starting the API service.' -Service 'api'
    try {
        $apiProcess = Start-DevelopmentTerminal -Title 'enterprise-rag-v2 API' `
            -WorkingDirectory $apiRoot -Command "& '$python' -m app.main" -LogName 'api'
    }
    catch {
        Write-LauncherEvent -State 'API_START_ERROR' -Status 'error' `
            -Message 'The API service process could not be started.' -Service 'api' -ErrorCode 'API_START_ERROR'
        throw
    }
    $apiMetadata = @{ reused = $false; created = $true }
    if ($null -ne $apiProcess) {
        $apiMetadata.process_id = $apiProcess.Id
    }
    Write-LauncherEvent -State 'STARTING_API' -Status 'success' `
        -Message 'The API service process was started.' -Service 'api' -Metadata $apiMetadata
    Write-LauncherEvent -State 'WAITING_FOR_API' -Status 'running' `
        -Message 'Waiting for the API health check.' -Service 'api'
    try {
        Wait-ForHttpEndpoint -Uri 'http://127.0.0.1:5100/healthz' -Name 'Backend'
    }
    catch {
        Write-LauncherEvent -State 'API_TIMEOUT' -Status 'error' `
            -Message 'The API did not pass its health check before the timeout.' -Service 'api' `
            -ErrorCode 'API_TIMEOUT'
        throw
    }
    Write-LauncherEvent -State 'WAITING_FOR_API' -Status 'success' `
        -Message 'The API service is ready.' -Service 'api' -Metadata $apiMetadata
}

$webAlreadyRunning = Test-LocalPortOpen -Port 5173
if ($webAlreadyRunning) {
    Write-LauncherEvent -State 'STARTING_WEB' -Status 'success' `
        -Message 'An existing Web service was detected and will be reused.' -Service 'web' `
        -Metadata @{ reused = $true; created = $false }
    Write-Host 'Frontend is already running on http://127.0.0.1:5173; keeping the existing process.' -ForegroundColor Yellow
    Write-LauncherEvent -State 'WAITING_FOR_WEB' -Status 'running' `
        -Message 'Waiting for the Web page.' -Service 'web'
    try {
        Wait-ForHttpEndpoint -Uri 'http://127.0.0.1:5173/login' -Name 'Frontend'
    }
    catch {
        Write-LauncherEvent -State 'WEB_TIMEOUT' -Status 'error' `
            -Message 'The Web service did not return a page before the timeout.' -Service 'web' `
            -ErrorCode 'WEB_TIMEOUT'
        throw
    }
    Write-LauncherEvent -State 'WAITING_FOR_WEB' -Status 'success' `
        -Message 'The Web page is ready.' -Service 'web' -Metadata @{ reused = $true }
}
else {
    $webCommand = "& '$npm' run dev"
    if ($NoBrowser) {
        $webCommand = "`$env:VITE_DEV_NO_OPEN = '1'; $webCommand"
    }
    Write-LauncherEvent -State 'STARTING_WEB' -Status 'running' `
        -Message 'Starting the Web development service.' -Service 'web'
    try {
        $webProcess = Start-DevelopmentTerminal -Title 'enterprise-rag-v2 Web' `
            -WorkingDirectory $webRoot -Command $webCommand -LogName 'web'
    }
    catch {
        Write-LauncherEvent -State 'WEB_START_ERROR' -Status 'error' `
            -Message 'The Web development service process could not be started.' -Service 'web' -ErrorCode 'WEB_START_ERROR'
        throw
    }
    $webMetadata = @{ reused = $false; created = $true }
    if ($null -ne $webProcess) {
        $webMetadata.process_id = $webProcess.Id
    }
    Write-LauncherEvent -State 'STARTING_WEB' -Status 'success' `
        -Message 'The Web development service process was started.' -Service 'web' -Metadata $webMetadata
    Write-LauncherEvent -State 'WAITING_FOR_WEB' -Status 'running' `
        -Message 'Waiting for the Web page.' -Service 'web'
    try {
        Wait-ForHttpEndpoint -Uri 'http://127.0.0.1:5173/login' -Name 'Frontend'
    }
    catch {
        Write-LauncherEvent -State 'WEB_TIMEOUT' -Status 'error' `
            -Message 'The Web service did not return a page before the timeout.' -Service 'web' `
            -ErrorCode 'WEB_TIMEOUT'
        throw
    }
    Write-LauncherEvent -State 'WAITING_FOR_WEB' -Status 'success' `
        -Message 'The Web page is ready.' -Service 'web' -Metadata $webMetadata
}

Write-LauncherEvent -State 'READY' -Status 'success' `
    -Message 'The development environment is ready.' -Metadata @{ reused = [bool]($apiAlreadyRunning -and $webAlreadyRunning) }

Write-Host ''
Write-Host 'Development environment is running:' -ForegroundColor Green
Write-Host '  Frontend: http://127.0.0.1:5173/login'
Write-Host '  Backend:  http://127.0.0.1:5100/healthz'
