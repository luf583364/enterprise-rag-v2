#requires -Version 5.1

<#
.SYNOPSIS
Start the enterprise-rag-v2 API and web development servers together.

.DESCRIPTION
Uses the repository's checked-in development conventions:
- API: apps/api/.venv/Scripts/python.exe -m app.main --no-reload (127.0.0.1:5100)
- Web: npm run dev (127.0.0.1:5173)

Every start checks the local database against the current Alembic head.
Pending upgrades are backed up and rehearsed before the live database changes.
Healthy repository-owned API processes are reused; -RestartApi explicitly
restarts them. Unidentified listeners are never stopped or reused.
Verified frozen maintenance runtimes are reuse-only, including with -RestartApi;
their restart, database upgrade, or failed-readiness recovery requires maintenance.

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
    [switch]$StructuredOutput,
    [switch]$RestartApi,
    [ValidateRange(30, 600)][int]$ApiTimeoutSeconds = 120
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
            -ArgumentList $arguments -WindowStyle Hidden | Out-Null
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

function Start-RepositoryApi {
    $previousIdentityPath = $env:V2_RUNTIME_IDENTITY_FILE
    if ([string]::IsNullOrWhiteSpace($previousIdentityPath)) {
        $identityDirectory = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'enterprise-rag-v2\runtime-identities'
        New-Item -ItemType Directory -Path $identityDirectory -Force | Out-Null
        $env:V2_RUNTIME_IDENTITY_FILE = Join-Path $identityDirectory "api-$([guid]::NewGuid().ToString('N')).json"
    }
    try {
        Write-Host "Local API startup identity: $env:V2_RUNTIME_IDENTITY_FILE"
        return Start-DevelopmentTerminal -Title 'enterprise-rag-v2 API' `
            -WorkingDirectory $apiRoot -Command "`$env:PYTHONFAULTHANDLER='1'; & '$python' -m app.main --no-reload" -LogName 'api'
    }
    finally {
        $env:V2_RUNTIME_IDENTITY_FILE = $previousIdentityPath
    }
}

