# Native gestures for one fresh hosted-runner replay, never global process names.
param(
    [Parameter(Mandatory)][ValidateSet('Preflight','Runtime','State','ExitState','Close','Reopen','Cleanup')][string]$Action,
    [Parameter(Mandatory)][string]$Root,
    [int]$AppPid = 0,
    [string]$WindowIdentity = ''
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
if ($env:GITHUB_ACTIONS -cne 'true' -or $env:RUNNER_ENVIRONMENT -cne 'github-hosted' -or
    $env:RUNNER_OS -cne 'Windows' -or $env:CI -cne 'true' -or -not $IsWindows) {
    throw 'hosted_windows_required'
}
$base = [IO.Path]::GetFullPath($env:RUNNER_TEMP).TrimEnd('\')
$rootPath = [IO.Path]::GetFullPath($Root).TrimEnd('\')
if ([IO.Path]::GetDirectoryName($rootPath) -ine $base -or
    [IO.Path]::GetFileName($rootPath) -notlike 'omr-windows-replay-*' -or
    (Get-Item -LiteralPath $rootPath).Attributes.HasFlag([IO.FileAttributes]::ReparsePoint) -or
    (Get-Content -LiteralPath (Join-Path $rootPath '.omr-replay-owner') -Raw) -cne "$($env:GITHUB_RUN_ID):$($env:GITHUB_RUN_ATTEMPT)") {
    throw 'unowned_replay_directory'
}
$installPrefix = (Join-Path $rootPath 'install') + '\'
function ScopedProcesses {
    @(Get-CimInstance Win32_Process | Where-Object {
        $_.ExecutablePath -and $_.ExecutablePath.StartsWith($installPrefix, [StringComparison]::OrdinalIgnoreCase)
    })
}
if ($Action -eq 'Preflight') {
    $folders = @(
        (Join-Path ([Environment]::GetFolderPath('ApplicationData')) 'io.havesomecode.omr'),
        (Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'io.havesomecode.omr')
    )
    $existing = @(Get-CimInstance Win32_Process | Where-Object {
        $_.Name -in @('omr-desktop.exe','OMR Desktop.exe','omr-engine.exe')
    } | ForEach-Object { @{pid=$_.ProcessId; name=$_.Name} })
    @{folders=$folders; processes=$existing; interactive=[Environment]::UserInteractive} | ConvertTo-Json -Depth 4 -Compress
    exit 0
}
if ($Action -eq 'Runtime') {
    $runtimeRoot = Join-Path ${env:ProgramFiles(x86)} 'Microsoft\EdgeWebView\Application'
    $runtime = @(Get-ChildItem -LiteralPath $runtimeRoot -Directory | Where-Object {
        $_.Name -match '^\d+\.\d+\.\d+\.\d+$' -and (Test-Path -LiteralPath (Join-Path $_.FullName 'msedgewebview2.exe'))
    } | Sort-Object { [version]$_.Name } -Descending)
    if ($runtime.Count -eq 0) { throw 'webview2_runtime_not_installed' }
    @{folder=$runtime[0].FullName; version=$runtime[0].Name} | ConvertTo-Json -Compress
    exit 0
}
function CleanupOwnedProcesses([ValidateRange(0.1,10)][double]$Seconds = 10) {
    $timer = [Diagnostics.Stopwatch]::StartNew()
    $attempted = @{}
    $failures = [Collections.Generic.List[object]]::new()
    do {
        $owned = @(ScopedProcesses)
        foreach ($item in $owned) {
            $identity = "$($item.ProcessId):$($item.CreationDate)"
            if ($attempted.ContainsKey($identity)) { continue }
            $attempted[$identity] = $true
            try {
                # Recheck the exact PID/executable/creation identity before stopping.
                $fresh = Get-CimInstance Win32_Process -Filter "ProcessId=$($item.ProcessId)"
                $current = Get-Process -Id $item.ProcessId -ErrorAction SilentlyContinue
                if ($fresh -and $current -and
                    $fresh.CreationDate -eq $item.CreationDate -and
                    $fresh.ExecutablePath -ieq $item.ExecutablePath -and
                    $current.Path -and $current.Path -ieq $item.ExecutablePath -and
                    $current.Path.StartsWith($installPrefix, [StringComparison]::OrdinalIgnoreCase)) {
                    Stop-Process -Id $current.Id -Force -ErrorAction Stop
                }
            } catch {
                # The process may exit between enumeration and Stop-Process.
                # Final inventory decides success; never persist external error text.
                if ($failures.Count -lt 32) { $failures.Add(@{pid=$item.ProcessId; error='stop_or_identity_query_failed'}) }
            }
        }
        $remaining = @(ScopedProcesses)
        if ($remaining.Count -eq 0 -or $timer.Elapsed.TotalSeconds -ge $Seconds) { break }
        Start-Sleep -Milliseconds 100
    } while ($timer.Elapsed.TotalSeconds -lt $Seconds)
    # Fresh terminal inventory, not the snapshot taken before the final wait.
    $remaining = @(ScopedProcesses)
    @{remaining=$remaining.Count;
      processes=@($remaining | Select-Object -First 32 | ForEach-Object { @{pid=$_.ProcessId; name=$_.Name} });
      attempts=$attempted.Count; errors=@($failures);
      elapsed_ms=[int]$timer.Elapsed.TotalMilliseconds; deadline_seconds=$Seconds}
}
if ($Action -eq 'Cleanup') {
    CleanupOwnedProcesses | ConvertTo-Json -Depth 5 -Compress
    exit 0
}
$diagnostics = @{stage='app-identity'}
try {
$owned = @(ScopedProcesses)
if ($Action -eq 'State' -and $AppPid -eq 0) {
    @{processes=@($owned | ForEach-Object { @{pid=$_.ProcessId; name=$_.Name} })} | ConvertTo-Json -Depth 4 -Compress
    exit 0
}
$app = Get-Process -Id $AppPid -ErrorAction SilentlyContinue
if (-not $app) {
    if ($Action -notin @('State','ExitState')) { throw 'app_process_missing' }
    @{alive=$false; visible=$false; processes=@($owned | ForEach-Object { @{pid=$_.ProcessId; name=$_.Name} })} | ConvertTo-Json -Depth 4 -Compress
    exit 0
}
if (-not $app.Path -or -not $app.Path.StartsWith($installPrefix, [StringComparison]::OrdinalIgnoreCase) -or
    $app.ProcessName -notin @('omr-desktop','OMR Desktop')) { throw 'app_process_not_owned' }
Add-Type @'
using System;
using System.Text;
using System.Collections.Generic;
using System.Runtime.InteropServices;
public class OMRWindow {
    public long handle; public uint pid; public uint thread;
    public string window_class; public long owner; public bool webview; public bool visible;
}
public static class OMRNative {
    private delegate bool EnumProc(IntPtr hwnd, IntPtr param);
    [DllImport("user32.dll", SetLastError=true)] private static extern bool EnumWindows(EnumProc callback, IntPtr param);
    [DllImport("user32.dll")] private static extern bool EnumChildWindows(IntPtr parent, EnumProc callback, IntPtr param);
    [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(IntPtr hwnd, out uint pid);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] private static extern int GetClassName(IntPtr hwnd, StringBuilder name, int count);
    [DllImport("user32.dll")] private static extern IntPtr GetWindow(IntPtr hwnd, uint cmd);
    [DllImport("user32.dll", CharSet=CharSet.Unicode, SetLastError=true)] public static extern bool SetProp(IntPtr hwnd, string key, IntPtr value);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern IntPtr GetProp(IntPtr hwnd, string key);
    [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr hWnd);
    [DllImport("user32.dll", SetLastError=true)] public static extern bool PostMessage(IntPtr hWnd, uint msg, IntPtr wParam, IntPtr lParam);
    [DllImport("user32.dll")] public static extern bool SetCursorPos(int x, int y);
    [DllImport("user32.dll")] public static extern void mouse_event(uint flags, uint dx, uint dy, uint data, UIntPtr extra);
    private static string ClassName(IntPtr hwnd) {
        var name = new StringBuilder(256);
        if (GetClassName(hwnd, name, name.Capacity)==0) throw new InvalidOperationException("window_inventory_failed");
        return name.ToString();
    }
    public static OMRWindow[] Windows(int appPid) {
        var rows = new List<OMRWindow>();
        int total=0; bool overflow=false; Exception failure=null;
        bool complete=EnumWindows((hwnd, unused) => {
            // Never let managed exceptions escape the native callback.
            try {
                if (++total>4096) { overflow=true; return false; }
                uint pid; uint thread=GetWindowThreadProcessId(hwnd,out pid);
                if (pid!=(uint)appPid) return true;
                if (rows.Count>=32) { overflow=true; return false; }
                int children=0; bool webview=false;
                EnumChildWindows(hwnd,(child, ignored) => {
                    try {
                        if (++children>512) { overflow=true; return false; }
                        uint childPid; GetWindowThreadProcessId(child,out childPid);
                        if (childPid==pid && ClassName(child)=="WRY_WEBVIEW") webview=true;
                        return true;
                    } catch(Exception error) { failure=error; return false; }
                },IntPtr.Zero);
                if (failure!=null || overflow) return false;
                rows.Add(new OMRWindow { handle=hwnd.ToInt64(),pid=pid,thread=thread,
                    window_class=ClassName(hwnd), owner=GetWindow(hwnd,4).ToInt64(),
                    visible=IsWindowVisible(hwnd),webview=webview });
                return true;
            } catch(Exception error) { failure=error; return false; }
        },IntPtr.Zero);
        if (overflow) throw new InvalidOperationException("window_inventory_limit");
        if (failure!=null || !complete) throw new InvalidOperationException("window_inventory_failed");
        return rows.ToArray();
    }
}
'@
function GetOwnedWindow($app, $identity, $diagnostics) {
    $app.Refresh()
    $diagnostics.identity_stage = 'window-identity'
    try { $rows = @([OMRNative]::Windows($AppPid)) } catch {
        $inner = $_.Exception.InnerException
        if ($inner -and $inner.Message -ceq 'window_inventory_limit') { throw 'window_inventory_limit' }
        throw 'window_inventory_failed'
    }
    $diagnostics.windows = @($rows | Select-Object -First 32)
    $candidates = @($rows | Where-Object {
        $_.pid -eq $AppPid -and $_.thread -ne 0 -and $_.owner -eq 0 -and
        $_.window_class -ceq 'Tauri Window' -and $_.webview
    })
    if ($candidates.Count -gt 1) { throw 'omr_window_ambiguous' }
    if ($identity) {
        # Destroyed HWNDs lose their property: PID/class/thread alone do not detect reuse.
        if ($app.Id -ne $identity.pid -or $app.StartTime.ToUniversalTime().Ticks -ne $identity.process_start -or
            $app.Path -cne $identity.path -or $candidates.Count -ne 1 -or
            $candidates[0].handle -ne $identity.handle -or $candidates[0].thread -ne $identity.thread -or
            [OMRNative]::GetProp([IntPtr]$identity.handle, $identity.marker).ToInt64() -ne 1) {
            throw 'window_identity_changed'
        }
    } else {
        if ($candidates.Count -ne 1) { throw 'omr_window_missing' }
        if (-not $candidates[0].visible) { throw 'visible_app_window_missing' }
        $identity = [ordered]@{handle=$candidates[0].handle; pid=$app.Id;
            thread=$candidates[0].thread; process_start=$app.StartTime.ToUniversalTime().Ticks;
            path=$app.Path; marker=('OMR.Replay.' + [Guid]::NewGuid().ToString('N'))}
        if (-not [OMRNative]::SetProp([IntPtr]$identity.handle, $identity.marker, [IntPtr]1)) { throw 'window_marker_failed' }
        # Re-read after binding to reject a window that disappeared during selection.
        return GetOwnedWindow $app $identity $diagnostics
    }
    @{window=$candidates[0]; identity=$identity}
}
function CloseOwnedWindow($selection, $diagnostics) {
    $handle = [IntPtr]$selection.identity.handle
    $diagnostics.stage = 'visible-window'
    $diagnostics.window_handle = $handle.ToInt64()
    if (-not $selection.window.visible) { throw 'visible_app_window_missing' }
    # Last identity check immediately before posting, not another window selection.
    if ([OMRNative]::GetProp($handle, $selection.identity.marker).ToInt64() -ne 1) { throw 'window_identity_changed' }
    $diagnostics.stage = 'post-wm-close'
    $posted = [OMRNative]::PostMessage($handle, 0x0010, [IntPtr]::Zero, [IntPtr]::Zero)
    $diagnostics.win32_error = if ($posted) { 0 } else { [Runtime.InteropServices.Marshal]::GetLastWin32Error() }
    $diagnostics.close_posted = $posted
    if (-not $posted) { throw 'native_close_failed' }
}
function GetTraySurfaceSnapshot($surface, $walker) {
    # Read only a positively scoped shell surface; never enumerate the desktop.
    $snapshot = @{status='not-exposed'; nodes=@()}
    if (-not $surface) { return $snapshot }
    $rows = [Collections.Generic.List[object]]::new()
    try {
        if ($surface.Current.ClassName -cnotin @('Shell_TrayWnd','NotifyIconOverflowWindow')) {
            $snapshot.status = 'refused-root'
            return $snapshot
        }
        $snapshot.status = 'complete'
        $pending = [Collections.Generic.Stack[object]]::new()
        $pending.Push(@{element=$surface; depth=0})
        while ($pending.Count -gt 0) {
            if ($rows.Count -ge 64) { $snapshot.status='limited'; break }
            $frame = $pending.Pop()
            $current = $frame.element.Current
            $row = @{depth=$frame.depth; class_name=[string]$current.ClassName;
                name=[string]$current.Name; automation_id=[string]$current.AutomationId;
                control_type=[string]$current.ControlType.ProgrammaticName}
            foreach ($field in @('class_name','name','automation_id','control_type')) {
                $row[$field] = $row[$field].Substring(0, [Math]::Min(120, $row[$field].Length))
            }
            $rows.Add($row)
            # Never request a sibling of the root: it belongs to another surface.
            if ($frame.depth -gt 0) {
                $sibling = $walker.GetNextSibling($frame.element)
                if ($sibling) { $pending.Push(@{element=$sibling; depth=$frame.depth}) }
            }
            $child = $walker.GetFirstChild($frame.element)
            if ($child) {
                if ($frame.depth -ge 4) { $snapshot.status='limited' }
                else { $pending.Push(@{element=$child; depth=$frame.depth+1}) }
            }
        }
    } catch {
        # UIA elements can disappear. Keep partial rows, never external text.
        $snapshot.status = 'read-failed'
    }
    $snapshot.nodes = @($rows)
    $snapshot
}
function GetUIAAssemblyInventory {
    $result = @{status='complete'; assemblies=@()}
    try {
        $rows = @([AppDomain]::CurrentDomain.GetAssemblies() | Where-Object {
            $_.GetName().Name -iin @('UIAutomationClient','UIAutomationTypes','UIAutomationClientSideProviders')
        })
        if ($rows.Count -gt 6) { $result.status = 'limited' }
        $result.assemblies = @($rows | Select-Object -First 6 | ForEach-Object {
            $name = $_.GetName()
            @{identity=$name.FullName.Substring(0,[Math]::Min(240,$name.FullName.Length));
              version=[string]$name.Version; runtime=$_.ImageRuntimeVersion}
        })
    } catch { $result.status = 'read-failed' }
    $result
}
function GetTrayProviderComparison($desktop, $walker) {
    # Only after normal UIA lookups: automatic proxy loading may already have run.
    # Registration alone is not a target identity, a gesture authorization or a PASS.
    $report = @{status='provider-read-failed'; loaded_before=(GetUIAAssemblyInventory)}
    try {
        $client = [Reflection.Assembly]::GetAssembly([System.Windows.Automation.AutomationElement])
        $clientName = $client.GetName()
        $loaded = @([AppDomain]::CurrentDomain.GetAssemblies() | Where-Object {
            $_.GetName().Name -ieq 'UIAutomationClientSideProviders'
        })
        if ($loaded.Count -gt 1) { $report.status='loaded-provider-ambiguous'; return $report }
        $source = if ($loaded.Count -eq 1) { 'loaded-provider' } else { 'client-directory' }
        $path = if ($loaded.Count -eq 1) { $loaded[0].Location } else {
            Join-Path ([IO.Path]::GetDirectoryName($client.Location)) 'UIAutomationClientSideProviders.dll'
        }
        $report.source = $source
        $report.status = 'path-refused'
        if ([IO.Path]::GetFullPath($client.Location) -ine (Join-Path $PSHOME 'UIAutomationClient.dll') -or
            [IO.Path]::GetFullPath($path) -ine (Join-Path $PSHOME 'UIAutomationClientSideProviders.dll')) { return $report }
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { $report.status='provider-file-missing'; return $report }
        foreach ($entry in @($PSHOME,$client.Location,$path)) {
            $item = Get-Item -LiteralPath $entry -Force -ErrorAction Stop
            if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0 -or
                $item.PSIsContainer -ne ($entry -eq $PSHOME)) { return $report }
        }
        $report.status = 'provider-read-failed'
        $candidate = [Reflection.AssemblyName]::GetAssemblyName($path)
        $report.candidate = @{identity=$candidate.FullName.Substring(0,[Math]::Min(240,$candidate.FullName.Length));
            version=[string]$candidate.Version; source=$source}
        $token = [Convert]::ToHexString($candidate.GetPublicKeyToken())
        if ($clientName.Name -ine 'UIAutomationClient' -or
            $clientName.Version -ne [Version]'10.0.0.0' -or $clientName.CultureName -cne '' -or
            [Convert]::ToHexString($clientName.GetPublicKeyToken()) -cne '31BF3856AD364E35' -or
            $candidate.Name -ine 'UIAutomationClientSideProviders' -or
            $candidate.Version -ne [Version]'10.0.0.0' -or $candidate.CultureName -cne '' -or
            $token -cne 'B77A5C561934E089') {
            $report.status='identity-mismatch'; return $report
        }
        if ($loaded.Count -eq 1 -and $loaded[0].GetName().FullName -ine $candidate.FullName) {
            $report.status='loaded-identity-mismatch'; return $report
        }
        $report.status = 'provenance-refused'
        $report.signature_checks = @()
        foreach ($file in @(@{logical='client'; path=$client.Location},@{logical='provider'; path=$path})) {
            $check = @{file=$file.logical; status='unavailable'; signer_present=$null;
                simple_name_matches=$null; organization_matches=$null; predicate='signature-read-failed'}
            $report.signature_checks += $check
            try {
                $signature = Get-AuthenticodeSignature -LiteralPath $file.path -ErrorAction Stop
                # Closed vocabulary only: never copy arbitrary provider or exception text.
                $status = [string]$signature.Status
                $check.status = if ($status -cin @('Valid','UnknownError','NotSigned','HashMismatch','NotTrusted','NotSupportedFileFormat','Incompatible')) { $status } else { 'other' }
                $check.predicate = 'status'
                if ($signature.Status -ne 'Valid') { continue }
                $check.predicate = 'signer'
                $check.signer_present = [bool]$signature.SignerCertificate
                if (-not $check.signer_present) { continue }
                $check.predicate = 'simple-name-read-failed'
                $check.simple_name_matches = $signature.SignerCertificate.GetNameInfo([Security.Cryptography.X509Certificates.X509NameType]::SimpleName,$false) -cin @('Microsoft Corporation','.NET')
                $check.predicate = 'simple-name'
                if (-not $check.simple_name_matches) { continue }
                $check.predicate = 'organization-read-failed'
                $check.organization_matches = $signature.SignerCertificate.get_Subject() -cmatch '(?:^|,\s*)O=Microsoft Corporation(?:,|$)'
                $check.predicate = 'organization'
                if (-not $check.organization_matches) { continue }
                $check.predicate = 'accepted'
            } catch {
                # The fixed predicate marks the unavailable read; no external text.
            }
        }
        if (@($report.signature_checks | Where-Object { $_.predicate -cne 'accepted' }).Count) { return $report }
        $report.provenance = 'microsoft-authenticode'
        $report.status = 'load-failed'
        $provider = [Reflection.Assembly]::LoadFrom($path)
        if ($provider.GetName().FullName -ine $candidate.FullName -or
            [IO.Path]::GetFullPath($provider.Location) -ine [IO.Path]::GetFullPath($path)) {
            $report.status='loaded-identity-mismatch'; return $report
        }
        # WPF v10 Main.cs declares Clientside (lowercase s), unlike its assembly name.
        # Use the verified assembly directly, not the name-derived loader's lookup.
        $report.status = 'provider-type-refused'
        $providerType = $provider.GetType('UIAutomationClientsideProviders.UIAutomationClientSideProviders',$false,$false)
        if (-not $providerType -or -not $providerType.IsPublic -or
            -not $provider.Equals($providerType.Assembly)) { return $report }
        $report.status = 'provider-field-refused'
        $field = $providerType.GetField('ClientSideProviderDescriptionTable',
            [Reflection.BindingFlags]'Public,Static,DeclaredOnly')
        if (-not $field -or $field.FieldType -ne [System.Windows.Automation.ClientSideProviderDescription[]]) { return $report }
        $report.status = 'provider-table-refused'
        $table = $field.GetValue($null)
        if ($null -eq $table -or $table.GetType() -ne [System.Windows.Automation.ClientSideProviderDescription[]] -or
            $table.Length -eq 0) { return $report }
        $report.status = 'registration-failed'
        [System.Windows.Automation.ClientSettings]::RegisterClientSideProviders($table)
        $report.status = 'registered'
        # Reacquire only these shell roots; do not reuse cached pre-registration nodes.
        foreach ($surface in @(@{key='tray_surface'; class='Shell_TrayWnd'},
                               @{key='overflow_surface'; class='NotifyIconOverflowWindow'})) {
            try {
                $condition = [System.Windows.Automation.PropertyCondition]::new(
                    [System.Windows.Automation.AutomationElement]::ClassNameProperty, $surface.class)
                $root = $desktop.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $condition)
                $report[$surface.key] = GetTraySurfaceSnapshot $root $walker
            } catch { $report[$surface.key] = @{status='read-failed'; nodes=@()} }
        }
    } catch {
        # Retain the fixed stage status, not loader paths or external exception text.
    } finally { $report.loaded_after = GetUIAAssemblyInventory }
    $report
}
$identity = if ($WindowIdentity) { ConvertFrom-Json -InputObject $WindowIdentity -AsHashtable } else { $null }
if ($Action -ne 'State' -and -not $identity) { throw 'window_identity_required' }
if ($Action -eq 'ExitState') {
    # Only explicit shutdown may wait after the native window was destroyed.
    $app.Refresh()
    # Start time and path become unreadable while the process exits: it is gone,
    # not replaced. Remaining engine processes are still reported and awaited.
    if ($app.HasExited) {
        @{alive=$false; processes=@($owned | Select-Object -First 32 | ForEach-Object { @{pid=$_.ProcessId; name=$_.Name} })} | ConvertTo-Json -Depth 4 -Compress
        exit 0
    }
    if ($app.Id -ne $identity.pid -or $app.StartTime.ToUniversalTime().Ticks -ne $identity.process_start -or
        $app.Path -cne $identity.path) { throw 'window_identity_changed' }
    @{alive=$true; processes=@($owned | Select-Object -First 32 | ForEach-Object { @{pid=$_.ProcessId; name=$_.Name} })} | ConvertTo-Json -Depth 4 -Compress
    exit 0
}
$selection = GetOwnedWindow $app $identity $diagnostics
$identity = $selection.identity
if ($Action -eq 'Close') {
    CloseOwnedWindow $selection $diagnostics
}
if ($Action -eq 'Reopen') {
    $diagnostics.stage = 'load-uia'
    Add-Type -AssemblyName UIAutomationClient
    Add-Type -AssemblyName UIAutomationTypes
    $desktop = [System.Windows.Automation.AutomationElement]::RootElement
    $desc = [System.Windows.Automation.TreeScope]::Descendants
    function Unique($condition, $parent) {
        $found = @($parent.FindAll($desc, $condition))
        if ($found.Count -gt 1) { throw 'tray_control_ambiguous' }
        if ($found.Count -eq 1) { $found[0] }
    }
    function Named([string]$name, $parent) {
        $condition = [System.Windows.Automation.PropertyCondition]::new([System.Windows.Automation.AutomationElement]::NameProperty, $name)
        Unique $condition $parent
    }
    function Gesture($element, [bool]$right) {
        $point = $element.GetClickablePoint()
        if (-not [OMRNative]::SetCursorPos([int]$point.X, [int]$point.Y)) { throw 'tray_click_point_failed' }
        if ($right) { $down=0x0008; $up=0x0010 } else { $down=0x0002; $up=0x0004 }
        [OMRNative]::mouse_event($down,0,0,0,[UIntPtr]::Zero)
        [OMRNative]::mouse_event($up,0,0,0,[UIntPtr]::Zero)
    }
    $diagnostics.provider_retry_attempted = $false
    $diagnostics.chevron_attempted = $false
    for ($lookup = 0; $lookup -lt 2; $lookup++) {
        # The one permitted retry reacquires roots, never cached provider nodes.
        $desktop = [System.Windows.Automation.AutomationElement]::RootElement
        $diagnostics.stage = 'find-tray'
        $trayCondition = [System.Windows.Automation.PropertyCondition]::new([System.Windows.Automation.AutomationElement]::ClassNameProperty, 'Shell_TrayWnd')
        $tray = Unique $trayCondition $desktop
        if (-not $tray) { throw 'tray_window_not_exposed' }
        $diagnostics.stage = 'find-exact-icon'
        $icon = Named 'OMR Desktop — routeur local' $tray
        if (-not $icon) {
            # Exact OS names only; Button/1502 alone is never a target.
            $chevrons = @(Named 'Show hidden icons' $tray; Named 'Afficher les icônes cachées' $tray)
            $notificationCondition = [System.Windows.Automation.PropertyCondition]::new([System.Windows.Automation.AutomationElement]::ClassNameProperty, 'TrayNotifyWnd')
            $notificationArea = Unique $notificationCondition $tray
            if ($notificationArea) {
                # Observed Windows Server 2022 provider name. Bind all identity
                # fields and shell ancestry, not a generic numeric-ID fallback.
                $nativeChevron = Named 'Notification Chevron' $notificationArea
                if ($nativeChevron) {
                    if ($nativeChevron.Current.ClassName -cne 'Button' -or
                        $nativeChevron.Current.AutomationId -cne '1502' -or
                        $nativeChevron.Current.ControlType.ProgrammaticName -cne 'ControlType.Button' -or
                        $nativeChevron.Current.ProcessId -ne $tray.Current.ProcessId -or
                        $notificationArea.Current.ProcessId -ne $tray.Current.ProcessId -or
                        $tray.Current.ProcessId -le 0 -or -not $nativeChevron.Current.IsEnabled -or
                        $nativeChevron.Current.IsOffscreen) { throw 'notification_chevron_identity_refused' }
                    $chevrons += $nativeChevron
                }
            }
            if ($chevrons.Count -gt 1) { throw 'tray_control_ambiguous' }
            if ($chevrons.Count -eq 1) {
                $diagnostics.chevron_attempted = $true
                Gesture $chevrons[0] $false
                Start-Sleep -Milliseconds 400
                $overflowCondition = [System.Windows.Automation.PropertyCondition]::new([System.Windows.Automation.AutomationElement]::ClassNameProperty, 'NotifyIconOverflowWindow')
                $overflow = Unique $overflowCondition $desktop
                if ($overflow) { $icon = Named 'OMR Desktop — routeur local' $overflow }
            }
        }
        if ($icon) { break }
        if ($lookup -eq 1) { throw 'exact_omr_tray_icon_not_exposed' }
        $walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
        $diagnostics.tray_surface = GetTraySurfaceSnapshot $tray $walker
        try {
            # Observe only overflow already exposed; no diagnostic gesture.
            $overflowCondition = [System.Windows.Automation.PropertyCondition]::new([System.Windows.Automation.AutomationElement]::ClassNameProperty, 'NotifyIconOverflowWindow')
            $exposedOverflow = Unique $overflowCondition $desktop
            $diagnostics.overflow_surface = GetTraySurfaceSnapshot $exposedOverflow $walker
        } catch { $diagnostics.overflow_surface = @{status='read-failed'; nodes=@()} }
        $diagnostics.provider_comparison = GetTrayProviderComparison $desktop $walker
        if ($diagnostics.provider_comparison.status -cne 'registered') { throw 'exact_omr_tray_icon_not_exposed' }
        # Registration alone permits no click. Recheck window continuity first;
        # the next iteration still needs positively identified original targets.
        $null = GetOwnedWindow $app $identity $diagnostics
        $diagnostics.provider_retry_attempted = $true
    }
    $diagnostics.stage = 'open-icon-menu'
    Gesture $icon $true
    $item = $null
    $deadline = [DateTime]::UtcNow.AddSeconds(5)
    $diagnostics.stage = 'find-owned-menu-item'
    while (-not $item -and [DateTime]::UtcNow -lt $deadline) {
        $item = Named 'Ouvrir OMR Desktop' $desktop
        if ($item -and $item.Current.ProcessId -ne $AppPid) { $item = $null }
        if (-not $item) { Start-Sleep -Milliseconds 200 }
    }
    if (-not $item) { throw 'owned_omr_tray_menu_not_exposed' }
    $diagnostics.stage = 'click-owned-menu-item'
    Gesture $item $false
}
$selection = GetOwnedWindow $app $identity $diagnostics
@{alive=$true; visible=$selection.window.visible; identity=$selection.identity;
  window_handle=$selection.identity.handle; responding=$app.Responding; diagnostics=$diagnostics;
  processes=@($owned | Select-Object -First 32 | ForEach-Object { @{pid=$_.ProcessId; name=$_.Name} })} | ConvertTo-Json -Depth 6 -Compress
} catch {
    $code = $_.Exception.Message
    if ($code -notin @('app_process_missing','app_process_not_owned','visible_app_window_missing','native_close_failed',
        'omr_window_missing','omr_window_ambiguous','window_identity_changed','window_identity_required',
        'window_marker_failed','window_inventory_limit','window_inventory_failed',
        'tray_click_point_failed','tray_window_not_exposed','tray_control_ambiguous','exact_omr_tray_icon_not_exposed','owned_omr_tray_menu_not_exposed','notification_chevron_identity_refused')) {
        $code = 'native_' + $Action.ToLowerInvariant() + '_failed'
    }
    @{error=$code; diagnostics=$diagnostics} | ConvertTo-Json -Depth 5 -Compress
    exit 1
}
