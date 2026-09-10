@echo off
setlocal EnableExtensions DisableDelayedExpansion

rem Safe C-drive cache cleaner. Default mode is preview only.
rem Usage:
rem   cleanup-c-drive-safe.bat
rem   cleanup-c-drive-safe.bat preview 7
rem   cleanup-c-drive-safe.bat apply 7

set "CLEANUP_MODE=%~1"
if not defined CLEANUP_MODE set "CLEANUP_MODE=preview"
set "CLEANUP_DAYS=%~2"
if not defined CLEANUP_DAYS set "CLEANUP_DAYS=7"
set "CLEANUP_SELF=%~f0"

powershell.exe -NoLogo -NoProfile -Command ^
  "$mode = [string]$env:CLEANUP_MODE; $days = 0;" ^
  "if ($mode -notin @('preview', 'apply')) { Write-Host 'Mode must be preview or apply.' -ForegroundColor Red; exit 2 };" ^
  "if (-not [int]::TryParse($env:CLEANUP_DAYS, [ref]$days) -or $days -lt 1 -or $days -gt 365) { Write-Host 'Retention days must be an integer from 1 to 365.' -ForegroundColor Red; exit 2 };" ^
  "$marker = [char]58 + [char]58 + 'POWERSHELL_PAYLOAD' + [char]58 + [char]58;" ^
  "$source = Get-Content -LiteralPath $env:CLEANUP_SELF -Raw;" ^
  "$offset = $source.LastIndexOf($marker, [StringComparison]::Ordinal);" ^
  "if ($offset -lt 0) { throw 'Embedded cleaner payload is missing.' };" ^
  "$payload = $source.Substring($offset + $marker.Length);" ^
  "& ([scriptblock]::Create($payload)) -Mode $mode -Days $days"

set "CLEANUP_EXIT=%ERRORLEVEL%"
if "%~1"=="" pause
exit /b %CLEANUP_EXIT%

