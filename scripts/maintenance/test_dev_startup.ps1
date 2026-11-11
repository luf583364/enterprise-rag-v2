# Run only extracted launcher helpers with fake processes; never stops a real service.
$ErrorActionPreference = 'Stop'
$repo = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$tokens = $null
$parseErrors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile((Join-Path $repo 'start-dev.ps1'), [ref]$tokens, [ref]$parseErrors)
if ($parseErrors.Count) { throw ($parseErrors | Out-String) }
foreach ($name in @('Get-OwnedApiRoots', 'Get-ReusableReleaseApiRoots', 'Get-OwnedApiTreeIds', 'Assert-OwnedApiListener', 'Stop-OwnedApiTrees', 'Wait-ForHttpEndpoint', 'Sync-DesktopApiDependencies')) {
    $node = $ast.Find({ param($item) $item -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $item.Name -eq $name }, $true)
    . ([scriptblock]::Create($node.Extent.Text))
}
$python = 'E:\repo with space\apps\api\.venv\Scripts\python.exe'
$repositoryRoot = 'E:\repo with space'
$script:fakeProcesses = @(
    [pscustomobject]@{ ProcessId=100; ParentProcessId=1; CommandLine=('"' + $python + '" -m app.main --no-reload') },
    [pscustomobject]@{ ProcessId=101; ParentProcessId=100; CommandLine='system python child' },
    [pscustomobject]@{ ProcessId=102; ParentProcessId=101; CommandLine='server worker' },
    [pscustomobject]@{ ProcessId=900; ParentProcessId=1; CommandLine='"E:\other\python.exe" -m app.main' },
    [pscustomobject]@{ ProcessId=901; ParentProcessId=1; CommandLine=('"' + $python + '" -m app.main_extra') }
)
function Get-CimInstance { param($ClassName, $Filter) return $script:fakeProcesses }
$script:portOpen = $true
function Test-LocalPortOpen { param($Port) return $script:portOpen }
$script:listener = 102
function Get-NetTCPConnection { param($LocalPort, $State, $ErrorAction) return [pscustomobject]@{ OwningProcess=$script:listener } }
$roots = @(Get-OwnedApiRoots)
if ($roots.Count -ne 1 -or $roots[0].ProcessId -ne 100) { throw 'Ownership matching failed.' }
Assert-OwnedApiListener -Roots $roots
$script:listener = 900
$rejected = $false
try { Assert-OwnedApiListener -Roots $roots } catch { $rejected = $true }
if (-not $rejected) { throw 'Unrelated listener was accepted.' }
$script:stopped = [System.Collections.Generic.List[int]]::new()
function Stop-Process { param($Id, [switch]$Force, $ErrorAction) $script:stopped.Add($Id) }
$script:portOpen = $false
Stop-OwnedApiTrees -Roots $roots
if (@($script:stopped | Select-Object -Unique).Count -ne 3 -or $script:stopped.Contains(900) -or $script:stopped.Contains(901)) {
    throw 'Process cleanup exceeded the owned tree.'
}
$script:requests = 0
function Invoke-WebRequest {
    param([switch]$UseBasicParsing, $Uri, $TimeoutSec)
    $script:requests++
    if ($script:requests -lt 3) { throw 'Warming up' }
    return [pscustomobject]@{ StatusCode=200 }
}
function Start-Sleep { param($Milliseconds) }
Wait-ForHttpEndpoint -Uri 'http://127.0.0.1:5100/readyz' -Name 'Backend' -TimeoutSeconds 2
if ($script:requests -ne 3) { throw 'Readiness retry failed.' }
Write-Output 'PASS: PowerShell syntax, owned roots, descendant listener, foreign listener rejection, bounded process cleanup, readiness retry.'

