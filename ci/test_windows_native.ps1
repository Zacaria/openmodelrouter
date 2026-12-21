# Parse the native adapter and exercise its fail-closed host guard. No GUI claim.
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$target = Join-Path $PSScriptRoot 'windows_native.ps1'
$tokens = $null
$parseErrors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile($target, [ref]$tokens, [ref]$parseErrors)
if ($parseErrors.Count -ne 0) { throw ($parseErrors | Out-String) }
$stops = @($ast.FindAll({ param($node)
    $node -is [System.Management.Automation.Language.CommandAst] -and $node.GetCommandName() -eq 'Stop-Process'
}, $true))
if ($stops.Count -ne 1) { throw 'Expected exactly one scoped process cleanup site' }
$parameters = @($stops[0].CommandElements | Where-Object { $_ -is [System.Management.Automation.Language.CommandParameterAst] } | ForEach-Object { $_.ParameterName })
if ('Id' -notin $parameters -or 'Name' -in $parameters) { throw 'Cleanup must use scoped IDs, not names' }
$old = $env:GITHUB_ACTIONS
try {
    $env:GITHUB_ACTIONS = 'false'
    $rejected = $false
    try { & $target -Action State -Root 'unowned-test-root' } catch {
        if ($_.Exception.Message -ne 'hosted_windows_required') { throw }
        $rejected = $true
    }
    if (-not $rejected) { throw 'Native adapter accepted a non-hosted environment' }
} finally {
    $env:GITHUB_ACTIONS = $old
}
# Execute the exact Runtime AST body in a child so its `exit` cannot end these tests.
# Only filesystem fixtures are used; no host guard is changed and no exe is launched.
$runtimeBlocks = @($ast.FindAll({ param($node)
    $node -is [System.Management.Automation.Language.IfStatementAst] -and
    $node.Clauses[0].Item1.Extent.Text -eq '$Action -eq ''Runtime'''
}, $true))
if ($runtimeBlocks.Count -ne 1) { throw 'Expected exactly one Runtime branch' }
$runtimeBody = $runtimeBlocks[0].Clauses[0].Item2.Extent.Text
$runtimeCommand = '$ErrorActionPreference = ''Stop''; Set-StrictMode -Version Latest; & ' + $runtimeBody
$pwsh = (Get-Process -Id $PID).Path
$fixture = Join-Path ([IO.Path]::GetTempPath()) ('omr-runtime-test-' + [Guid]::NewGuid().ToString('N'))
$oldProgramFiles = ${env:ProgramFiles(x86)}
try {
    ${env:ProgramFiles(x86)} = $fixture
    $runtimeRoot = Join-Path $fixture 'Microsoft/EdgeWebView/Application'
    foreach ($version in @('123.0.0.0', '124.0.0.0', '125.0.0.0', 'invalid-version')) {
        $folder = Join-Path $runtimeRoot $version
        [IO.Directory]::CreateDirectory($folder) | Out-Null
        if ($version -ne '125.0.0.0') {
            [IO.File]::WriteAllBytes((Join-Path $folder 'msedgewebview2.exe'), [byte[]]@())
        }
    }
    $output = & $pwsh -NoProfile -Command $runtimeCommand 2>&1
    if ($LASTEXITCODE -ne 0) { throw "Runtime branch failed: $($output | Out-String)" }
    $result = ($output | Out-String) | ConvertFrom-Json
    if ($result.version -cne '124.0.0.0' -or $result.folder -cne (Join-Path $runtimeRoot '124.0.0.0')) {
        throw 'Runtime branch did not select the latest complete version'
    }
    # Keep directories, but remove only this test's zero-byte executable fixtures.
    foreach ($version in @('123.0.0.0', '124.0.0.0', 'invalid-version')) {
        Remove-Item -LiteralPath (Join-Path (Join-Path $runtimeRoot $version) 'msedgewebview2.exe')
    }
    $output = & $pwsh -NoProfile -Command $runtimeCommand 2>&1
    if ($LASTEXITCODE -eq 0 -or ($output | Out-String) -notmatch 'webview2_runtime_not_installed') {
        throw 'Runtime branch did not reject an installation without an executable'
    }
} finally {
    ${env:ProgramFiles(x86)} = $oldProgramFiles
    if (Test-Path -LiteralPath $fixture) { Remove-Item -LiteralPath $fixture -Recurse -Force }
}
# Execute the exact cleanup branch/functions with synthetic process inventory.
# Child-local command overrides never stop real processes or bypass host guards.
$cleanupBranch = @($ast.FindAll({ param($node)
    $node -is [System.Management.Automation.Language.IfStatementAst] -and
    $node.Clauses[0].Item1.Extent.Text -eq '$Action -eq ''Cleanup'''
}, $true))[0].Clauses[0].Item2.Extent.Text
$cleanupFunctions = @($ast.FindAll({ param($node)
    $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and
    $node.Name -in @('ScopedProcesses', 'CleanupOwnedProcesses')
}, $true) | ForEach-Object { $_.Extent.Text }) -join "`n"
$cleanupFixture = @'
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
# The exact production functions are parsed only AFTER this child-local clock
# binding. No production text is rewritten; the fully qualified CLR timer stays real.
Add-Type @"
public class OMRCleanupClock {
    public static double Now;
    private double started;
    public System.TimeSpan Elapsed { get { return System.TimeSpan.FromSeconds(Now-started); } }
    public static OMRCleanupClock StartNew() { return new OMRCleanupClock { started=Now }; }
}
"@
$types = [psobject].Assembly.GetType('System.Management.Automation.TypeAccelerators')
$types::Add('Diagnostics.Stopwatch', [OMRCleanupClock])
function Start-Sleep([int]$Milliseconds) {
    [OMRCleanupClock]::Now += $Milliseconds / 1000.0
}
$installPrefix = 'C:\owned\install\'
$script:queries = 0
$script:stopped = [Collections.Generic.List[int]]::new()
$script:outside = [pscustomobject]@{ProcessId=99; Name='omr-engine.exe'; ExecutablePath='C:\other\omr-engine.exe'; CreationDate=1}
$script:items = @(
    [pscustomobject]@{ProcessId=10; Name='omr-desktop.exe'; ExecutablePath='C:\owned\install\omr-desktop.exe'; CreationDate=1},
    [pscustomobject]@{ProcessId=11; Name='omr-engine.exe'; ExecutablePath='C:\owned\install\omr-engine.exe'; CreationDate=1}
)
function Get-CimInstance($ClassName, $Filter) {
    if ($Filter) {
        $id = [int]($Filter -replace '\D', '')
        $item = $script:items | Where-Object ProcessId -eq $id
        if ($env:OMR_CLEANUP_CASE -eq 'reused') {
            return [pscustomobject]@{ProcessId=$id; Name=$item.Name; ExecutablePath=$item.ExecutablePath; CreationDate=2}
        }
        return $item
    }
    $script:queries++
    if ($env:OMR_CLEANUP_CASE -eq 'expired' -and $script:queries -eq 1) { [OMRCleanupClock]::Now += 0.6 }
    if ($env:OMR_CLEANUP_CASE -in @('delayed', 'expired')) {
        # Never hide a survivor merely because another inventory was requested.
        if ($script:queries -ge 4 -and 12 -in $script:stopped) { return @($script:outside) }
        if ($script:queries -ge 3) {
            $script:items = @([pscustomobject]@{ProcessId=12; Name='omr-engine.exe'; ExecutablePath='C:\owned\install\omr-engine.exe'; CreationDate=2})
        }
    }
    return @($script:items) + @($script:outside)
}
function Get-Process($Id, $ErrorAction) {
    $item = $script:items | Where-Object ProcessId -eq $Id
    $path = $item.ExecutablePath
    if ($env:OMR_CLEANUP_CASE -eq 'changed-path') { $path='C:\owned\install\different.exe' }
    [pscustomobject]@{Id=$Id; Path=$path}
}
function Stop-Process($Id, [switch]$Force, $ErrorAction) {
    if ($Id -eq 99) { throw 'attempted_unrelated_stop' }
    $script:stopped.Add($Id)
    if ($env:OMR_CLEANUP_CASE -eq 'stop-error') { throw 'secretcanary' }
}
'@
foreach ($case in @('delayed', 'expired', 'reused', 'changed-path', 'survivor', 'stop-error')) {
    $env:OMR_CLEANUP_CASE = $case
    # Invoke the unchanged function after binding the child-local virtual clock.
    $body = $cleanupFunctions + @'

$timer = [Diagnostics.Stopwatch]::StartNew()
if ($timer -isnot [OMRCleanupClock] -or [System.Diagnostics.Stopwatch]::StartNew() -isnot [System.Diagnostics.Stopwatch]) {
    throw 'Cleanup fixture clock binding failed'
}
$result = CleanupOwnedProcesses -Seconds 0.5
@{result=$result; stopped=@($script:stopped); elapsed=$timer.Elapsed.TotalSeconds} | ConvertTo-Json -Depth 8 -Compress
'@
    $command = $cleanupFixture + "`n. ([scriptblock]::Create('" + $body.Replace("'", "''") + "'))"
    $output = & $pwsh -NoProfile -Command $command 2>&1
    if ($LASTEXITCODE -ne 0) { throw "Cleanup fixture failed: $($output | Out-String)" }
    $result = ($output | Out-String) | ConvertFrom-Json

    if ($result.result.deadline_seconds -ne 0.5 -or 99 -in $result.stopped) { throw 'Cleanup bound/scope changed' }
    if ($case -eq 'delayed') {
        if ($result.result.remaining -ne 0 -or ($result.stopped -join ',') -ne '10,11,12' -or $result.result.attempts -ne 3 -or $result.elapsed -ne 0.1) { throw 'Cleanup did not wait for delayed exits/owned respawn' }
    } elseif ($case -eq 'expired') {
        if ($result.result.remaining -ne 1 -or $result.result.processes[0].pid -ne 12 -or ($result.stopped -join ',') -ne '10,11' -or $result.elapsed -ne 0.6) {
            throw 'Cleanup hid a respawn surviving an expired deadline'
        }
    } else {
        if ($result.result.remaining -ne 2 -or $result.elapsed -lt 0.5 -or $result.elapsed -gt 0.6) { throw 'Cleanup deadline/survivor diagnostic failed' }
        if ($case -in @('reused','changed-path') -and $result.stopped.Count -ne 0) { throw 'Cleanup stopped a changed process identity' }
        if ($case -eq 'stop-error' -and ($output | Out-String) -match 'secretcanary') { throw 'Cleanup leaked external error text' }
        if ($case -eq 'stop-error' -and $result.result.errors.Count -eq 0) { throw 'Cleanup lost stop error diagnostic' }
    }
    "PASS cleanup: $case; exact function, virtual deadline and scoped identity assertions"
}
$env:OMR_CLEANUP_CASE = 'delayed'
$body = $cleanupFunctions + "`n& $cleanupBranch"
$command = $cleanupFixture + "`n. ([scriptblock]::Create('" + $body.Replace("'", "''") + "'))"
$output = & $pwsh -NoProfile -Command $command 2>&1
if ($LASTEXITCODE -ne 0) { throw "Cleanup branch failed: $($output | Out-String)" }
$result = ($output | Out-String) | ConvertFrom-Json
if ($result.remaining -ne 0 -or $result.deadline_seconds -ne 10) { throw 'Cleanup branch did not use the bounded production default' }
Remove-Item Env:OMR_CLEANUP_CASE
# Retain PostMessage diagnostics and add stable multi-window identity regressions.
& (Join-Path $PSScriptRoot 'test_windows_identity.ps1')
# Isolate synthetic UIA types from native adapter/identity fixtures.
& (Get-Process -Id $PID).Path -NoProfile -File (Join-Path $PSScriptRoot 'test_windows_tray.ps1')
if ($LASTEXITCODE -ne 0) { throw 'tray_diagnostic_fixture_failed' }
& (Get-Process -Id $PID).Path -NoProfile -File (Join-Path $PSScriptRoot 'test_windows_uia.ps1')
if ($LASTEXITCODE -ne 0) { throw 'uia_provider_fixture_failed' }
'PASS: native parser, host refusal, Runtime, exact cleanup and window identity fixtures; no native GUI executed.'
