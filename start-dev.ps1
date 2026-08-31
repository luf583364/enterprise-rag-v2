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
    [switch]$NoBrowser
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$repositoryRoot = $PSScriptRoot
$apiRoot = Join-Path $repositoryRoot 'apps\api'
$webRoot = Join-Path $repositoryRoot 'apps\web'
$python = Join-Path $apiRoot '.venv\Scripts\python.exe'
$packageJson = Join-Path $webRoot 'package.json'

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
        [Parameter(Mandatory = $true)][string]$Command
    )

    $terminalCommand = "`$host.UI.RawUI.WindowTitle = '$Title'; $Command"
    Start-Process -FilePath 'powershell.exe' -WorkingDirectory $WorkingDirectory -ArgumentList @(
        '-NoExit',
        '-ExecutionPolicy', 'Bypass',
        '-Command', $terminalCommand
    ) | Out-Null
}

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

$apiAlreadyRunning = Test-LocalPortOpen -Port 5100
if ($apiAlreadyRunning) {
    Write-Host 'Backend is already running on 127.0.0.1:5100; keeping the existing process.' -ForegroundColor Yellow
    Wait-ForHttpEndpoint -Uri 'http://127.0.0.1:5100/healthz' -Name 'Backend'
}
else {
    if (-not $SkipMigrations) {
        Write-Host 'Upgrading the local database to Alembic head...' -ForegroundColor Cyan
        Push-Location -LiteralPath $apiRoot
        try {
            & $python -m alembic upgrade head
            if ($LASTEXITCODE -ne 0) {
                throw "Database migration failed with exit code: $LASTEXITCODE"
            }
        }
        finally {
            Pop-Location
        }
    }

    Start-DevelopmentTerminal -Title 'enterprise-rag-v2 API' -WorkingDirectory $apiRoot `
        -Command "& '$python' -m app.main"
    Wait-ForHttpEndpoint -Uri 'http://127.0.0.1:5100/healthz' -Name 'Backend'
}

$webAlreadyRunning = Test-LocalPortOpen -Port 5173
if ($webAlreadyRunning) {
    Write-Host 'Frontend is already running on http://127.0.0.1:5173; keeping the existing process.' -ForegroundColor Yellow
    Wait-ForHttpEndpoint -Uri 'http://127.0.0.1:5173/login' -Name 'Frontend'
}
else {
    $webCommand = "& '$npm' run dev"
    if ($NoBrowser) {
        $webCommand = "`$env:VITE_DEV_NO_OPEN = '1'; $webCommand"
    }
    Start-DevelopmentTerminal -Title 'enterprise-rag-v2 Web' -WorkingDirectory $webRoot `
        -Command $webCommand
    Wait-ForHttpEndpoint -Uri 'http://127.0.0.1:5173/login' -Name 'Frontend'
}

Write-Host ''
Write-Host 'Development environment is running:' -ForegroundColor Green
Write-Host '  Frontend: http://127.0.0.1:5173/login'
Write-Host '  Backend:  http://127.0.0.1:5100/healthz'
