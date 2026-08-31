#requires -Version 5.1

[CmdletBinding()]
param(
    [ValidateSet('preflight', 'record', 'tour')]
    [string]$Target = 'record',

    [ValidateRange(0.001, 1.0)]
    [double]$DwellScale = 1.0,

    [switch]$NoVideo
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$repositoryRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$python = Join-Path $repositoryRoot 'apps\api\.venv\Scripts\python.exe'
$webRoot = Join-Path $repositoryRoot 'apps\web'
$prepared = $false
$locationPushed = $false
$runExitCode = 1
$cleanupExitCode = 0

try {
    if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
        throw 'SHOWCASE_RUN_FAILED:PYTHON_NOT_FOUND'
    }
    if (-not (Test-Path -LiteralPath $webRoot -PathType Container)) {
        throw 'SHOWCASE_RUN_FAILED:WEB_ROOT_NOT_FOUND'
    }
    if ([string]::IsNullOrWhiteSpace($env:SHOWCASE_OPERATOR_USERNAME) -or
        [string]::IsNullOrWhiteSpace($env:SHOWCASE_OPERATOR_PASSWORD)) {
        throw 'SHOWCASE_RUN_FAILED:OPERATOR_CREDENTIALS_REQUIRED'
    }

    $randomBytes = New-Object byte[] 24
    $random = [Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $random.GetBytes($randomBytes)
    }
    finally {
        $random.Dispose()
    }
    $encoded = [Convert]::ToBase64String($randomBytes).TrimEnd('=')
    $password = $encoded.Replace('+', 'A').Replace('/', 'B') + '!Aa1'
    $env:SHOWCASE_USERNAME = 'showcase_{0}' -f $Target
    $env:SHOWCASE_PASSWORD = $password
    $env:SHOWCASE_DISPLAY_NAME = 'admin'
    $env:SHOWCASE_DWELL_SCALE = $DwellScale.ToString(
        [Globalization.CultureInfo]::InvariantCulture
    )
    $env:SHOWCASE_RECORD_VIDEO = if ($NoVideo) { '0' } else { '1' }

    Push-Location -LiteralPath $repositoryRoot
    $locationPushed = $true
    & $python -m scripts.showcase.prepare_showcase_account
    if ($LASTEXITCODE -ne 0) {
        throw 'SHOWCASE_RUN_FAILED:ACCOUNT_PREPARE_FAILED'
    }
    $prepared = $true

    & $python -m scripts.showcase.preflight_showcase --stage record
    if ($LASTEXITCODE -ne 0) {
        throw 'SHOWCASE_RUN_FAILED:PREFLIGHT_FAILED'
    }

    Set-Location -LiteralPath $webRoot
    & npx.cmd playwright test `
        --config playwright.showcase.config.ts `
        --grep ("@{0}" -f $Target) `
        --project showcase-chromium
    $runExitCode = $LASTEXITCODE
}
catch {
    [Console]::Error.WriteLine([string]$_.Exception.Message)
    $runExitCode = 1
}
finally {
    if ($locationPushed) {
        Pop-Location
    }
    if ($prepared) {
        Push-Location -LiteralPath $repositoryRoot
        try {
            & $python -m scripts.showcase.cleanup_showcase_account
            $cleanupExitCode = $LASTEXITCODE
        }
        finally {
            Pop-Location
        }
    }
    Remove-Item Env:\SHOWCASE_PASSWORD -ErrorAction SilentlyContinue
    Remove-Item Env:\SHOWCASE_USERNAME -ErrorAction SilentlyContinue
    Remove-Item Env:\SHOWCASE_DISPLAY_NAME -ErrorAction SilentlyContinue
    Remove-Item Env:\SHOWCASE_DWELL_SCALE -ErrorAction SilentlyContinue
    Remove-Item Env:\SHOWCASE_RECORD_VIDEO -ErrorAction SilentlyContinue
}

if ($cleanupExitCode -ne 0) {
    [Console]::Error.WriteLine('SHOWCASE_RUN_FAILED:ACCOUNT_CLEANUP_FAILED')
    exit 1
}
exit $runExitCode