$rootBytes = [System.Text.Encoding]::UTF8.GetBytes($repositoryRoot.ToLowerInvariant())
$rootHash = [System.BitConverter]::ToString([System.Security.Cryptography.SHA256]::Create().ComputeHash($rootBytes)).Replace('-', '')
$startupMutex = [System.Threading.Mutex]::new($false, "Local\DHE-Startup-$rootHash")
$ownsStartupMutex = $false
try {
    try { $ownsStartupMutex = $startupMutex.WaitOne(0) }
    catch [System.Threading.AbandonedMutexException] { $ownsStartupMutex = $true }
    if (-not $ownsStartupMutex) {
        Write-LauncherEvent -State 'ENVIRONMENT_ERROR' -Status 'error' `
            -Message 'Another startup is already running for this repository.' -Service 'environment' -ErrorCode 'ENVIRONMENT_ERROR'
        throw 'Another startup is in progress.'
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

# Only exact repository-owned Python launch roots may be stopped. A bare port
# listener is never sufficient proof of ownership.
function Get-OwnedApiRoots {
    $cacheOption = '(?:\s+-X\s+(?:"pycache_prefix=(?<cache>[^"]+)"|pycache_prefix=(?<cache>[^\s"]+)))?'
    $pattern = '^\s*"?' + [regex]::Escape($python) + '"?(?:\s+-B)?' + $cacheOption + '\s+-m\s+app\.main(?:\s+--no-reload)?\s*$'
    foreach ($process in @(Get-CimInstance Win32_Process -Filter "Name='python.exe'")) {
        if ($process.CommandLine -notmatch $pattern) { continue }
        # Cache isolation changes Python startup flags, not ownership of this exact venv.
        if ($Matches['cache']) {
            $cache = $Matches['cache']
            try { $resolved = [System.IO.Path]::GetFullPath($cache) } catch { continue }
            if ($resolved -ne $cache -or -not $resolved.StartsWith($repositoryRoot + '\', [System.StringComparison]::OrdinalIgnoreCase)) { continue }
        }
        $process
    }
}

# Frozen maintenance runtimes may be connected to, but never stopped/replaced by this launcher.
function Get-ReusableReleaseApiRoots {
    $artifacts = Join-Path $repositoryRoot 'artifacts'
    $runtimePattern = '^' + [regex]::Escape($artifacts) + '\\[^\\]+\\runtime-[^\\]+\\venv\\Scripts\\python\.exe$'
    foreach ($process in @(Get-CimInstance Win32_Process -Filter "Name='python.exe'")) {
        if ($process.ExecutablePath -notmatch $runtimePattern) { continue }
        $executable = [System.IO.Path]::GetFullPath($process.ExecutablePath)
        if ($executable -ne $process.ExecutablePath) { continue }
        $runtimeRoot = Split-Path (Split-Path (Split-Path $executable -Parent) -Parent) -Parent
        $manifestPath = Join-Path $runtimeRoot 'runtime-manifest.json'
        if (-not (Test-Path -LiteralPath $manifestPath -PathType Leaf)) { continue }
        # Run labels vary; keep the cache inside one sibling directory of the verified runtime.
        $cachePattern = [regex]::Escape((Split-Path $runtimeRoot -Parent)) + '\\[\w-]+\\empty-pycache'
        $commandPattern = '^\s*"?' + [regex]::Escape($executable) + '"?(?:\s+-B)?(?:\s+-X\s+"?pycache_prefix=' + $cachePattern + '"?)?\s+-m\s+app\.main\s+--no-reload\s*$'
        if ($process.CommandLine -notmatch $commandPattern) { continue }
        try {
            $manifest = Get-Content -LiteralPath $manifestPath -Raw -Encoding UTF8 | ConvertFrom-Json
            $expectedHash = $manifest.files.'venv/Scripts/python.exe'
            if ($manifest.runtime_sha256 -notmatch '^[a-f0-9]{64}$' -or $expectedHash -notmatch '^[a-f0-9]{64}$') { continue }
            if ((Get-FileHash -LiteralPath $executable -Algorithm SHA256).Hash -ne $expectedHash) { continue }
        } catch { continue }
        $process
    }
}

function Get-OwnedProcessTreeIds {
    param([array]$Roots)
    $processes = @(Get-CimInstance Win32_Process)
    $ownedIds = [System.Collections.Generic.HashSet[int]]::new()
    foreach ($root in $Roots) { [void]$ownedIds.Add([int]$root.ProcessId) }
    do {
        $changed = $false
        foreach ($item in $processes) {
            if ($ownedIds.Contains([int]$item.ParentProcessId) -and $ownedIds.Add([int]$item.ProcessId)) { $changed = $true }
        }
    } while ($changed)
    return ,$ownedIds
}

function Assert-OwnedListener {
    param([array]$Roots, [int]$Port = 5100)
    if (-not (Test-LocalPortOpen -Port $Port)) { return }
    $ownedIds = Get-OwnedProcessTreeIds -Roots $Roots
    $listeners = @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction Stop)
    if ($listeners.Count -eq 0) { throw "Unable to identify the listener on port $Port." }
    foreach ($listener in $listeners) {
        if (-not $ownedIds.Contains([int]$listener.OwningProcess)) {
            throw "Port $Port is occupied by an unidentified process; refusing to reuse it."
        }
    }
}

function Stop-OwnedProcessTrees {
    param([array]$Roots, [int]$Port = 5100)
    $ownedIds = Get-OwnedProcessTreeIds -Roots $Roots
    # Stop reloader parents first so children cannot be respawned during migration.
    foreach ($root in $Roots) { Stop-Process -Id $root.ProcessId -Force -ErrorAction SilentlyContinue }
    foreach ($ownedId in $ownedIds) { Stop-Process -Id $ownedId -Force -ErrorAction SilentlyContinue }
    $deadline = (Get-Date).AddSeconds(10)
    while ((Get-Date) -lt $deadline) {
        if (-not (Test-LocalPortOpen -Port $Port)) { return }
        Start-Sleep -Milliseconds 200
    }
    throw "Port $Port is still occupied after stopping its owned processes."
}

function Get-OwnedEmbeddingRoots {
    $pattern = '^\s*"?' + [regex]::Escape($python) + '"?\s+-m\s+app\.cli\.local_kb_embedding\s*$'
    Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -match $pattern }
}

function Start-LocalEmbedding {
    param($Endpoint, [switch]$Restart, [switch]$Preserve)
    $port = [int]$Endpoint.port
    $roots = @(Get-OwnedEmbeddingRoots)
    Assert-OwnedListener -Roots $roots -Port $port
    if ($Restart -and $roots.Count -gt 0) {
        Stop-OwnedProcessTrees -Roots $roots -Port $port
        $roots = @()
    }

    try {
        if ($roots.Count -eq 0) {
            New-Item -ItemType Directory -Path $launcherRuntimeRoot -Force | Out-Null
            Start-Process -FilePath $python -WorkingDirectory $apiRoot `
                -ArgumentList '-m', 'app.cli.local_kb_embedding' -WindowStyle Hidden `
                -RedirectStandardOutput (Join-Path $launcherRuntimeRoot 'embedding.stdout.log') `
                -RedirectStandardError (Join-Path $launcherRuntimeRoot 'embedding.stderr.log')
        }
        $healthUri = "http://127.0.0.1:$port/healthz"
        Wait-ForHttpEndpoint -Uri $healthUri -Name 'Local KB embedding' -TimeoutSeconds $ApiTimeoutSeconds
        Assert-OwnedListener -Roots @(Get-OwnedEmbeddingRoots) -Port $port
        $health = Invoke-RestMethod -Uri $healthUri -TimeoutSec 2 -MaximumRedirection 0
        if ($health.status -ne 'ok' -or $health.model -cne $Endpoint.model -or $health.dimensions -le 0) {
            throw 'The local embedding service did not load the configured model.'
        }
    } catch {
        if (-not $Preserve -or $roots.Count -eq 0) {
            Stop-OwnedProcessTrees -Roots @(Get-OwnedEmbeddingRoots) -Port $port
        }
        throw
    }
}

