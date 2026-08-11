#requires -Version 5.1

[CmdletBinding()]
param()

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$downloadUrl = 'https://www.gyan.dev/ffmpeg/builds/packages/ffmpeg-9.0-essentials_build.zip'
$expectedArchiveSha256 = 'e6b54767a6065919048f1a098eb27211ca4e12b4348a05d88777a5855d0b6e71'

$repositoryRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$targetRoot = Join-Path $repositoryRoot '.tools\ffmpeg\9.0'
$targetParent = Split-Path -Parent $targetRoot
$markerName = '.source.sha256'

function Stop-Bootstrap {
    param([Parameter(Mandatory = $true)][string]$Code)

    throw "BOOTSTRAP_CODE:$Code"
}

function Test-ToolInstallation {
    param(
        [Parameter(Mandatory = $true)][string]$Root,
        [Parameter(Mandatory = $true)][bool]$RequireMarker
    )

    try {
        $ffmpeg = Join-Path $Root 'bin\ffmpeg.exe'
        $ffprobe = Join-Path $Root 'bin\ffprobe.exe'
        if (-not (Test-Path -LiteralPath $ffmpeg -PathType Leaf)) {
            return $false
        }
        if (-not (Test-Path -LiteralPath $ffprobe -PathType Leaf)) {
            return $false
        }

        if ($RequireMarker) {
            $marker = Join-Path $Root $markerName
            if (-not (Test-Path -LiteralPath $marker -PathType Leaf)) {
                return $false
            }
            $recordedHash = (Get-Content -LiteralPath $marker -Raw).Trim().ToLowerInvariant()
            if ($recordedHash -ne $expectedArchiveSha256) {
                return $false
            }
        }

        $ffmpegVersion = @(& $ffmpeg -hide_banner -version 2>$null)
        if ($LASTEXITCODE -ne 0 -or $ffmpegVersion.Count -eq 0) {
            return $false
        }
        if ([string]$ffmpegVersion[0] -notmatch '^ffmpeg version 9\.0(?:[.\-\s]|$)') {
            return $false
        }

        $ffprobeVersion = @(& $ffprobe -hide_banner -version 2>$null)
        if ($LASTEXITCODE -ne 0 -or $ffprobeVersion.Count -eq 0) {
            return $false
        }
        if ([string]$ffprobeVersion[0] -notmatch '^ffprobe version 9\.0(?:[.\-\s]|$)') {
            return $false
        }

        return $true
    }
    catch {
        return $false
    }
}

