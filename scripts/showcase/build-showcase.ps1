#requires -Version 5.1

[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidateNotNullOrEmpty()]
    [string]$InputWebM,

    [Parameter(Mandatory = $true)]
    [ValidateNotNullOrEmpty()]
    [string]$OutputMp4,

    [string]$SubtitleSrt,

    [string]$ReviewFramesDir,

    [string]$ToolRoot
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$repositoryRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$defaultToolRoot = Join-Path $repositoryRoot '.tools\ffmpeg\9.0'
$subtitleTemporaryRoot = $null
$buildStagingRoot = $null
$buildStagingParent = $null
$exitCode = 0

function Stop-Build {
    param([Parameter(Mandatory = $true)][string]$Code)

    throw "SHOWCASE_CODE:$Code"
}

function Convert-ToAbsolutePath {
    param([Parameter(Mandatory = $true)][string]$Path)

    if ([IO.Path]::IsPathRooted($Path)) {
        return [IO.Path]::GetFullPath($Path)
    }
    return [IO.Path]::GetFullPath((Join-Path $PWD.Path $Path))
}

function Resolve-ExistingFile {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][string]$FailureCode
    )

    try {
        $resolved = (Resolve-Path -LiteralPath $Path -ErrorAction Stop).ProviderPath
    }
    catch {
        Stop-Build $FailureCode
    }
    if (-not (Test-Path -LiteralPath $resolved -PathType Leaf)) {
        Stop-Build $FailureCode
    }
    return [IO.Path]::GetFullPath($resolved)
}

function Find-ToolPairAtRoot {
    param([Parameter(Mandatory = $true)][string]$Root)

    $absoluteRoot = Convert-ToAbsolutePath -Path $Root
    foreach ($directory in @((Join-Path $absoluteRoot 'bin'), $absoluteRoot)) {
        $ffmpegCandidate = Join-Path $directory 'ffmpeg.exe'
        $ffprobeCandidate = Join-Path $directory 'ffprobe.exe'
        if (
            (Test-Path -LiteralPath $ffmpegCandidate -PathType Leaf) -and
            (Test-Path -LiteralPath $ffprobeCandidate -PathType Leaf)
        ) {
            return [PSCustomObject]@{
                FFmpeg = $ffmpegCandidate
                FFprobe = $ffprobeCandidate
            }
        }
    }
    return $null
}

function Resolve-ToolPair {
    param(
        [string]$RequestedRoot,
        [Parameter(Mandatory = $true)][string]$RepositoryToolRoot
    )

    if (-not [string]::IsNullOrWhiteSpace($RequestedRoot)) {
        $requestedPair = Find-ToolPairAtRoot -Root $RequestedRoot
        if ($null -eq $requestedPair) {
            Stop-Build 'REQUESTED_TOOLROOT_INVALID'
        }
        return $requestedPair
    }

    $repositoryPair = Find-ToolPairAtRoot -Root $RepositoryToolRoot
    if ($null -ne $repositoryPair) {
        return $repositoryPair
    }

    $ffmpegCommand = Get-Command ffmpeg -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    $ffprobeCommand = Get-Command ffprobe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($null -eq $ffmpegCommand -or $null -eq $ffprobeCommand) {
        Stop-Build 'FFMPEG_TOOLPAIR_NOT_FOUND'
    }
    if (
        -not ([IO.Path]::GetDirectoryName($ffmpegCommand.Source)).Equals(
            [IO.Path]::GetDirectoryName($ffprobeCommand.Source),
            [StringComparison]::OrdinalIgnoreCase
        )
    ) {
        Stop-Build 'FFMPEG_TOOLPAIR_DIRECTORY_MISMATCH'
    }

    return [PSCustomObject]@{
        FFmpeg = $ffmpegCommand.Source
        FFprobe = $ffprobeCommand.Source
    }
}

function Invoke-CapturedNative {
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [Parameter(Mandatory = $true)][string[]]$ArgumentList,
        [Parameter(Mandatory = $true)][string]$FailureCode
    )

    $previousErrorAction = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $captured = @(& $FilePath @ArgumentList 2>&1)
        $nativeExitCode = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $previousErrorAction
    }
    if ($nativeExitCode -ne 0) {
        Stop-Build $FailureCode
    }
    return ($captured | Out-String).Trim()
}

