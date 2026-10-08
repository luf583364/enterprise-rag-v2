@echo off
setlocal EnableExtensions DisableDelayedExpansion

rem One-click C-drive cleaner. Double-click for the interactive menu.
rem A full C: scan reports unfamiliar cache/temp locations, but never auto-deletes them.
rem Usage:
rem   cleanup-c-drive-safe.bat
rem   cleanup-c-drive-safe.bat preview 7
rem   cleanup-c-drive-safe.bat apply 7
rem   cleanup-c-drive-safe.bat deep 1

set "CLEANUP_MODE=%~1"
if not defined CLEANUP_MODE set "CLEANUP_MODE=interactive"
set "CLEANUP_DAYS=%~2"
if not defined CLEANUP_DAYS set "CLEANUP_DAYS=7"
set "CLEANUP_SELF=%~f0"

powershell.exe -NoLogo -NoProfile -Command ^
  "$mode = [string]$env:CLEANUP_MODE; $days = 0;" ^
  "if ($mode -notin @('interactive', 'preview', 'apply', 'deep')) { Write-Host 'Mode must be interactive, preview, apply or deep.' -ForegroundColor Red; exit 2 };" ^
  "if (-not [int]::TryParse($env:CLEANUP_DAYS, [ref]$days) -or $days -lt 1 -or $days -gt 365) { Write-Host 'Retention days must be an integer from 1 to 365.' -ForegroundColor Red; exit 2 };" ^
  "$marker = [char]58 + [char]58 + 'POWERSHELL_PAYLOAD' + [char]58 + [char]58;" ^
  "$source = Get-Content -LiteralPath $env:CLEANUP_SELF -Raw -Encoding UTF8;" ^
  "$offset = $source.LastIndexOf($marker, [StringComparison]::Ordinal);" ^
  "if ($offset -lt 0) { throw 'Embedded cleaner payload is missing.' };" ^
  "$payload = $source.Substring($offset + $marker.Length);" ^
  "& ([scriptblock]::Create($payload)) -Mode $mode -Days $days"

set "CLEANUP_EXIT=%ERRORLEVEL%"
if /I "%CLEANUP_MODE%"=="interactive" pause
if /I "%CLEANUP_MODE%"=="deep" pause
exit /b %CLEANUP_EXIT%

