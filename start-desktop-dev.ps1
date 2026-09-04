#requires -Version 5.1

<#
.SYNOPSIS
Start the development-only Electron desktop shell.

.DESCRIPTION
Checks the local Node.js, npm, and Electron installation, then runs the
apps/desktop `npm run dev` command. This script does not install dependencies,
build an installer, request administrator privileges, or create shortcuts.

.PARAMETER ScreenshotDirectory
Optional directory for the launch-ready and desktop-window validation images.
Relative paths are resolved from the repository root.

.PARAMETER ReadyDelayMilliseconds
Optional delay before the desktop shell switches from the ready launcher to
the Vue application. Use -1 to retain the desktop module default.

.EXAMPLE
.\start-desktop-dev.ps1

.EXAMPLE
.\start-desktop-dev.ps1 -ScreenshotDirectory .\artifacts\desktop-screenshots `
    -ReadyDelayMilliseconds 1200
#>

[CmdletBinding()]
param(
    [string]$ScreenshotDirectory,
    [ValidateRange(-1, 10000)]
    [int]$ReadyDelayMilliseconds = -1
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$repositoryRoot = $PSScriptRoot
$desktopRoot = Join-Path $repositoryRoot 'apps\desktop'
$packageJsonPath = Join-Path $desktopRoot 'package.json'
$electronPackagePath = Join-Path $desktopRoot 'node_modules\electron\package.json'
$electronExecutablePath = Join-Path $desktopRoot 'node_modules\electron\dist\electron.exe'

function Resolve-ApplicationCommand {
    param(
        [Parameter(Mandatory = $true)][string]$Name,
        [Parameter(Mandatory = $true)][string]$InstallHint
    )

    $command = Get-Command $Name -CommandType Application -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if ($null -eq $command) {
        throw "$Name was not found. $InstallHint"
    }
    return $command.Source
}

if (-not (Test-Path -LiteralPath $packageJsonPath -PathType Leaf)) {
    throw "Desktop package definition was not found: $packageJsonPath"
}

$node = Resolve-ApplicationCommand -Name 'node.exe' `
    -InstallHint 'Install Node.js, open a new terminal, and try again.'
$npm = Resolve-ApplicationCommand -Name 'npm.cmd' `
    -InstallHint 'Install Node.js with npm, open a new terminal, and try again.'

$packageDefinition = Get-Content -LiteralPath $packageJsonPath -Raw | ConvertFrom-Json
if ([string]::IsNullOrWhiteSpace([string]$packageDefinition.devDependencies.electron)) {
    throw 'apps\desktop\package.json does not declare the Electron development dependency.'
}
if (-not (Test-Path -LiteralPath $electronPackagePath -PathType Leaf) -or
    -not (Test-Path -LiteralPath $electronExecutablePath -PathType Leaf)) {
    throw "Electron is not installed for apps\desktop. Run 'cd apps\desktop; npm install' manually, then try again."
}

$nodeVersion = (& $node --version).Trim()
$npmVersion = (& $npm --version).Trim()
Write-Host "Node.js $nodeVersion and npm $npmVersion are available." -ForegroundColor Green
Write-Host 'Electron dependency is installed.' -ForegroundColor Green

$previousScreenshotDirectory = [Environment]::GetEnvironmentVariable(
    'DHE_DESKTOP_SCREENSHOT_DIR',
    [EnvironmentVariableTarget]::Process
)
$previousReadyDelay = [Environment]::GetEnvironmentVariable(
    'DHE_DESKTOP_READY_DELAY_MS',
    [EnvironmentVariableTarget]::Process
)

try {
    if (-not [string]::IsNullOrWhiteSpace($ScreenshotDirectory)) {
        $resolvedScreenshotDirectory = if ([System.IO.Path]::IsPathRooted($ScreenshotDirectory)) {
            [System.IO.Path]::GetFullPath($ScreenshotDirectory)
        }
        else {
            [System.IO.Path]::GetFullPath((Join-Path $repositoryRoot $ScreenshotDirectory))
        }
        $env:DHE_DESKTOP_SCREENSHOT_DIR = $resolvedScreenshotDirectory
        Write-Host "Validation screenshots: $resolvedScreenshotDirectory" -ForegroundColor Cyan
    }

    if ($ReadyDelayMilliseconds -ge 0) {
        $env:DHE_DESKTOP_READY_DELAY_MS = [string]$ReadyDelayMilliseconds
    }

    Write-Host 'Starting the DHE development desktop client...' -ForegroundColor Cyan
    Push-Location -LiteralPath $desktopRoot
    try {
        & $npm run dev
        if ($LASTEXITCODE -ne 0) {
            throw "Desktop development client exited with code $LASTEXITCODE."
        }
    }
    finally {
        Pop-Location
    }
}
finally {
    [Environment]::SetEnvironmentVariable(
        'DHE_DESKTOP_SCREENSHOT_DIR',
        $previousScreenshotDirectory,
        [EnvironmentVariableTarget]::Process
    )
    [Environment]::SetEnvironmentVariable(
        'DHE_DESKTOP_READY_DELAY_MS',
        $previousReadyDelay,
        [EnvironmentVariableTarget]::Process
    )
}