$repositoryRoot = 'E:\repo with space'
$releasePython = "$repositoryRoot\artifacts\release-check\runtime-v2\venv\Scripts\python.exe"
$releaseCommand = '"' + $releasePython + '" -B -X "pycache_prefix=' + $repositoryRoot + '\artifacts\release-check\maintenance-test\empty-pycache" -m app.main --no-reload'
$script:fakeProcesses += @(
    [pscustomobject]@{ ProcessId=200; ParentProcessId=1; ExecutablePath=$releasePython; CommandLine=$releaseCommand },
    [pscustomobject]@{ ProcessId=201; ParentProcessId=200; ExecutablePath='frozen python child'; CommandLine='server worker' },
    [pscustomobject]@{ ProcessId=902; ParentProcessId=1; ExecutablePath=$releasePython; CommandLine=($releaseCommand + ' --reload') },
    [pscustomobject]@{ ProcessId=903; ParentProcessId=1; ExecutablePath=$releasePython; CommandLine=$releaseCommand.Replace('app.main','app.main_extra') },
    [pscustomobject]@{ ProcessId=904; ParentProcessId=1; ExecutablePath=$releasePython.Replace('repo with space','another repo'); CommandLine=$releaseCommand },
    [pscustomobject]@{ ProcessId=905; ParentProcessId=1; ExecutablePath=$releasePython; CommandLine=$releaseCommand.Replace('maintenance-test\empty-pycache','..\foreign-cache') }
)
$script:manifestExists = $true
$script:actualHash = 'a' * 64
function Test-Path { param($LiteralPath,$PathType) return $script:manifestExists }
function Get-Content { param($LiteralPath,[switch]$Raw,$Encoding) return ('{"runtime_sha256":"' + ('b'*64) + '","files":{"venv/Scripts/python.exe":"' + ('a'*64) + '"}}') }
function Get-FileHash { param($LiteralPath,$Algorithm) return [pscustomobject]@{Hash=$script:actualHash} }
$releaseRoots = @(Get-ReusableReleaseApiRoots)
if ($releaseRoots.Count -ne 1 -or $releaseRoots[0].ProcessId -ne 200) { throw 'Release runtime matching failed.' }
$script:portOpen=$true
$script:listener=201
Assert-OwnedApiListener -Roots $releaseRoots
$script:listener=900
$rejected=$false
try { Assert-OwnedApiListener -Roots $releaseRoots } catch { $rejected=$true }
if (-not $rejected) { throw 'Release reuse accepted an unrelated listener.' }
$script:actualHash='c'*64
if (@(Get-ReusableReleaseApiRoots).Count) { throw 'Mismatched runtime executable was accepted.' }
$script:actualHash='a'*64
$script:manifestExists=$false
if (@(Get-ReusableReleaseApiRoots).Count) { throw 'Unregistered runtime was accepted.' }
$script:portOpen=$false
$script:stopped.Clear()
Stop-OwnedApiTrees -Roots @(Get-OwnedApiRoots)
if ($script:stopped.Contains(200) -or $script:stopped.Contains(201)) { throw 'Maintenance runtime entered development cleanup.' }
Write-Output 'PASS: frozen-runtime reuse, quoted paths/cache flags, unknown command/path/hash rejection, manifest required, release listener identity, cleanup separation.'

# Maintenance directory labels do not identify ownership; the verified executable and tree do.
$script:manifestExists=$true
$script:actualHash='a'*64
foreach ($runName in @('attachment-reload-20261025-01', 'attachment-reload-20261025-02', 'approved_reload_03')) {
    $script:fakeProcesses = @(
        [pscustomobject]@{ ProcessId=200; ParentProcessId=1; ExecutablePath=$releasePython; CommandLine=$releaseCommand.Replace('maintenance-test', $runName) }
    )
    $matched = @(Get-ReusableReleaseApiRoots)
    if ($matched.Count -ne 1 -or $matched[0].ProcessId -ne 200) { throw "Verified maintenance run rejected: $runName" }
}
foreach ($cache in @('..\foreign-cache', 'attachment-reload\..\empty-pycache', 'nested\run\empty-pycache')) {
    $script:fakeProcesses[0].CommandLine = $releaseCommand.Replace('maintenance-test\empty-pycache', $cache)
    if (@(Get-ReusableReleaseApiRoots).Count) { throw "Unsafe cache location accepted: $cache" }
}
Write-Output 'PASS: maintenance directory labels vary; traversal and nested cache locations remain rejected.'