function Test-ApiPackagesCurrent {
    param([string]$Interpreter, [string[]]$Packages)
    $report = [System.IO.Path]::GetTempFileName()
    try {
        & $Interpreter -m pip --disable-pip-version-check install --quiet --dry-run --report $report @Packages | Out-Host
        if ($LASTEXITCODE -ne 0) { throw 'Unable to resolve API dependencies.' }
        $plan = Get-Content -LiteralPath $report -Raw -Encoding UTF8 | ConvertFrom-Json
        return $plan.install.Count -eq 0
    } finally {
        Remove-Item -LiteralPath $report -Force
    }
}

function Sync-DesktopApiDependencies {
    # Called under the startup mutex, before migrations and service reuse.
    Push-Location -LiteralPath $apiRoot
    try {
        $packages = @(& $python -c "import tomllib; print(*tomllib.load(open('pyproject.toml','rb'))['project']['dependencies'],sep=chr(10))")
        if ($LASTEXITCODE -ne 0 -or $packages.Count -eq 0) { throw 'Unable to read the API dependency manifest.' }
        $owned = @(Get-OwnedApiRoots)
        $releases = @(Get-ReusableReleaseApiRoots)
        Assert-OwnedListener -Roots @($owned + $releases)
        foreach ($release in $releases) {
            if (-not (Test-ApiPackagesCurrent $release.ExecutablePath $packages)) {
                throw 'The active maintenance runtime needs a controlled dependency update.'
            }
        }
        if (-not (Test-ApiPackagesCurrent $python $packages)) {
            if ($owned.Count) {
                Assert-OwnedListener -Roots $owned
                Stop-OwnedProcessTrees -Roots $owned
            }
            & $python -m pip --disable-pip-version-check install --quiet @packages
            if ($LASTEXITCODE -ne 0) { throw 'API dependency installation failed.' }
        }
        & $python -m pip --disable-pip-version-check check
        if ($LASTEXITCODE -ne 0) { throw 'Installed API packages have incompatible dependencies.' }
        # Bound startup even if an incompatible SQLite worker hangs during shutdown.
        & $python -c "import subprocess,sys; sys.exit(subprocess.run([sys.executable,'-m','app.check_chat_runtime'], timeout=60).returncode)"
        if ($LASTEXITCODE -ne 0) { throw 'Enabled chat runtime could not load.' }
    } finally { Pop-Location }
}