function Assert-RegexCapability {
    param(
        [Parameter(Mandatory = $true)][string]$Text,
        [Parameter(Mandatory = $true)][string]$Pattern,
        [Parameter(Mandatory = $true)][string]$FailureCode
    )

    if ($Text -notmatch $Pattern) {
        Stop-Build $FailureCode
    }
}

function Convert-ToPositiveDouble {
    param(
        [Parameter(Mandatory = $true)][AllowEmptyString()][string]$Value,
        [Parameter(Mandatory = $true)][string]$FailureCode
    )

    $parsed = 0.0
    $ok = [double]::TryParse(
        $Value,
        [Globalization.NumberStyles]::Float,
        [Globalization.CultureInfo]::InvariantCulture,
        [ref]$parsed
    )
    if (-not $ok -or [double]::IsNaN($parsed) -or [double]::IsInfinity($parsed) -or $parsed -le 0) {
        Stop-Build $FailureCode
    }
    return $parsed
}

function Convert-RationalToDouble {
    param(
        [Parameter(Mandatory = $true)][string]$Value,
        [Parameter(Mandatory = $true)][string]$FailureCode
    )

    $parts = $Value.Split('/')
    if ($parts.Count -ne 2) {
        Stop-Build $FailureCode
    }
    $numerator = Convert-ToPositiveDouble -Value $parts[0] -FailureCode $FailureCode
    $denominator = Convert-ToPositiveDouble -Value $parts[1] -FailureCode $FailureCode
    return $numerator / $denominator
}

function Convert-ToFfmpegFilterPath {
    param([Parameter(Mandatory = $true)][string]$Path)

    return $Path.Replace('\', '/').Replace(':', '\:').Replace("'", "\'")
}

function Test-Utf8Subtitle {
    param([Parameter(Mandatory = $true)][string]$Path)

    try {
        $bytes = [IO.File]::ReadAllBytes($Path)
        if ($bytes.Length -eq 0) {
            return $false
        }
        $decoder = [Text.UTF8Encoding]::new($false, $true)
        $content = $decoder.GetString($bytes)
        return $content.Contains('-->')
    }
    catch {
        return $false
    }
}

function Get-SubtitleReviewTimestamp {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][double]$VideoDuration
    )

    $decoder = [Text.UTF8Encoding]::new($false, $true)
    $content = $decoder.GetString([IO.File]::ReadAllBytes($Path))
    $timingPattern = '(?m)^\s*' +
        '(?<sh>\d{1,3}):(?<sm>\d{2}):(?<ss>\d{2})[,.](?<sms>\d{3})\s*-->\s*' +
        '(?<eh>\d{1,3}):(?<em>\d{2}):(?<es>\d{2})[,.](?<ems>\d{3})'

    foreach ($match in [regex]::Matches($content, $timingPattern)) {
        $start = (
            (([int]$match.Groups['sh'].Value * 60) + [int]$match.Groups['sm'].Value) * 60 +
            [int]$match.Groups['ss'].Value
        ) + ([int]$match.Groups['sms'].Value / 1000.0)
        $end = (
            (([int]$match.Groups['eh'].Value * 60) + [int]$match.Groups['em'].Value) * 60 +
            [int]$match.Groups['es'].Value
        ) + ([int]$match.Groups['ems'].Value / 1000.0)

        $overlapStart = [Math]::Max(0.0, $start)
        $overlapEnd = [Math]::Min($VideoDuration, $end)
        if ($end -gt $start -and $overlapEnd -gt $overlapStart) {
            return $overlapStart + (($overlapEnd - $overlapStart) / 2.0)
        }
    }

    return $null
}

