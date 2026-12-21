# Exact production window functions against synthetic Win32, never native GUI.
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$tokens = $null
$errors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile((Join-Path $PSScriptRoot 'windows_native.ps1'), [ref]$tokens, [ref]$errors)
if ($errors.Count) { throw 'identity_adapter_parse_failed' }
if ($ast.Extent.Text -match 'MainWindowHandle') { throw 'unstable_MainWindowHandle_still_consumed' }
$names = @('GetOwnedWindow','CloseOwnedWindow')
$functions = @($ast.FindAll({ param($n)
    $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -in $names
}, $true))
if ($functions.Count -ne $names.Count) { throw 'shared_window_identity_functions_missing' }
$source = ($functions | ForEach-Object { $_.Extent.Text }) -join "`n"
# Compile the production native C# declarations, without invoking any P/Invoke.
$types = @($ast.FindAll({ param($n)
    $n -is [System.Management.Automation.Language.CommandAst] -and $n.GetCommandName() -eq 'Add-Type' -and
    $n.CommandElements.Count -eq 2
}, $true))
if ($types.Count -ne 1) { throw 'native_type_boundary_changed' }
Add-Type $types[0].CommandElements[1].Value
$fixture = @'
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
Add-Type @"
using System;
using System.Collections.Generic;
public class OMRWindow {
    public long handle; public uint pid=42; public uint thread=7;
    public string window_class="Tauri Window"; public long owner=0;
    public bool webview=true; public bool visible=true;
}
public static class OMRNative {
    public static OMRWindow[] rows = new [] { new OMRWindow { handle=131798 }, new OMRWindow { handle=590546, window_class="helper", webview=false } };
    public static Dictionary<string,long> markers = new Dictionary<string,long>();
    public static long posted=0;
    public static OMRWindow[] Windows(int pid) { return rows; }
    public static bool SetProp(IntPtr h, string key, IntPtr v) {
        if (Environment.GetEnvironmentVariable("OMR_IDENTITY_CASE")=="marker-failed") return false;
        markers[h+key]=v.ToInt64(); return true;
    }
    public static IntPtr GetProp(IntPtr h, string key) { long v; return new IntPtr(markers.TryGetValue(h+key,out v)?v:0); }
    public static bool PostMessage(IntPtr h,uint msg,IntPtr w,IntPtr l) {
        posted=h.ToInt64();
        if (Environment.GetEnvironmentVariable("OMR_IDENTITY_CASE")=="post-failed") return false;
        foreach(var row in rows) if(row.handle==posted) row.visible=false;
        return true;
    }
}
"@
$app = [pscustomobject]@{Id=42; StartTime=[DateTime]::new(2026,1,1); Path='C:\owned\install\omr-desktop.exe'}
$app | Add-Member ScriptMethod Refresh {}
$AppPid=42
$installPrefix='C:\owned\install\'
$diagnostics=@{}
'@
$body = @'
$case=$env:OMR_IDENTITY_CASE
$expected=$null
$stage='bind'
try {
    if ($case -eq 'ambiguous') { [OMRNative]::rows[1].window_class='Tauri Window'; [OMRNative]::rows[1].webview=$true }
    if ($case -eq 'helper-only') { [OMRNative]::rows=@([OMRNative]::rows[1]) }
    if ($case -eq 'wrong-pid-initial') { [OMRNative]::rows[0].pid=99 }
    if ($case -eq 'wrong-owner') { [OMRNative]::rows[0].owner=99 }
    if ($case -eq 'invisible-initial') { [OMRNative]::rows[0].visible=$false }
    $first=GetOwnedWindow $app $null $diagnostics
    $expected=$first.identity
    $stage='recheck'
    switch ($case) {
        'gone' { [OMRNative]::rows=@([OMRNative]::rows[1]) }
        'reused-handle' { [OMRNative]::markers.Clear() }
        'wrong-pid' { [OMRNative]::rows[0].pid=99 }
        'wrong-thread' { [OMRNative]::rows[0].thread=8 }
        'changed-process' { $app.StartTime=$app.StartTime.AddSeconds(1) }
        'changed-executable' { $app.Path='C:\owned\install\different.exe' }
        'new-ambiguity' { [OMRNative]::rows[1].window_class='Tauri Window'; [OMRNative]::rows[1].webview=$true }
        'role-changed' { [OMRNative]::rows[0].webview=$false }
        'not-visible' { [OMRNative]::rows[0].visible=$false }
    }
    $selected=GetOwnedWindow $app $expected $diagnostics
    $stage='close'
    CloseOwnedWindow $selected $diagnostics
    $after=GetOwnedWindow $app $expected $diagnostics
    if ($after.window.handle -ne 131798 -or $after.window.visible -or -not [OMRNative]::rows[1].visible) { throw 'wrong_window_observed' }
    if (($after.identity | ConvertTo-Json -Compress) -cne ($expected | ConvertTo-Json -Compress)) { throw 'identity_drift' }
    # Tray-like visibility change does not rebind the handle; no real tray claim.
    [OMRNative]::rows[0].visible=$true
    $reopened=GetOwnedWindow $app $expected $diagnostics
    if (-not $reopened.window.visible -or $reopened.window.handle -ne 131798) { throw 'wrong_reopen_observed' }
    @{error=$null; posted=[OMRNative]::posted; stage=$stage; diagnostics=$diagnostics} | ConvertTo-Json -Depth 6 -Compress
} catch {
    @{error=$_.Exception.Message; posted=[OMRNative]::posted; stage=$stage; diagnostics=$diagnostics} | ConvertTo-Json -Depth 6 -Compress
}
'@
$cases = @{
    'helper-visible'=''; 'ambiguous'='omr_window_ambiguous'; 'helper-only'='omr_window_missing';
    'wrong-pid-initial'='omr_window_missing'; 'wrong-owner'='omr_window_missing';
    'invisible-initial'='visible_app_window_missing'; 'marker-failed'='window_marker_failed';
    'gone'='window_identity_changed'; 'reused-handle'='window_identity_changed';
    'wrong-pid'='window_identity_changed'; 'wrong-thread'='window_identity_changed';
    'changed-process'='window_identity_changed'; 'changed-executable'='window_identity_changed';
    'new-ambiguity'='omr_window_ambiguous'; 'role-changed'='window_identity_changed';
    'post-failed'='native_close_failed'; 'not-visible'='visible_app_window_missing'
}
$pwsh=(Get-Process -Id $PID).Path
try {
    foreach ($case in ($cases.Keys | Sort-Object)) {
        $env:OMR_IDENTITY_CASE=$case
        $output=& $pwsh -NoProfile -Command ($fixture+"`n"+$source+"`n"+$body) 2>&1
        if ($LASTEXITCODE) { throw "Identity fixture failed: $case : $($output | Out-String)" }
        $result=($output | Out-String) | ConvertFrom-Json
        if ([string]$result.error -cne $cases[$case]) { throw "Identity $case expected '$($cases[$case])', got '$($result.error)'" }
        if ($case -in @('helper-visible','post-failed')) {
            if ($result.posted -ne 131798 -or $result.diagnostics.window_handle -ne 131798) { throw 'wrong_close_target' }
        } elseif ($result.posted -ne 0) { throw "Unsafe close for $case" }
        if ($case -eq 'post-failed' -and ($result.diagnostics.close_posted -or $null -eq $result.diagnostics.win32_error)) { throw 'post_diagnostic_missing' }
        "PASS identity: $case"
    }
} finally { Remove-Item Env:OMR_IDENTITY_CASE -ErrorAction SilentlyContinue }
# Execute the exact production try/catch (including Close/State JSON), replacing
# only Add-Type with the synthetic OS boundary above. No duplicated selector.
$nativeTry = @($ast.FindAll({ param($n)
    $n -is [System.Management.Automation.Language.TryStatementAst] -and
    $n.Body.Extent.Text.Replace("`r`n", "`n").StartsWith("{`n"+'$owned = @(ScopedProcesses)')
}, $true))
if ($nativeTry.Count -ne 1) { throw 'native_action_boundary_changed' }
$nativeBody = $nativeTry[0].Extent.Text.Replace($types[0].Extent.Text, '')
$flow = @'
$app | Add-Member NoteProperty ProcessName 'omr-desktop'
$app | Add-Member NoteProperty Responding $true
function Get-Process { $app }
function ScopedProcesses { @() }
$WindowIdentity=''
$Action='State'
$first=(& $adapter | ConvertFrom-Json -AsHashtable)
if (-not $first.alive -or -not $first.visible -or $first.window_handle -ne 131798) { throw 'initial_window_not_proved' }
$WindowIdentity=ConvertTo-Json -InputObject $first.identity -Compress
$Action='Close'
$closed=(& $adapter | ConvertFrom-Json -AsHashtable)
if (-not $closed.alive -or $closed.visible -or $closed.window_handle -ne 131798 -or -not [OMRNative]::rows[1].visible) { throw 'helper_became_main' }
$Action='State'
$hidden=(& $adapter | ConvertFrom-Json -AsHashtable)
if ($hidden.visible -or $hidden.window_handle -ne 131798 -or $hidden.identity.marker -cne $first.identity.marker) { throw 'hidden_identity_drift' }
[OMRNative]::rows[0].visible=$true
$shown=(& $adapter | ConvertFrom-Json -AsHashtable)
if (-not $shown.visible -or $shown.window_handle -ne 131798) { throw 'reopened_identity_drift' }
'PASS: exact State/Close/State output retains main HWND 131798 with helper 590546 visible.'
'@
$command=$fixture+"`n"+'$adapter = {'+"`n"+$nativeBody+"`n"+'}'+"`n"+$flow
$output=& $pwsh -NoProfile -Command $command 2>&1
if ($LASTEXITCODE) { throw "Native flow fixture failed: $($output | Out-String)" }
$output
# ExitState deliberately ignores a destroyed window only after explicit Quit.
$exitFlow = @'
$app | Add-Member NoteProperty ProcessName 'omr-desktop'
$app | Add-Member NoteProperty Responding $true
function Get-Process { $app }
function ScopedProcesses { @() }
$WindowIdentity=ConvertTo-Json -Compress -InputObject @{handle=131798; pid=42; process_start=$app.StartTime.ToUniversalTime().Ticks; path=$app.Path; thread=7; marker='OMR.Replay.fixture'}
[OMRNative]::rows=@()
$Action='ExitState'
& $adapter
'@
$output=& $pwsh -NoProfile -Command ($fixture+"`n"+'$adapter = {'+"`n"+$nativeBody+"`n"+'}'+"`n"+$exitFlow) 2>&1
if ($LASTEXITCODE -or -not (($output | Out-String | ConvertFrom-Json).alive)) { throw 'exit_wait_requires_destroyed_window' }
'PASS: exact ExitState remains process-only after explicit quit; no close assertion bypass.'
# Compile the exact production inventory method with only its six OS imports
# replaced. This exercises callback limits/filtering, not a second enumerator.
$inventorySource=$types[0].CommandElements[1].Value.Replace('OMRWindow','OMRFixtureWindow').Replace('OMRNative','OMRFixtureNative')
$imports=@{
    'private static extern bool EnumWindows(EnumProc callback, IntPtr param);'=@'
private static bool EnumWindows(EnumProc callback, IntPtr param) {
    if (Case=="enum-error") return false;
    int count=Case=="global-limit"?4097:(Case=="owned-limit"?33:2);
    for(int i=1;i<=count;i++) if(!callback(new IntPtr(i),param)) return false;
    return true;
}
'@
    'private static extern bool EnumChildWindows(IntPtr parent, EnumProc callback, IntPtr param);'=@'
private static bool EnumChildWindows(IntPtr parent, EnumProc callback, IntPtr param) {
    int count=Case=="child-limit"?513:1;
    for(int i=1;i<=count;i++) if(!callback(new IntPtr(10000+i),param)) return false;
    return true;
}
'@
    'private static extern uint GetWindowThreadProcessId(IntPtr hwnd, out uint pid);'=@'
private static uint GetWindowThreadProcessId(IntPtr hwnd,out uint pid) {
    pid=(Case=="global-limit" || (Case=="wrong-child-pid" && hwnd.ToInt64()>10000))?99U:42U; return 7;
}
'@
    'private static extern int GetClassName(IntPtr hwnd, StringBuilder name, int count);'=@'
private static int GetClassName(IntPtr hwnd,StringBuilder name,int count) {
    if(Case=="class-error") return 0;
    name.Append(hwnd.ToInt64()>10000?"WRY_WEBVIEW":"Tauri Window"); return name.Length;
}
'@
    'private static extern IntPtr GetWindow(IntPtr hwnd, uint cmd);'='private static IntPtr GetWindow(IntPtr hwnd,uint cmd) { return IntPtr.Zero; }'
    'public static extern bool IsWindowVisible(IntPtr hWnd);'='public static bool IsWindowVisible(IntPtr hwnd) { return hwnd.ToInt64()!=1; }'
}
foreach($declaration in $imports.Keys) {
    $pattern='\[DllImport\([^\r\n]+\)\] '+[regex]::Escape($declaration)
    if([regex]::Matches($inventorySource,$pattern).Count -ne 1) { throw 'inventory_import_boundary_changed' }
    $inventorySource=[regex]::Replace($inventorySource,$pattern,[System.Text.RegularExpressions.MatchEvaluator]{param($m) $imports[$declaration]})
}
$inventorySource=$inventorySource.Replace('public static class OMRFixtureNative {','public static class OMRFixtureNative { public static string Case;')
Add-Type $inventorySource
foreach($case in @('normal','wrong-child-pid','owned-limit','global-limit','child-limit','enum-error','class-error')) {
    [OMRFixtureNative]::Case=$case
    $errorCode=''
    try { $rows=@([OMRFixtureNative]::Windows(42)) } catch { $errorCode=$_.Exception.InnerException.Message }
    if($case -in @('owned-limit','global-limit','child-limit')) {
        if($errorCode -cne 'window_inventory_limit') { throw "Inventory limit failed: $case" }
    } elseif($case -in @('enum-error','class-error')) {
        if($errorCode -cne 'window_inventory_failed') { throw "Inventory error lost: $case" }
    } else {
        if($errorCode -or $rows.Count -ne 2 -or $rows[0].visible -or -not $rows[1].visible) { throw "Inventory observation failed: $case" }
        if($rows[0].webview -ne ($case -eq 'normal')) { throw 'wrong_child_pid_accepted_as_webview' }
    }
    "PASS inventory: $case"
}
'PASS: exact native identity/Close functions, 17 synthetic multi-window cases, seven inventory cases and production action paths; no GUI executed.'