try {
    Push-Location -LiteralPath $apiRoot
    try {
        $embeddingConfig = & $python -m app.cli.local_kb_embedding --check
        if ($LASTEXITCODE -ne 0) { throw 'Local knowledge-base embedding configuration check failed.' }
    } finally { Pop-Location }
    $embeddingEndpoint = $embeddingConfig | ConvertFrom-Json
    if ($null -ne $embeddingEndpoint) {
        if ($embeddingEndpoint.port -in @(5100, 5173)) { throw 'The local embedding port conflicts with the shared service.' }
        Assert-OwnedListener -Roots @(Get-OwnedEmbeddingRoots) -Port $embeddingEndpoint.port
    }
} catch {
    Write-LauncherEvent -State 'ENVIRONMENT_ERROR' -Status 'error' `
        -Message 'Local knowledge-base embedding is misconfigured or its port is in use. See the detailed log.' `
        -Service 'environment' -ErrorCode 'ENVIRONMENT_ERROR'
    throw
}

if ($LauncherMode) {
    try {
        Sync-DesktopApiDependencies
    } catch {
        Write-LauncherEvent -State 'ENVIRONMENT_ERROR' -Status 'error' `
            -Message 'API dependency synchronization failed. See the detailed log.' -Service 'api' -ErrorCode 'ENVIRONMENT_ERROR'
        throw
    }
}
Write-LauncherEvent -State 'CHECKING_ENVIRONMENT' -Status 'success' `
    -Message 'The local development environment check passed.' -Service 'environment'
Write-LauncherEvent -State 'CHECKING_DATABASE' -Status 'running' `
    -Message 'Checking the database revision and local API process.' -Service 'database'
try {
    $needsMigration = $false
    if (-not $SkipMigrations) {
        Push-Location -LiteralPath $apiRoot
        try {
            & $python -m app.prepare_database --check
            $migrationCode = $LASTEXITCODE
            if ($migrationCode -notin @(0, 10)) { throw "Database check failed: $migrationCode" }
            $needsMigration = $migrationCode -eq 10
        } finally { Pop-Location }
    }
    $ownedRoots = @(Get-OwnedApiRoots)
    $releaseRoots = @(Get-ReusableReleaseApiRoots)
    $reuseReleaseApi = $releaseRoots.Count -gt 0
    Assert-OwnedListener -Roots @($ownedRoots + $releaseRoots)
    if ($reuseReleaseApi) {
        Assert-OwnedListener -Roots $releaseRoots
        if ($needsMigration) { throw 'A maintenance-managed API is running; database upgrades require the controlled maintenance procedure.' }
        Write-Host 'Preserving the maintenance-managed API. Desktop startup will connect without restarting it.'
    }
    $legacyReloaders = @($ownedRoots | Where-Object { $_.CommandLine -notmatch '--no-reload' })
    if (-not $reuseReleaseApi -and ($needsMigration -or $legacyReloaders.Count -gt 0 -or $RestartApi)) {
        if ($ownedRoots.Count -gt 0) {
            Write-Host 'Stopping repository-owned API processes before database preparation...'
            Stop-OwnedProcessTrees -Roots $ownedRoots
        }
        if (Test-LocalPortOpen -Port 5100) {
            throw 'Port 5100 belongs to an unidentified process. Automatic migration/restart refused.'
        }
    }
    if ($needsMigration) {
        Write-LauncherEvent -State 'CHECKING_DATABASE' -Status 'running' `
            -Message 'Backing up and upgrading the local database.' -Service 'database'
        Push-Location -LiteralPath $apiRoot
        try {
            & $python -m app.prepare_database
            if ($LASTEXITCODE -ne 0) { throw "Database preparation failed: $LASTEXITCODE" }
        } finally { Pop-Location }
    }
} catch {
    $startupFailure = [string]$_.Exception.Message
    if ($startupFailure -like '*Port 5100*') {
        Write-LauncherEvent -State 'API_START_ERROR' -Status 'error' `
            -Message 'Port 5100 is already in use. Stop the existing API process and retry.' `
            -Service 'api' -ErrorCode 'API_START_ERROR'
    } else {
        Write-LauncherEvent -State 'MIGRATION_ERROR' -Status 'error' `
            -Message 'Database preparation failed. See the detailed log and preserved backup.' `
            -Service 'database' -ErrorCode 'MIGRATION_ERROR'
    }
    throw
}
Write-LauncherEvent -State 'CHECKING_DATABASE' -Status 'success' `
    -Message $(if ($SkipMigrations) { 'Database migration skipped by explicit request.' } else { 'The database is at the current revision.' }) `
    -Service 'database' -Metadata @{ skipped = [bool]$SkipMigrations }