::POWERSHELL_PAYLOAD::
param(
    [ValidateSet('interactive', 'preview', 'apply', 'deep')]
    [string]$Mode = 'interactive',

    [ValidateRange(1, 365)]
    [int]$Days = 7
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$interactiveRun = $Mode -eq 'interactive'
$deepCleanup = $Mode -eq 'deep'

function Test-IsAdministrator {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = [Security.Principal.WindowsPrincipal]::new($identity)
    return $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

if ($interactiveRun) {
    Clear-Host
    $initialDrive = Get-PSDrive -Name C
    Write-Host 'C DRIVE CLEANUP' -ForegroundColor Cyan
    Write-Host "C drive free space: $([math]::Round($initialDrive.Free / 1GB, 2)) GB"
    Write-Host ''
    Write-Host '[1] Safe cleanup (recommended, files older than 7 days)'
    Write-Host '[2] Deep cleanup (files older than 1 day + Windows component cleanup)'
    Write-Host '[3] Scan only (nothing will be deleted)'
    Write-Host '[0] Exit'
    Write-Host ''
    $choice = Read-Host 'Select 0, 1, 2 or 3'
    switch ($choice) {
        '1' { $Mode = 'apply'; $Days = 7 }
        '2' { $Mode = 'deep'; $Days = 1; $deepCleanup = $true }
        '3' { $Mode = 'preview'; $Days = 7 }
        '0' { exit 0 }
        default { Write-Host 'Invalid selection. Nothing was changed.' -ForegroundColor Yellow; exit 2 }
    }
}

if ($deepCleanup -and -not (Test-IsAdministrator)) {
    Write-Host 'Deep cleanup needs administrator permission. Opening the UAC prompt...' -ForegroundColor Yellow
    $arguments = "/d /c `"$($env:CLEANUP_SELF)`" deep $Days"
    Start-Process -FilePath $env:ComSpec -ArgumentList $arguments -Verb RunAs
    exit 0
}

$freeBefore = (Get-PSDrive -Name C).Free
$cutoffUtc = [DateTime]::UtcNow.AddDays(-$Days)
$cDriveRoot = [IO.Path]::GetFullPath('C:\')
$targets = [Collections.Generic.List[object]]::new()
$targetKeys = [Collections.Generic.HashSet[string]]::new(
    [StringComparer]::OrdinalIgnoreCase
)
$scanErrors = [Collections.Generic.List[string]]::new()
$discoveredRoots = [Collections.Generic.List[object]]::new()
$reviewOnlyRoots = [Collections.Generic.List[object]]::new()
$protectedRoots = @(
    'C:\Windows', 'C:\Program Files', 'C:\Program Files (x86)', 'C:\$Recycle.Bin',
    'C:\System Volume Information', 'C:\Recovery', 'C:\Boot', 'C:\EFI', 'C:\PerfLogs'
)
$protectedUserFolders = [Collections.Generic.HashSet[string]]::new(
    [StringComparer]::OrdinalIgnoreCase
)
@('Desktop', 'Downloads', 'Documents', 'Pictures', 'Videos', 'Music', 'OneDrive', 'Favorites',
  'Contacts', 'Links', 'Saved Games', 'Searches') | ForEach-Object { [void]$protectedUserFolders.Add($_) }

function Add-ScanError {
    param([string]$Message)

    # Full-disk discovery commonly encounters protected application locations.
    # Retain a bounded sample of errors so the preview stays useful.
    if ($scanErrors.Count -lt 100) { $scanErrors.Add($Message) }
}

function Add-CleanupTarget {
    param([string]$Path, [string]$Label)

    if ([string]::IsNullOrWhiteSpace($Path)) { return }
    try {
        $fullPath = [IO.Path]::GetFullPath($Path).TrimEnd('\')
    } catch {
        Add-ScanError "Invalid path skipped: $Label"
        return
    }
    if (-not $fullPath.StartsWith($cDriveRoot, [StringComparison]::OrdinalIgnoreCase)) {
        return
    }
    if ($fullPath.Length -le $cDriveRoot.Length -or -not $targetKeys.Add($fullPath)) {
        return
    }
    if (-not (Test-Path -LiteralPath $fullPath -PathType Container)) { return }
    try {
        $rootItem = Get-Item -LiteralPath $fullPath -Force -ErrorAction Stop
    } catch {
        Add-ScanError "Unreadable root skipped: $Label"
        return
    }
    if ($rootItem.Attributes -band [IO.FileAttributes]::ReparsePoint) {
        Add-ScanError "Linked root skipped: $Label"
        return
    }
    $targets.Add([pscustomobject]@{ Path = $fullPath; Label = $Label })
}

function Add-ReviewOnlyRoot {
    param([string]$Path, [string]$Label)

    if ([string]::IsNullOrWhiteSpace($Path)) { return }
    try {
        $fullPath = [IO.Path]::GetFullPath($Path).TrimEnd('\')
    } catch { return }
    if ($fullPath.StartsWith($cDriveRoot, [StringComparison]::OrdinalIgnoreCase) -and
        (Test-Path -LiteralPath $fullPath -PathType Container)) {
        $reviewOnlyRoots.Add([pscustomobject]@{ Path = $fullPath; Label = $Label })
    }
}

function Add-BrowserCacheTargets {
    param([string]$UserDataPath, [string]$BrowserName)

    if (-not (Test-Path -LiteralPath $UserDataPath -PathType Container)) { return }
    try {
        $profiles = @(Get-ChildItem -LiteralPath $UserDataPath -Directory -Force |
            Where-Object { $_.Name -eq 'Default' -or $_.Name -match '^Profile [0-9]+$' })
    } catch {
        Add-ScanError "Browser profiles unavailable: $BrowserName"
        return
    }
    foreach ($profile in $profiles) {
        foreach ($cache in @('Cache', 'Code Cache', 'GPUCache', 'DawnCache', 'GrShaderCache', 'ShaderCache')) {
            Add-CleanupTarget (Join-Path $profile.FullName $cache) "$BrowserName $($profile.Name) $cache"
        }
    }
}

function Add-FirefoxCacheTargets {
    param([string]$ProfilesPath)

    if (-not (Test-Path -LiteralPath $ProfilesPath -PathType Container)) { return }
    try {
        foreach ($profile in Get-ChildItem -LiteralPath $ProfilesPath -Directory -Force) {
            if ($profile.Attributes -band [IO.FileAttributes]::ReparsePoint) { continue }
            Add-CleanupTarget (Join-Path $profile.FullName 'cache2') "Firefox $($profile.Name) cache"
            Add-CleanupTarget (Join-Path $profile.FullName 'startupCache') "Firefox $($profile.Name) startup cache"
        }
    } catch {
        Add-ScanError 'Firefox profiles unavailable'
    }
}

function Test-DiscoveryExcludedPath {
    param([string]$Path)

    foreach ($protected in $protectedRoots) {
        $prefix = $protected.TrimEnd('\') + '\'
        if ($Path.Equals($protected, [StringComparison]::OrdinalIgnoreCase) -or
            $Path.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) { return $true }
    }
    $relative = $Path.Substring($cDriveRoot.Length).TrimStart('\')
    $parts = $relative -split '\\'
    if ($parts.Count -ge 3 -and $parts[0] -eq 'Users' -and $protectedUserFolders.Contains($parts[2])) {
        return $true
    }
    # Tencent/WeChat/Foxmail storage often mixes cache with chat attachments or local mail.
    if ($Path -match '\\(Tencent|WeChat|Weixin|Foxmail)(\\|$)') { return $true }
    return $false
}

function Find-ReviewCacheRootsAcrossCDrive {
    $leafNames = [Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
    @('Cache', 'Code Cache', 'GPUCache', 'Temp', 'Tmp', 'CrashDumps', 'D3DSCache',
      'INetCache', 'SquirrelTemp', 'WebCache', 'ShaderCache') |
        ForEach-Object { [void]$leafNames.Add($_) }
    $skipNames = [Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
    @('.git', 'node_modules', '.venv', 'venv', 'WindowsApps') |
        ForEach-Object { [void]$skipNames.Add($_) }
    $pending = [Collections.Generic.Stack[string]]::new()
    $pending.Push($cDriveRoot)
    $scannedDirectories = 0
    while ($pending.Count -gt 0) {
        $directory = $pending.Pop()
        $scannedDirectories++
        try {
            $entries = @(Get-ChildItem -LiteralPath $directory -Directory -Force -ErrorAction Stop)
        } catch {
            Add-ScanError "Unreadable directory: $directory"
            continue
        }
        foreach ($entry in $entries) {
            $fullPath = [IO.Path]::GetFullPath($entry.FullName)
            if (($entry.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
                (Test-DiscoveryExcludedPath $fullPath) -or $skipNames.Contains($entry.Name)) {
                continue
            }
            if ($leafNames.Contains($entry.Name)) {
                if ($targetKeys.Contains($fullPath)) { continue }
                $discoveredRoots.Add([pscustomobject]@{ Path = $fullPath; Kind = $entry.Name })
                # Discovery only: this location is not added to $targets and can never be deleted.
                continue
            }
            $pending.Push($fullPath)
        }
    }
    return $scannedDirectories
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
Add-CleanupTarget (Join-Path $env:ProgramData 'Microsoft\Windows\WER\ReportArchive') 'Windows error report archive'
Add-CleanupTarget (Join-Path $env:ProgramData 'Microsoft\Windows\WER\ReportQueue') 'Windows error report queue'
Add-CleanupTarget (Join-Path $env:ProgramData 'Microsoft\Windows\WER\Temp') 'Windows error report temporary files'
Add-CleanupTarget (Join-Path $env:SystemRoot 'Minidump') 'Windows minidumps'
Add-CleanupTarget (Join-Path $env:APPDATA 'Microsoft\Teams\Cache') 'Microsoft Teams cache'
Add-CleanupTarget (Join-Path $env:APPDATA 'Microsoft\Teams\Code Cache') 'Microsoft Teams code cache'
Add-CleanupTarget (Join-Path $env:APPDATA 'Microsoft\Teams\GPUCache') 'Microsoft Teams GPU cache'
Add-BrowserCacheTargets (Join-Path $env:LOCALAPPDATA 'Google\Chrome\User Data') 'Chrome'
Add-BrowserCacheTargets (Join-Path $env:LOCALAPPDATA 'Microsoft\Edge\User Data') 'Edge'
Add-BrowserCacheTargets (Join-Path $env:LOCALAPPDATA 'BraveSoftware\Brave-Browser\User Data') 'Brave'
Add-BrowserCacheTargets (Join-Path $env:LOCALAPPDATA 'Tencent\QQBrowser\User Data') 'QQ Browser'
Add-BrowserCacheTargets (Join-Path $env:LOCALAPPDATA '360Chrome\Chrome\User Data') '360 Browser'
Add-FirefoxCacheTargets (Join-Path $env:APPDATA 'Mozilla\Firefox\Profiles')

# These roots are deliberately excluded from automatic deletion. They may contain chat
# attachments or locally synchronized mail, so clean them only from inside the application.
Add-ReviewOnlyRoot (Join-Path $env:USERPROFILE 'Documents\WeChat Files') 'WeChat files'
Add-ReviewOnlyRoot (Join-Path $env:USERPROFILE 'Documents\Tencent Files') 'QQ/Tencent files'
Add-ReviewOnlyRoot (Join-Path $env:APPDATA 'Tencent') 'Tencent application data'
Add-ReviewOnlyRoot (Join-Path $env:LOCALAPPDATA 'Tencent') 'Tencent local application data'
Add-ReviewOnlyRoot (Join-Path $env:APPDATA 'Foxmail') 'Foxmail application data'
Add-ReviewOnlyRoot (Join-Path $env:LOCALAPPDATA 'Foxmail') 'Foxmail local application data'

Write-Host 'Discovering cache and temporary directories across C: ...' -ForegroundColor Cyan
$scannedDirectories = Find-ReviewCacheRootsAcrossCDrive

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
            Add-ScanError "Unreadable directory: $directory"
            continue
        }
        foreach ($entry in $entries) {
            $fullPath = [IO.Path]::GetFullPath($entry.FullName)
            if (-not $fullPath.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) {
                Add-ScanError "Out-of-root entry skipped: $fullPath"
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
Write-Host "Scanned directories across C:: $scannedDirectories"
Write-Host "Automatic cleanup roots: $($targets.Count) explicit locations"
Write-Host 'Discovered locations are review-only and are never added to the deletion list.'
Write-Host ''

if ($discoveredRoots.Count -gt 0) {
    Write-Host "$($discoveredRoots.Count) additional cache/temp directories were found for review only." -ForegroundColor Yellow
    if ($Mode -eq 'preview') {
        $discoveredRoots | Sort-Object Path | Select-Object -First 30 | Format-Table Kind, Path -AutoSize -Wrap
        if ($discoveredRoots.Count -gt 30) { Write-Host "Showing 30 of $($discoveredRoots.Count) review-only locations." }
    } else {
        Write-Host 'They are excluded from automatic deletion. Select Scan only from the main menu to inspect them.'
    }
    Write-Host ''
}
if ($reviewOnlyRoots.Count -gt 0) {
    Write-Host 'Application storage to clean only from within the app (never deleted):' -ForegroundColor Yellow
    $reviewOnlyRoots | Format-Table Label, Path -AutoSize -Wrap
    Write-Host ''
}

if ($candidates.Count -eq 0) {
    Write-Host 'No eligible files found.' -ForegroundColor Green
    if ($scanErrors.Count -gt 0) {
        Write-Host "Skipped/unreadable locations: $($scanErrors.Count)"
    }
    if ($Mode -eq 'preview') { exit 0 }
}

if ($candidates.Count -gt 0) {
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
}

if ($Mode -eq 'preview') {
    Write-Host ''
    Write-Host 'Preview complete. Nothing was deleted.' -ForegroundColor Yellow
    if ($interactiveRun) { Write-Host 'Double-click this file again and select 1 or 2 to clean.' }
    exit 0
}

Write-Host ''
Write-Host 'Close browsers, editors and other applications before continuing.' -ForegroundColor Yellow
$confirmation = if ($interactiveRun -or $deepCleanup) {
    Read-Host 'Enter 1 to confirm cleanup'
} else {
    Read-Host 'Type CLEAN to delete the listed files'
}
$confirmed = if ($interactiveRun -or $deepCleanup) { $confirmation -eq '1' } else { $confirmation -ceq 'CLEAN' }
if (-not $confirmed) {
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

if ($deepCleanup) {
    Write-Host ''
    Write-Host 'Running Windows deep cleanup. This can take several minutes...' -ForegroundColor Cyan
    try {
        $deliveryCommand = Get-Command Delete-DeliveryOptimizationCache -ErrorAction SilentlyContinue
        if ($null -ne $deliveryCommand) {
            Delete-DeliveryOptimizationCache -Force -ErrorAction Stop
            Write-Host 'Delivery Optimization cache cleaned.' -ForegroundColor Green
        }
    } catch {
        Write-Host 'Delivery Optimization cache was busy or unavailable; skipped.' -ForegroundColor Yellow
    }
    try {
        $dism = Start-Process -FilePath "$env:SystemRoot\System32\dism.exe" -ArgumentList @(
            '/Online', '/Cleanup-Image', '/StartComponentCleanup', '/NoRestart'
        ) -Wait -PassThru -WindowStyle Hidden
        if ($dism.ExitCode -eq 0) {
            Write-Host 'Windows component cleanup completed.' -ForegroundColor Green
        } else {
            Write-Host "Windows component cleanup returned code $($dism.ExitCode)." -ForegroundColor Yellow
        }
    } catch {
        Write-Host 'Windows component cleanup could not run; skipped.' -ForegroundColor Yellow
    }
    $hiberfile = Get-Item -LiteralPath 'C:\hiberfil.sys' -Force -ErrorAction SilentlyContinue
    if ($null -ne $hiberfile) {
        $hiberGb = [math]::Round($hiberfile.Length / 1GB, 2)
        Write-Host ''
        Write-Host "Hibernate and Fast Startup currently use about $hiberGb GB on C:." -ForegroundColor Yellow
        $hibernateChoice = Read-Host 'Disable Hibernate/Fast Startup and free this space? Enter 1 for yes, anything else for no'
        if ($hibernateChoice -eq '1') {
            try {
                $powercfg = Start-Process -FilePath "$env:SystemRoot\System32\powercfg.exe" -ArgumentList @(
                    '/hibernate', 'off'
                ) -Wait -PassThru -WindowStyle Hidden
                if ($powercfg.ExitCode -eq 0) {
                    Write-Host "Hibernate disabled; about $hiberGb GB released. Run 'powercfg /hibernate on' as administrator to restore it." -ForegroundColor Green
                } else {
                    Write-Host "Hibernate setting returned code $($powercfg.ExitCode); no change confirmed." -ForegroundColor Yellow
                }
            } catch {
                Write-Host 'Hibernate setting could not be changed; skipped.' -ForegroundColor Yellow
            }
        }
    }
    $recycleChoice = Read-Host 'Empty the C drive Recycle Bin too? Enter 1 for yes, anything else for no'
    if ($recycleChoice -eq '1') {
        try {
            Clear-RecycleBin -DriveLetter C -Force -ErrorAction Stop
            Write-Host 'C drive Recycle Bin emptied.' -ForegroundColor Green
        } catch {
            Write-Host 'Recycle Bin was already empty or unavailable.' -ForegroundColor Yellow
        }
    }
}

$freeAfter = (Get-PSDrive -Name C).Free
Write-Host ''
Write-Host "Deleted: $removedCount files, $([math]::Round($removedBytes / 1MB, 2)) MB" -ForegroundColor Green
Write-Host "C drive free space: $([math]::Round($freeAfter / 1GB, 2)) GB (change: $([math]::Round(($freeAfter - $freeBefore) / 1GB, 2)) GB)" -ForegroundColor Green
Write-Host "Skipped because locked, changed, missing or inaccessible: $skippedCount"
Write-Host 'Deleted files do not go to the Recycle Bin.'
exit 0