# Normal workspace Python may use bytecode/cache isolation during a controlled reload.
$cache = "$repositoryRoot\docs\reports\model-addition\fresh-pycache"
foreach ($flags in @('-B', ('-B -X "pycache_prefix=' + $cache + '"'), ('-X "pycache_prefix=' + $cache + '"'))) {
    $script:fakeProcesses = @(
        [pscustomobject]@{ ProcessId=300; ParentProcessId=1; CommandLine=('"' + $python + '" ' + $flags + ' -m app.main --no-reload') },
        [pscustomobject]@{ ProcessId=301; ParentProcessId=300; CommandLine='system python child' }
    )
    $matched = @(Get-OwnedApiRoots)
    if ($matched.Count -ne 1 -or $matched[0].ProcessId -ne 300) { throw "Workspace Python flags rejected: $flags" }
    $script:portOpen=$true
    $script:listener=301
    Assert-OwnedApiListener -Roots $matched
}
foreach ($flags in @('-X dev', '-c print(1)', ('-X "pycache_prefix=' + $repositoryRoot + '\..\foreign-cache"'), '-X pycache_prefix=E:\foreign-cache', ('-X "pycache_prefix=' + $repositoryRoot + '-other\cache"'), '-X pycache_prefix=relative-cache')) {
    $script:fakeProcesses[0].CommandLine = '"' + $python + '" ' + $flags + ' -m app.main --no-reload'
    if (@(Get-OwnedApiRoots).Count) { throw "Unsafe workspace Python flags accepted: $flags" }
}
$script:fakeProcesses[0].CommandLine = '"E:\other\python.exe" -B -m app.main --no-reload'
if (@(Get-OwnedApiRoots).Count) { throw 'Cache flags bypassed executable identity.' }
Write-Output 'PASS: workspace bytecode/cache flags and descendant listener; foreign executables, unknown flags, external/relative/traversal caches rejected.'

$apiRoot = Join-Path $repo 'apps\api'
$python = 'Invoke-FakeApiPython'
$calls = [System.Collections.Generic.List[string]]::new()
function Invoke-FakeApiPython {
    $global:LASTEXITCODE = 0
    if ($args[0] -eq '-c') {
        if ($args[1] -like '*app.check_chat_runtime*') { $calls.Add('probe'); return }
        return 'example==1'
    }
    if ($args -contains 'install') {
        $calls.Add('install')
        $global:LASTEXITCODE = $installExit
    } elseif ($args -contains 'check') { $calls.Add('check') }
}
function Get-OwnedApiRoots { 'development' }
function Get-ReusableReleaseApiRoots { if ($frozen) { [pscustomobject]@{ExecutablePath='release'} } }
function Assert-OwnedApiListener { param($Roots) }
function Stop-OwnedApiTrees { param($Roots) $calls.Add('stop') }
function Test-ApiPackagesCurrent { param($Interpreter, $Packages) return $current }
$current=$true; $frozen=$false; $installExit=0
Sync-DesktopApiDependencies
if (($calls -join ',') -ne 'check,probe') { throw 'Matching dependencies should preserve the running API.' }
$current=$false; $calls.Clear()
Sync-DesktopApiDependencies
if (($calls -join ',') -ne 'stop,install,check,probe') { throw 'Changed packages must load in a fresh API.' }
$installExit=1; $calls.Clear(); $rejected=$false
try { Sync-DesktopApiDependencies } catch { $rejected=$true }
if (-not $rejected -or ($calls -join ',') -ne 'stop,install') { throw 'Failed install continued startup.' }
$frozen=$true; $calls.Clear(); $rejected=$false
try { Sync-DesktopApiDependencies } catch { $rejected=$true }
if (-not $rejected -or $calls.Count) { throw 'Incompatible maintenance runtime entered the update path.' }
Write-Output 'PASS: matching packages, owned API restart on drift, failed install, protected maintenance runtime.'