if ($null -ne $embeddingEndpoint) {
    try {
        Start-LocalEmbedding -Endpoint $embeddingEndpoint -Restart:($RestartApi -and -not $reuseReleaseApi) `
            -Preserve:$reuseReleaseApi
    } catch {
        Write-LauncherEvent -State 'API_START_ERROR' -Status 'error' `
            -Message 'Local knowledge-base embedding did not become ready. See embedding.stderr.log.' `
            -Service 'api' -ErrorCode 'API_START_ERROR'
        throw
    }
}

$apiAlreadyRunning = Test-LocalPortOpen -Port 5100
$ownedRoots = @(@(Get-OwnedApiRoots) + @(Get-ReusableReleaseApiRoots))
if ($apiAlreadyRunning -or $ownedRoots.Count -gt 0) {
    if ($ownedRoots.Count -eq 0) {
        Write-LauncherEvent -State 'API_START_ERROR' -Status 'error' `
            -Message 'Port 5100 is occupied by an unidentified service.' -Service 'api' -ErrorCode 'API_START_ERROR'
        throw 'Refusing to reuse an unidentified listener on port 5100.'
    }
    Write-LauncherEvent -State 'STARTING_API' -Status 'success' `
        -Message 'Reusing the verified repository API process.' -Service 'api' `
        -Metadata @{ reused = $true; created = $false; maintenance_managed = $reuseReleaseApi }
    Write-LauncherEvent -State 'WAITING_FOR_API' -Status 'running' `
        -Message 'Waiting for API initialization and local model warmup.' -Service 'api'
    try {
        Wait-ForHttpEndpoint -Uri 'http://127.0.0.1:5100/readyz' -Name 'Backend' -TimeoutSeconds $ApiTimeoutSeconds
    } catch {
        Write-LauncherEvent -State 'API_TIMEOUT' -Status 'error' `
            -Message $(if ($reuseReleaseApi) { 'The maintenance-managed API is not ready. It was preserved; inspect its maintenance logs.' } else { 'The API did not become ready. Retry will restart the owned failed process.' }) `
            -Service 'api' -ErrorCode 'API_TIMEOUT'
        if (-not $reuseReleaseApi) { Stop-OwnedProcessTrees -Roots @(Get-OwnedApiRoots) }
        throw
    }
    Write-LauncherEvent -State 'WAITING_FOR_API' -Status 'success' `
        -Message 'The API service is ready.' -Service 'api' -Metadata @{ reused = $true }
} else {
    Write-LauncherEvent -State 'STARTING_API' -Status 'running' `
        -Message 'Starting the API service.' -Service 'api'
    try {
        $apiProcess = Start-RepositoryApi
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
        Wait-ForHttpEndpoint -Uri 'http://127.0.0.1:5100/readyz' -Name 'Backend' -TimeoutSeconds $ApiTimeoutSeconds
    }
    catch {
        Write-LauncherEvent -State 'API_TIMEOUT' -Status 'error' `
            -Message 'The API did not pass its health check before the timeout.' -Service 'api' `
            -ErrorCode 'API_TIMEOUT'
        Stop-OwnedProcessTrees -Roots @(Get-OwnedApiRoots)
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

} finally {
    if ($ownsStartupMutex) { $startupMutex.ReleaseMutex() }
    $startupMutex.Dispose()
}