function Remove-SafeSubtitleTemporaryDirectory {
    param([string]$Path)

    if ([string]::IsNullOrWhiteSpace($Path) -or -not (Test-Path -LiteralPath $Path)) {
        return
    }

    $tempBase = [IO.Path]::GetFullPath([IO.Path]::GetTempPath()).TrimEnd('\') + '\'
    $candidate = [IO.Path]::GetFullPath($Path)
    $leaf = Split-Path -Leaf $candidate
    $isUnderTemp = $candidate.StartsWith($tempBase, [StringComparison]::OrdinalIgnoreCase)
    if (-not $isUnderTemp -or $leaf -notlike 'enterprise-rag-v2-showcase-subtitles-*') {
        return
    }

    Remove-Item -LiteralPath $candidate -Recurse -Force -ErrorAction SilentlyContinue
}

function Remove-SafeBuildStagingDirectory {
    param(
        [string]$Path,
        [string]$ExpectedParent
    )

    if (
        [string]::IsNullOrWhiteSpace($Path) -or
        [string]::IsNullOrWhiteSpace($ExpectedParent) -or
        -not (Test-Path -LiteralPath $Path)
    ) {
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
    if (-not $isExpectedParent -or $leaf -notlike '.showcase-build-*') {
        return
    }

    Remove-Item -LiteralPath $candidate -Recurse -Force -ErrorAction SilentlyContinue
}

function Export-ReviewFrame {
    param(
        [Parameter(Mandatory = $true)][string]$Ffmpeg,
        [Parameter(Mandatory = $true)][string]$VideoPath,
        [Parameter(Mandatory = $true)][double]$Timestamp,
        [Parameter(Mandatory = $true)][string]$Destination,
        [Parameter(Mandatory = $true)][string]$FailureCode
    )

    $timestampText = $Timestamp.ToString('0.###', [Globalization.CultureInfo]::InvariantCulture)
    [void](Invoke-CapturedNative -FilePath $Ffmpeg -ArgumentList @(
        '-nostdin', '-y', '-hide_banner', '-loglevel', 'error',
        '-i', $VideoPath,
        '-ss', $timestampText,
        '-map', '0:v:0',
        '-frames:v', '1',
        '-vf', 'scale=960:-2:flags=lanczos',
        '-compression_level', '6',
        $Destination
    ) -FailureCode $FailureCode)
    if (-not (Test-Path -LiteralPath $Destination -PathType Leaf)) {
        Stop-Build ("{0}_NOT_CREATED" -f $FailureCode)
    }
    if ((Get-Item -LiteralPath $Destination).Length -le 0) {
        Stop-Build ("{0}_EMPTY" -f $FailureCode)
    }
}

function Publish-StagedFile {
    param(
        [Parameter(Mandatory = $true)][string]$Source,
        [Parameter(Mandatory = $true)][string]$Destination,
        [Parameter(Mandatory = $true)][string]$FailureCode
    )

    if (-not (Test-Path -LiteralPath $Source -PathType Leaf)) {
        Stop-Build $FailureCode
    }
    if (Test-Path -LiteralPath $Destination -PathType Container) {
        Stop-Build $FailureCode
    }
    [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($Destination))
    try {
        Move-Item -LiteralPath $Source -Destination $Destination -Force -ErrorAction Stop
    }
    catch {
        Stop-Build $FailureCode
    }
    if (-not (Test-Path -LiteralPath $Destination -PathType Leaf)) {
        Stop-Build $FailureCode
    }
}

function Read-UInt32BigEndian {
    param([Parameter(Mandatory = $true)][IO.BinaryReader]$Reader)

    $bytes = $Reader.ReadBytes(4)
    if ($bytes.Length -ne 4) {
        throw 'MP4_ATOM_READ_FAILED'
    }
    if ([BitConverter]::IsLittleEndian) {
        [Array]::Reverse($bytes)
    }
    return [BitConverter]::ToUInt32($bytes, 0)
}

function Read-UInt64BigEndian {
    param([Parameter(Mandatory = $true)][IO.BinaryReader]$Reader)

    $bytes = $Reader.ReadBytes(8)
    if ($bytes.Length -ne 8) {
        throw 'MP4_ATOM_READ_FAILED'
    }
    if ([BitConverter]::IsLittleEndian) {
        [Array]::Reverse($bytes)
    }
    return [BitConverter]::ToUInt64($bytes, 0)
}

function Test-Mp4FastStart {
    param([Parameter(Mandatory = $true)][string]$Path)

    $stream = $null
    $reader = $null
    try {
        $stream = [IO.File]::Open($Path, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::Read)
        $reader = [IO.BinaryReader]::new($stream, [Text.Encoding]::ASCII, $false)
        $moovOffset = $null
        $mdatOffset = $null

        while ($stream.Position + 8 -le $stream.Length) {
            $atomOffset = [uint64]$stream.Position
            $size32 = Read-UInt32BigEndian -Reader $reader
            $typeBytes = $reader.ReadBytes(4)
            if ($typeBytes.Length -ne 4) {
                return $false
            }
            $atomType = [Text.Encoding]::ASCII.GetString($typeBytes)
            $headerSize = [uint64]8

            if ($size32 -eq 1) {
                $atomSize = Read-UInt64BigEndian -Reader $reader
                $headerSize = [uint64]16
            }
            elseif ($size32 -eq 0) {
                $atomSize = [uint64]($stream.Length - [long]$atomOffset)
            }
            else {
                $atomSize = [uint64]$size32
            }

            if ($atomSize -lt $headerSize) {
                return $false
            }
            $nextOffset = $atomOffset + $atomSize
            if ($nextOffset -gt [uint64]$stream.Length -or $nextOffset -le $atomOffset) {
                return $false
            }

            if ($atomType -eq 'moov' -and $null -eq $moovOffset) {
                $moovOffset = $atomOffset
            }
            if ($atomType -eq 'mdat' -and $null -eq $mdatOffset) {
                $mdatOffset = $atomOffset
            }
            if ($null -ne $moovOffset -and $null -ne $mdatOffset) {
                break
            }

            $stream.Position = [long]$nextOffset
        }

        return $null -ne $moovOffset -and $null -ne $mdatOffset -and $moovOffset -lt $mdatOffset
    }
    catch {
        return $false
    }
    finally {
        if ($null -ne $reader) {
            $reader.Dispose()
        }
        elseif ($null -ne $stream) {
            $stream.Dispose()
        }
    }
}

try {
    $inputPath = Resolve-ExistingFile -Path $InputWebM -FailureCode 'INPUT_WEBM_NOT_FOUND'
    if ([IO.Path]::GetExtension($inputPath) -ine '.webm') {
        Stop-Build 'INPUT_EXTENSION_MUST_BE_WEBM'
    }

    $outputPath = Convert-ToAbsolutePath -Path $OutputMp4
    if ([IO.Path]::GetExtension($outputPath) -ine '.mp4') {
        Stop-Build 'OUTPUT_EXTENSION_MUST_BE_MP4'
    }
    if ($inputPath.Equals($outputPath, [StringComparison]::OrdinalIgnoreCase)) {
        Stop-Build 'INPUT_AND_OUTPUT_MUST_DIFFER'
    }

    $outputDirectory = [IO.Path]::GetDirectoryName($outputPath)
    if ([string]::IsNullOrWhiteSpace($outputDirectory)) {
        Stop-Build 'OUTPUT_DIRECTORY_INVALID'
    }
    if (Test-Path -LiteralPath $outputPath -PathType Container) {
        Stop-Build 'OUTPUT_MP4_PATH_IS_A_DIRECTORY'
    }

    if ([string]::IsNullOrWhiteSpace($ReviewFramesDir)) {
        $reviewDirectory = Join-Path $outputDirectory (
            '{0}-review-frames' -f [IO.Path]::GetFileNameWithoutExtension($outputPath)
        )
    }
    else {
        $reviewDirectory = Convert-ToAbsolutePath -Path $ReviewFramesDir
    }
    if (Test-Path -LiteralPath $reviewDirectory -PathType Leaf) {
        Stop-Build 'REVIEW_FRAMES_PATH_IS_A_FILE'
    }

    $probeJsonPath = Join-Path $outputDirectory (
        '{0}.ffprobe.json' -f [IO.Path]::GetFileNameWithoutExtension($outputPath)
    )
    if (Test-Path -LiteralPath $probeJsonPath -PathType Container) {
        Stop-Build 'FFPROBE_JSON_PATH_IS_A_DIRECTORY'
    }

    $tools = Resolve-ToolPair -RequestedRoot $ToolRoot -RepositoryToolRoot $defaultToolRoot
    $ffmpeg = $tools.FFmpeg
    $ffprobe = $tools.FFprobe

    $ffmpegVersion = Invoke-CapturedNative -FilePath $ffmpeg `
        -ArgumentList @('-hide_banner', '-version') -FailureCode 'FFMPEG_VERSION_CHECK_FAILED'
    $ffprobeVersion = Invoke-CapturedNative -FilePath $ffprobe `
        -ArgumentList @('-hide_banner', '-version') -FailureCode 'FFPROBE_VERSION_CHECK_FAILED'
    Assert-RegexCapability -Text $ffmpegVersion -Pattern '(?m)^ffmpeg version\s+' `
        -FailureCode 'FFMPEG_VERSION_OUTPUT_INVALID'
    Assert-RegexCapability -Text $ffprobeVersion -Pattern '(?m)^ffprobe version\s+' `
        -FailureCode 'FFPROBE_VERSION_OUTPUT_INVALID'

    $filterList = Invoke-CapturedNative -FilePath $ffmpeg `
        -ArgumentList @('-hide_banner', '-filters') -FailureCode 'FFMPEG_FILTER_LIST_FAILED'
    foreach ($filterName in @('scale', 'pad', 'fps', 'setsar', 'format')) {
        Assert-RegexCapability -Text $filterList `
            -Pattern ("(?m)^\s*[TSC\.]{{2,3}}\s+{0}\s" -f [regex]::Escape($filterName)) `
            -FailureCode ("FFMPEG_FILTER_MISSING_{0}" -f $filterName.ToUpperInvariant())
    }

    $encoderList = Invoke-CapturedNative -FilePath $ffmpeg `
        -ArgumentList @('-hide_banner', '-encoders') -FailureCode 'FFMPEG_ENCODER_LIST_FAILED'
    Assert-RegexCapability -Text $encoderList -Pattern '(?m)^\s*V\S*\s+libx264\s' `
        -FailureCode 'FFMPEG_ENCODER_MISSING_LIBX264'
    Assert-RegexCapability -Text $encoderList -Pattern '(?m)^\s*A\S*\s+aac\s' `
        -FailureCode 'FFMPEG_ENCODER_MISSING_AAC'
    Assert-RegexCapability -Text $encoderList -Pattern '(?m)^\s*V\S*\s+png\s' `
        -FailureCode 'FFMPEG_ENCODER_MISSING_PNG'

    $subtitlePath = $null
    if (-not [string]::IsNullOrWhiteSpace($SubtitleSrt)) {
        $subtitlePath = Resolve-ExistingFile -Path $SubtitleSrt -FailureCode 'SUBTITLE_SRT_NOT_FOUND'
        if ([IO.Path]::GetExtension($subtitlePath) -ine '.srt') {
            Stop-Build 'SUBTITLE_EXTENSION_MUST_BE_SRT'
        }
        if (-not (Test-Utf8Subtitle -Path $subtitlePath)) {
            Stop-Build 'SUBTITLE_MUST_BE_VALID_UTF8_SRT'
        }

        Assert-RegexCapability -Text $filterList -Pattern '(?m)^\s*[TSC\.]{2,3}\s+subtitles\s' `
            -FailureCode 'FFMPEG_FILTER_MISSING_SUBTITLES'

        $fontPath = Join-Path $env:WINDIR 'Fonts\msyh.ttc'
        if (-not (Test-Path -LiteralPath $fontPath -PathType Leaf)) {
            Stop-Build 'MICROSOFT_YAHEI_FONT_NOT_FOUND'
        }

        $subtitleTemporaryRoot = Join-Path ([IO.Path]::GetTempPath()) (
            'enterprise-rag-v2-showcase-subtitles-{0}' -f [Guid]::NewGuid().ToString('N')
        )
        [void][IO.Directory]::CreateDirectory($subtitleTemporaryRoot)
        Copy-Item -LiteralPath $subtitlePath `
            -Destination (Join-Path $subtitleTemporaryRoot 'showcase.zh-CN.srt')
    }

    $inputProbeText = Invoke-CapturedNative -FilePath $ffprobe -ArgumentList @(
        '-v', 'error',
        '-show_entries', 'format=format_name,duration:stream=index,codec_type',
        '-of', 'json',
        $inputPath
    ) -FailureCode 'INPUT_FFPROBE_FAILED'
    try {
        $inputProbe = $inputProbeText | ConvertFrom-Json
    }
    catch {
        Stop-Build 'INPUT_FFPROBE_JSON_INVALID'
    }

    if ([string]$inputProbe.format.format_name -notmatch '(^|,)webm(,|$)') {
        Stop-Build 'INPUT_CONTAINER_IS_NOT_WEBM'
    }
    $inputDuration = Convert-ToPositiveDouble -Value ([string]$inputProbe.format.duration) `
        -FailureCode 'INPUT_DURATION_INVALID'
    $inputVideoStreams = @($inputProbe.streams | Where-Object { $_.codec_type -eq 'video' })
    $inputAudioStreams = @($inputProbe.streams | Where-Object { $_.codec_type -eq 'audio' })
    if ($inputVideoStreams.Count -lt 1) {
        Stop-Build 'INPUT_VIDEO_STREAM_MISSING'
    }
    $inputHasAudio = $inputAudioStreams.Count -gt 0

    $subtitleReviewTimestamp = $null
    if ($null -ne $subtitlePath) {
        $subtitleReviewTimestamp = Get-SubtitleReviewTimestamp `
            -Path $subtitlePath -VideoDuration $inputDuration
        if ($null -eq $subtitleReviewTimestamp) {
            Stop-Build 'SUBTITLE_HAS_NO_CUE_WITHIN_VIDEO'
        }
    }

    [void][IO.Directory]::CreateDirectory($outputDirectory)
    $buildStagingParent = $outputDirectory
    $buildStagingRoot = Join-Path $buildStagingParent (
        '.showcase-build-{0}' -f [Guid]::NewGuid().ToString('N')
    )
    [void][IO.Directory]::CreateDirectory($buildStagingRoot)
    $stagedOutputPath = Join-Path $buildStagingRoot 'showcase.mp4'
    $stagedProbeJsonPath = Join-Path $buildStagingRoot 'showcase.ffprobe.json'
    $stagedReviewDirectory = Join-Path $buildStagingRoot 'review-frames'
    [void][IO.Directory]::CreateDirectory($stagedReviewDirectory)

    $videoFilter = 'scale=1920:1080:force_original_aspect_ratio=decrease:flags=lanczos,' +
        'pad=1920:1080:(ow-iw)/2:(oh-ih)/2:color=0xF7F5EF,' +
        'fps=30,setsar=1,format=yuv420p'
    if ($null -ne $subtitlePath) {
        $fontsDirectory = Convert-ToFfmpegFilterPath -Path (Join-Path $env:WINDIR 'Fonts')
        $subtitleFilter = "subtitles=filename='showcase.zh-CN.srt':charenc=UTF-8:" +
            "fontsdir='$fontsDirectory':" +
            "force_style='FontName=Microsoft YaHei,FontSize=28," +
            "PrimaryColour=&H00FFFFFF,OutlineColour=&H80000000," +
            "BorderStyle=1,Outline=2,Shadow=0,MarginV=52,Alignment=2'"
        $videoFilter = $videoFilter.Replace(',format=yuv420p', ",$subtitleFilter,format=yuv420p")
    }

    $transcodeArguments = @(
        '-nostdin', '-y', '-hide_banner', '-loglevel', 'warning', '-stats',
        '-fflags', '+genpts',
        '-i', $inputPath,
        '-map', '0:v:0',
        '-map', '0:a:0?',
        '-vf', $videoFilter,
        '-map_metadata', '-1',
        '-sn', '-dn',
        '-c:v', 'libx264',
        '-preset', 'medium',
        '-crf', '20',
        '-profile:v', 'high',
        '-level:v', '4.1',
        '-pix_fmt', 'yuv420p',
        '-fps_mode:v', 'cfr',
        '-g', '60',
        '-keyint_min', '60',
        '-sc_threshold', '0',
        '-c:a', 'aac',
        '-b:a', '160k',
        '-ar', '48000',
        '-ac', '2',
        '-movflags', '+faststart',
        '-avoid_negative_ts', 'make_zero',
        $stagedOutputPath
    )

    Write-Output 'SHOWCASE_BUILD_STATUS=transcoding'
    if ($null -ne $subtitlePath) {
        Push-Location -LiteralPath $subtitleTemporaryRoot
    }
    try {
        & $ffmpeg @transcodeArguments
        if ($LASTEXITCODE -ne 0) {
            Stop-Build 'TRANSCODE_FAILED'
        }
    }
    finally {
        if ($null -ne $subtitlePath) {
            Pop-Location
        }
    }

    if (-not (Test-Path -LiteralPath $stagedOutputPath -PathType Leaf)) {
        Stop-Build 'OUTPUT_MP4_NOT_CREATED'
    }
    if ((Get-Item -LiteralPath $stagedOutputPath).Length -le 0) {
        Stop-Build 'OUTPUT_MP4_EMPTY'
    }

    $outputShowEntries = 'format=format_name,start_time,duration,size,bit_rate:' +
        'format_tags=major_brand:' +
        'stream=index,codec_type,codec_name,profile,level,pix_fmt,width,height,' +
        'sample_aspect_ratio,display_aspect_ratio,r_frame_rate,avg_frame_rate,' +
        'field_order,start_time,duration,nb_frames,sample_rate,channels,channel_layout'
    $outputProbeText = Invoke-CapturedNative -FilePath $ffprobe -ArgumentList @(
        '-v', 'error',
        '-show_entries',
        $outputShowEntries,
        '-of', 'json',
        $stagedOutputPath
    ) -FailureCode 'OUTPUT_FFPROBE_FAILED'

    $utf8NoBom = [Text.UTF8Encoding]::new($false)
    [IO.File]::WriteAllText(
        $stagedProbeJsonPath,
        $outputProbeText + [Environment]::NewLine,
        $utf8NoBom
    )
    try {
        $outputProbe = $outputProbeText | ConvertFrom-Json
    }
    catch {
        Stop-Build 'OUTPUT_FFPROBE_JSON_INVALID'
    }

    $outputVideoStreams = @($outputProbe.streams | Where-Object { $_.codec_type -eq 'video' })
    $outputAudioStreams = @($outputProbe.streams | Where-Object { $_.codec_type -eq 'audio' })
    if ($outputVideoStreams.Count -ne 1) {
        Stop-Build 'OUTPUT_VIDEO_STREAM_COUNT_INVALID'
    }
    $video = $outputVideoStreams[0]
    if ([string]$video.codec_name -ne 'h264') {
        Stop-Build 'OUTPUT_VIDEO_CODEC_NOT_H264'
    }
    if ([string]$video.profile -ne 'High' -or [int]$video.level -ne 41) {
        Stop-Build 'OUTPUT_VIDEO_PROFILE_OR_LEVEL_INVALID'
    }
    if ([int]$video.width -ne 1920 -or [int]$video.height -ne 1080) {
        Stop-Build 'OUTPUT_VIDEO_RESOLUTION_INVALID'
    }
    if ([string]$video.pix_fmt -ne 'yuv420p') {
        Stop-Build 'OUTPUT_PIXEL_FORMAT_INVALID'
    }
    if ([string]$video.sample_aspect_ratio -ne '1:1') {
        Stop-Build 'OUTPUT_SAMPLE_ASPECT_RATIO_INVALID'
    }
    if ([string]$video.display_aspect_ratio -ne '16:9') {
        Stop-Build 'OUTPUT_DISPLAY_ASPECT_RATIO_INVALID'
    }
    if ([string]$video.field_order -ne 'progressive') {
        Stop-Build 'OUTPUT_FIELD_ORDER_INVALID'
    }
    $nominalFps = Convert-RationalToDouble -Value ([string]$video.r_frame_rate) `
        -FailureCode 'OUTPUT_R_FRAME_RATE_INVALID'
    $averageFps = Convert-RationalToDouble -Value ([string]$video.avg_frame_rate) `
        -FailureCode 'OUTPUT_AVG_FRAME_RATE_INVALID'
    if ([Math]::Abs($nominalFps - 30.0) -gt 0.001 -or [Math]::Abs($averageFps - 30.0) -gt 0.001) {
        Stop-Build 'OUTPUT_FRAME_RATE_NOT_30FPS'
    }

    if ([string]$outputProbe.format.format_name -notmatch '(^|,)mp4(,|$)') {
        Stop-Build 'OUTPUT_CONTAINER_IS_NOT_MP4'
    }
    $outputDuration = Convert-ToPositiveDouble -Value ([string]$outputProbe.format.duration) `
        -FailureCode 'OUTPUT_DURATION_INVALID'
    $durationTolerance = [Math]::Max(0.5, $inputDuration * 0.005)
    if ([Math]::Abs($outputDuration - $inputDuration) -gt $durationTolerance) {
        Stop-Build 'OUTPUT_DURATION_DIFF_EXCEEDS_TOLERANCE'
    }
    [void](Convert-ToPositiveDouble -Value ([string]$outputProbe.format.size) `
        -FailureCode 'OUTPUT_SIZE_INVALID')
    $startTime = 0.0
    $startTimeOk = [double]::TryParse(
        [string]$outputProbe.format.start_time,
        [Globalization.NumberStyles]::Float,
        [Globalization.CultureInfo]::InvariantCulture,
        [ref]$startTime
    )
    if (-not $startTimeOk -or [Math]::Abs($startTime) -gt 0.1) {
        Stop-Build 'OUTPUT_START_TIME_INVALID'
    }

    if ($inputHasAudio) {
        if ($outputAudioStreams.Count -ne 1) {
            Stop-Build 'OUTPUT_AUDIO_STREAM_COUNT_INVALID'
        }
        $audio = $outputAudioStreams[0]
        if (
            [string]$audio.codec_name -ne 'aac' -or
            [string]$audio.sample_rate -ne '48000' -or
            [int]$audio.channels -ne 2 -or
            [string]$audio.channel_layout -ne 'stereo'
        ) {
            Stop-Build 'OUTPUT_AUDIO_FORMAT_INVALID'
        }
    }
    elseif ($outputAudioStreams.Count -ne 0) {
        Stop-Build 'OUTPUT_UNEXPECTED_AUDIO_STREAM'
    }

    if (-not (Test-Mp4FastStart -Path $stagedOutputPath)) {
        Stop-Build 'OUTPUT_FASTSTART_ATOM_ORDER_INVALID'
    }

    $decodeLog = @(& $ffmpeg @(
        '-nostdin', '-v', 'error', '-xerror',
        '-i', $stagedOutputPath,
        '-map', '0:v?', '-map', '0:a?',
        '-f', 'null', 'NUL'
    ) 2>&1)
    if ($LASTEXITCODE -ne 0 -or -not [string]::IsNullOrWhiteSpace(($decodeLog | Out-String))) {
        Stop-Build 'OUTPUT_FULL_DECODE_FAILED'
    }

    $reviewPoints = @(0.10, 0.50, 0.90)
    $reviewFramePaths = @()
    for ($index = 0; $index -lt $reviewPoints.Count; $index++) {
        $timestamp = $outputDuration * $reviewPoints[$index]
        $percent = [int]($reviewPoints[$index] * 100)
        $framePath = Join-Path $stagedReviewDirectory ('review-{0:D2}pct.png' -f $percent)
        Export-ReviewFrame -Ffmpeg $ffmpeg -VideoPath $stagedOutputPath `
            -Timestamp $timestamp -Destination $framePath `
            -FailureCode ("REVIEW_FRAME_{0:D2}_EXTRACTION_FAILED" -f ($index + 1))
        $reviewFramePaths += $framePath
    }

    if ($null -ne $subtitleReviewTimestamp) {
        if ($subtitleReviewTimestamp -ge $outputDuration) {
            Stop-Build 'SUBTITLE_REVIEW_TIMESTAMP_OUTSIDE_OUTPUT'
        }
        $subtitleFramePath = Join-Path $stagedReviewDirectory 'review-subtitle.png'
        Export-ReviewFrame -Ffmpeg $ffmpeg -VideoPath $stagedOutputPath `
            -Timestamp $subtitleReviewTimestamp -Destination $subtitleFramePath `
            -FailureCode 'SUBTITLE_REVIEW_FRAME_EXTRACTION_FAILED'
        $reviewFramePaths += $subtitleFramePath
    }

    foreach ($framePath in $reviewFramePaths) {
        Publish-StagedFile -Source $framePath `
            -Destination (Join-Path $reviewDirectory (Split-Path -Leaf $framePath)) `
            -FailureCode 'REVIEW_FRAME_PUBLISH_FAILED'
    }
    Publish-StagedFile -Source $stagedProbeJsonPath -Destination $probeJsonPath `
        -FailureCode 'FFPROBE_JSON_PUBLISH_FAILED'
    Publish-StagedFile -Source $stagedOutputPath -Destination $outputPath `
        -FailureCode 'OUTPUT_MP4_PUBLISH_FAILED'

    Write-Output 'SHOWCASE_BUILD_STATUS=verified'
    Write-Output ("SHOWCASE_OUTPUT={0}" -f $outputPath)
    Write-Output ("SHOWCASE_FFPROBE_JSON={0}" -f $probeJsonPath)
    Write-Output ("SHOWCASE_REVIEW_FRAMES={0}" -f $reviewDirectory)
}
catch {
    $exitCode = 1
    $failureCode = 'UNEXPECTED_FAILURE'
    if ($_.Exception.Message.StartsWith('SHOWCASE_CODE:', [StringComparison]::Ordinal)) {
        $failureCode = $_.Exception.Message.Substring('SHOWCASE_CODE:'.Length)
    }
    [Console]::Error.WriteLine('SHOWCASE_BUILD_FAILED={0}', $failureCode)
    if ($failureCode -eq 'UNEXPECTED_FAILURE') {
        [Console]::Error.WriteLine(
            'SHOWCASE_BUILD_DETAIL={0}:line-{1}',
            $_.Exception.GetType().Name,
            $_.InvocationInfo.ScriptLineNumber
        )
    }
}
finally {
    Remove-SafeSubtitleTemporaryDirectory -Path $subtitleTemporaryRoot
    Remove-SafeBuildStagingDirectory -Path $buildStagingRoot -ExpectedParent $buildStagingParent
}

if ($exitCode -ne 0) {
    exit $exitCode
}