function Remove-SafeTemporaryDirectory {
    param([string]$Path)

    if ([string]::IsNullOrWhiteSpace($Path) -or -not (Test-Path -LiteralPath $Path)) {
        return
    }

    $tempBase = [IO.Path]::GetFullPath([IO.Path]::GetTempPath()).TrimEnd('\') + '\'
    $candidate = [IO.Path]::GetFullPath($Path)
    $leaf = Split-Path -Leaf $candidate
    $isUnderTemp = $candidate.StartsWith($tempBase, [StringComparison]::OrdinalIgnoreCase)
    if (-not $isUnderTemp -or $leaf -notlike 'enterprise-rag-v2-ffmpeg-bootstrap-*') {
        return
    }

    Remove-Item -LiteralPath $candidate -Recurse -Force -ErrorAction SilentlyContinue
}

function Remove-SafeInstallStagingDirectory {
    param(
        [string]$Path,
        [Parameter(Mandatory = $true)][string]$ExpectedParent
    )

    if ([string]::IsNullOrWhiteSpace($Path) -or -not (Test-Path -LiteralPath $Path)) {
        return
    }

    $candidate = [IO.Path]::GetFullPath($Path)
    $candidateParent = [IO.Path]::GetDirectoryName($candidate).TrimEnd('\')
    $expectedParentFull = [IO.Path]::GetFullPath($ExpectedParent).TrimEnd('\')
    $leaf = Split-Path -Leaf $candidate
    $isExpectedParent = $candidateParent.Equals(
        $expectedParentFull,
        [StringComparison]::OrdinalIgnoreCase
    )
    if (-not $isExpectedParent -or $leaf -notlike '.ffmpeg-9.0-staging-*') {
        return
    }

    Remove-Item -LiteralPath $candidate -Recurse -Force -ErrorAction SilentlyContinue
}

$temporaryRoot = $null
$installStagingRoot = $null
$exitCode = 0

try {
    if (Test-Path -LiteralPath $targetRoot) {
        if (-not (Test-ToolInstallation -Root $targetRoot -RequireMarker $true)) {
            Stop-Bootstrap 'EXISTING_TOOLROOT_FAILED_VALIDATION'
        }

        Write-Output 'FFMPEG_BOOTSTRAP_STATUS=reused'
        Write-Output 'FFMPEG_VERSION=9.0'
        Write-Output 'FFMPEG_TARGET=.tools/ffmpeg/9.0'
        return
    }

    $temporaryRoot = Join-Path ([IO.Path]::GetTempPath()) (
        'enterprise-rag-v2-ffmpeg-bootstrap-{0}' -f [Guid]::NewGuid().ToString('N')
    )
    [void][IO.Directory]::CreateDirectory($temporaryRoot)

    $archivePath = Join-Path $temporaryRoot 'ffmpeg-9.0-essentials_build.zip'
    [void][IO.Directory]::CreateDirectory($targetParent)
    $installStagingRoot = Join-Path $targetParent (
        '.ffmpeg-9.0-staging-{0}' -f [Guid]::NewGuid().ToString('N')
    )
    $extractRoot = Join-Path $installStagingRoot 'extract'
    [void][IO.Directory]::CreateDirectory($extractRoot)

    try {
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        $null = Invoke-WebRequest -Uri $downloadUrl -OutFile $archivePath -UseBasicParsing
    }
    catch {
        Stop-Bootstrap 'DOWNLOAD_FAILED'
    }

    $actualHash = (Get-FileHash -LiteralPath $archivePath -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($actualHash -ne $expectedArchiveSha256) {
        Stop-Bootstrap 'ARCHIVE_SHA256_MISMATCH'
    }

    try {
        Expand-Archive -LiteralPath $archivePath -DestinationPath $extractRoot
    }
    catch {
        Stop-Bootstrap 'ARCHIVE_EXTRACTION_FAILED'
    }

    $stagedCandidates = @(
        Get-ChildItem -LiteralPath $extractRoot -Directory | Where-Object {
            (Test-Path -LiteralPath (Join-Path $_.FullName 'bin\ffmpeg.exe') -PathType Leaf) -and
            (Test-Path -LiteralPath (Join-Path $_.FullName 'bin\ffprobe.exe') -PathType Leaf)
        }
    )
    if ($stagedCandidates.Count -ne 1) {
        Stop-Bootstrap 'ARCHIVE_LAYOUT_INVALID'
    }

    $stagedRoot = $stagedCandidates[0].FullName
    if (-not (Test-ToolInstallation -Root $stagedRoot -RequireMarker $false)) {
        Stop-Bootstrap 'STAGED_BINARIES_FAILED_VALIDATION'
    }

    Set-Content -LiteralPath (Join-Path $stagedRoot $markerName) `
        -Value $expectedArchiveSha256 -Encoding Ascii -NoNewline

    if (Test-Path -LiteralPath $targetRoot) {
        if (Test-ToolInstallation -Root $targetRoot -RequireMarker $true) {
            Write-Output 'FFMPEG_BOOTSTRAP_STATUS=reused'
            Write-Output 'FFMPEG_VERSION=9.0'
            Write-Output 'FFMPEG_TARGET=.tools/ffmpeg/9.0'
            return
        }
        Stop-Bootstrap 'TARGET_APPEARED_AND_FAILED_VALIDATION'
    }

    Move-Item -LiteralPath $stagedRoot -Destination $targetRoot
    if (-not (Test-ToolInstallation -Root $targetRoot -RequireMarker $true)) {
        Stop-Bootstrap 'INSTALLED_TOOLROOT_FAILED_VALIDATION'
    }

    Write-Output 'FFMPEG_BOOTSTRAP_STATUS=installed'
    Write-Output 'FFMPEG_VERSION=9.0'
    Write-Output 'FFMPEG_TARGET=.tools/ffmpeg/9.0'
}
catch {
    $exitCode = 1
    $failureCode = 'UNEXPECTED_FAILURE'
    if ($_.Exception.Message.StartsWith('BOOTSTRAP_CODE:', [StringComparison]::Ordinal)) {
        $failureCode = $_.Exception.Message.Substring('BOOTSTRAP_CODE:'.Length)
    }
    [Console]::Error.WriteLine('FFMPEG_BOOTSTRAP_FAILED={0}', $failureCode)
}
finally {
    Remove-SafeTemporaryDirectory -Path $temporaryRoot
    Remove-SafeInstallStagingDirectory -Path $installStagingRoot -ExpectedParent $targetParent
}

if ($exitCode -ne 0) {
    exit $exitCode
}