::POWERSHELL_PAYLOAD::
param(
    [ValidateSet('preview', 'apply')]
    [string]$Mode = 'preview',

    [ValidateRange(1, 365)]
    [int]$Days = 7
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$cutoffUtc = [DateTime]::UtcNow.AddDays(-$Days)
$cDriveRoot = [IO.Path]::GetFullPath('C:\')
$targets = [Collections.Generic.List[object]]::new()
$targetKeys = [Collections.Generic.HashSet[string]]::new(
    [StringComparer]::OrdinalIgnoreCase
)
$scanErrors = [Collections.Generic.List[string]]::new()

function Add-CleanupTarget {
    param([string]$Path, [string]$Label)

    if ([string]::IsNullOrWhiteSpace($Path)) { return }
    try {
        $fullPath = [IO.Path]::GetFullPath($Path).TrimEnd('\')
    } catch {
        $scanErrors.Add("Invalid path skipped: $Label")
        return
    }
    if (-not $fullPath.StartsWith($cDriveRoot, [StringComparison]::OrdinalIgnoreCase)) {
        return
    }
    if ($fullPath.Length -le $cDriveRoot.Length -or -not $targetKeys.Add($fullPath)) {
        return
    }
    if (-not (Test-Path -LiteralPath $fullPath -PathType Container)) { return }
    $rootItem = Get-Item -LiteralPath $fullPath -Force
    if ($rootItem.Attributes -band [IO.FileAttributes]::ReparsePoint) {
        $scanErrors.Add("Linked root skipped: $Label")
        return
    }
    $targets.Add([pscustomobject]@{ Path = $fullPath; Label = $Label })
}

function Add-BrowserCacheTargets {
    param([string]$UserDataPath, [string]$BrowserName)

    if (-not (Test-Path -LiteralPath $UserDataPath -PathType Container)) { return }
    try {
        $profiles = @(Get-ChildItem -LiteralPath $UserDataPath -Directory -Force |
            Where-Object { $_.Name -eq 'Default' -or $_.Name -match '^Profile [0-9]+$' })
    } catch {
        $scanErrors.Add("Browser profiles unavailable: $BrowserName")
        return
    }
    foreach ($profile in $profiles) {
        Add-CleanupTarget (Join-Path $profile.FullName 'Cache') "$BrowserName $($profile.Name) cache"
        Add-CleanupTarget (Join-Path $profile.FullName 'Code Cache') "$BrowserName $($profile.Name) code cache"
        Add-CleanupTarget (Join-Path $profile.FullName 'GPUCache') "$BrowserName $($profile.Name) GPU cache"
    }
}

Add-CleanupTarget $env:TEMP 'User temporary files'
Add-CleanupTarget (Join-Path $env:LOCALAPPDATA 'Temp') 'Local temporary files'
Add-CleanupTarget (Join-Path $env:LOCALAPPDATA 'CrashDumps') 'Application crash dumps'
Add-CleanupTarget (Join-Path $env:LOCALAPPDATA 'D3DSCache') 'DirectX shader cache'
Add-CleanupTarget (Join-Path $env:LOCALAPPDATA 'Microsoft\Windows\INetCache') 'Windows internet cache'
Add-CleanupTarget (Join-Path $env:SystemRoot 'Temp') 'Windows temporary files'
Add-CleanupTarget (Join-Path $env:APPDATA 'Code\Cache') 'Visual Studio Code cache'
Add-CleanupTarget (Join-Path $env:APPDATA 'Code\CachedData') 'Visual Studio Code cached data'
Add-CleanupTarget (Join-Path $env:APPDATA 'Code\GPUCache') 'Visual Studio Code GPU cache'
Add-CleanupTarget (Join-Path $env:APPDATA 'discord\Cache') 'Discord cache'
Add-CleanupTarget (Join-Path $env:APPDATA 'discord\Code Cache') 'Discord code cache'
Add-CleanupTarget (Join-Path $env:APPDATA 'discord\GPUCache') 'Discord GPU cache'
Add-CleanupTarget (Join-Path $env:LOCALAPPDATA 'pip\Cache') 'Python package download cache'
Add-CleanupTarget (Join-Path $env:LOCALAPPDATA 'npm-cache') 'npm download cache'
Add-BrowserCacheTargets (Join-Path $env:LOCALAPPDATA 'Google\Chrome\User Data') 'Chrome'
Add-BrowserCacheTargets (Join-Path $env:LOCALAPPDATA 'Microsoft\Edge\User Data') 'Edge'

function Get-TargetCandidates {
    param($Target)

    $root = $Target.Path
    $prefix = $root.TrimEnd('\') + '\'
    $pending = [Collections.Generic.Stack[string]]::new()
    $pending.Push($root)
    while ($pending.Count -gt 0) {
        $directory = $pending.Pop()
        try {
            $entries = @(Get-ChildItem -LiteralPath $directory -Force)
        } catch {
            $scanErrors.Add("Unreadable directory: $directory")
            continue
        }
        foreach ($entry in $entries) {
            $fullPath = [IO.Path]::GetFullPath($entry.FullName)
            if (-not $fullPath.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) {
                $scanErrors.Add("Out-of-root entry skipped: $fullPath")
                continue
            }
            if ($entry.Attributes -band [IO.FileAttributes]::ReparsePoint) {
                continue
            }
            if ($entry.PSIsContainer) {
                $pending.Push($fullPath)
                continue
            }
            if ($entry.LastWriteTimeUtc -le $cutoffUtc) {
                [pscustomobject]@{
                    Path = $fullPath
                    Root = $root
                    Label = $Target.Label
                    Length = [long]$entry.Length
                    LastWriteTimeUtc = $entry.LastWriteTimeUtc
                }
            }
        }
    }
}

$candidates = @($targets | ForEach-Object { Get-TargetCandidates $_ })
$totalBytes = [long](($candidates | Measure-Object Length -Sum).Sum)

Write-Host ''
Write-Host 'SAFE C-DRIVE CLEANUP' -ForegroundColor Cyan
Write-Host "Mode: $Mode; retention: $Days days; cutoff (UTC): $($cutoffUtc.ToString('u'))"
Write-Host 'Only explicit temporary and cache locations are included.'
Write-Host ''

if ($candidates.Count -eq 0) {
    Write-Host 'No eligible files found.' -ForegroundColor Green
    if ($scanErrors.Count -gt 0) {
        Write-Host "Skipped/unreadable locations: $($scanErrors.Count)"
    }
    exit 0
}

$candidates |
    Group-Object Label |
    ForEach-Object {
        [pscustomobject]@{
            Location = $_.Name
            Files = $_.Count
            MB = [math]::Round(($_.Group | Measure-Object Length -Sum).Sum / 1MB, 2)
        }
    } |
    Sort-Object MB -Descending |
    Format-Table -AutoSize

Write-Host "Total candidates: $($candidates.Count) files, $([math]::Round($totalBytes / 1MB, 2)) MB"
Write-Host "Skipped/unreadable locations: $($scanErrors.Count)"
Write-Host ''
Write-Host 'Largest candidates (up to 20):'
$candidates |
    Sort-Object Length -Descending |
    Select-Object -First 20 @{Name='MB'; Expression={[math]::Round($_.Length / 1MB, 2)}}, LastWriteTimeUtc, Path |
    Format-Table -AutoSize -Wrap

if ($Mode -eq 'preview') {
    Write-Host ''
    Write-Host 'Preview complete. Nothing was deleted.' -ForegroundColor Yellow
    Write-Host "Run: `"$($env:CLEANUP_SELF)`" apply $Days"
    exit 0
}

Write-Host ''
Write-Host 'Close browsers, editors and other applications before continuing.' -ForegroundColor Yellow
$confirmation = Read-Host 'Type CLEAN to delete the listed files'
if ($confirmation -cne 'CLEAN') {
    Write-Host 'Cancelled. Nothing was deleted.'
    exit 2
}

$removedCount = 0
$removedBytes = [long]0
$skippedCount = 0
foreach ($candidate in $candidates) {
    $handle = $null
    try {
        $current = Get-Item -LiteralPath $candidate.Path -Force
        $fullPath = [IO.Path]::GetFullPath($current.FullName)
        $rootPrefix = $candidate.Root.TrimEnd('\') + '\'
        if (-not $fullPath.StartsWith($rootPrefix, [StringComparison]::OrdinalIgnoreCase)) {
            throw 'Path escaped its approved cache root.'
        }
        if (($current.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
            $current.PSIsContainer -or
            $current.Length -ne $candidate.Length -or
            $current.LastWriteTimeUtc -ne $candidate.LastWriteTimeUtc -or
            $current.LastWriteTimeUtc -gt $cutoffUtc) {
            throw 'File changed after preview.'
        }
        $handle = [IO.File]::Open(
            $fullPath,
            [IO.FileMode]::Open,
            [IO.FileAccess]::ReadWrite,
            [IO.FileShare]::None
        )
        $handle.Dispose()
        $handle = $null
        Remove-Item -LiteralPath $fullPath -Force
        $removedCount++
        $removedBytes += $candidate.Length
    } catch {
        $skippedCount++
    } finally {
        if ($null -ne $handle) { $handle.Dispose() }
    }
}

Write-Host ''
Write-Host "Deleted: $removedCount files, $([math]::Round($removedBytes / 1MB, 2)) MB" -ForegroundColor Green
Write-Host "Skipped because locked, changed, missing or inaccessible: $skippedCount"
Write-Host 'Deleted files do not go to the Recycle Bin.'
exit 0
