# Run only extracted launcher helpers with fake processes; never stops a real service.
$ErrorActionPreference = 'Stop'
$repo = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$tokens = $null
$parseErrors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile((Join-Path $repo 'start-dev.ps1'), [ref]$tokens, [ref]$parseErrors)
if ($parseErrors.Count) { throw ($parseErrors | Out-String) }
foreach ($name in @('Get-OwnedApiRoots', 'Get-OwnedApiTreeIds', 'Assert-OwnedApiListener', 'Stop-OwnedApiTrees', 'Wait-ForHttpEndpoint')) {
    $node = $ast.Find({ param($item) $item -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $item.Name -eq $name }, $true)
    . ([scriptblock]::Create($node.Extent.Text))
}
$python = 'E:\repo with space\apps\api\.venv\Scripts\python.exe'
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
