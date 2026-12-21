# Exact diagnostic function and Reopen AST with synthetic UIA, never a GUI claim.
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$tokens=$null; $errors=$null
$ast=[System.Management.Automation.Language.Parser]::ParseFile((Join-Path $PSScriptRoot 'windows_native.ps1'),[ref]$tokens,[ref]$errors)
if ($errors.Count) { throw 'native_parse_failed' }
$functions=@($ast.FindAll({param($n)
    $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'GetTraySurfaceSnapshot'
},$true))
if ($functions.Count -ne 1) { throw 'bounded_tray_diagnostic_missing' }
. ([scriptblock]::Create($functions[0].Extent.Text))
Add-Type @'
using System;
using System.Collections.Generic;
namespace System.Windows.Automation {
    public enum TreeScope { Descendants }
    public class PropertyCondition {
        public object Property; public string Value;
        public PropertyCondition(object p,string v) { Property=p;Value=v; }
    }
    public class Kind { public string ProgrammaticName="ControlType.Button"; }
    public class Info {
        public string Name="", AutomationId="", ClassName="";
        public Kind ControlType=new Kind(); public int ProcessId=42;
        public bool IsEnabled=true, IsOffscreen=false;
    }
    public class AutomationElement {
        public static object NameProperty="Name", ClassNameProperty="ClassName";
        public static AutomationElement RootElement;
        public static List<string> Searches=new List<string>();
        public static bool FailOverflow;
        public static List<string> Clicks=new List<string>();
        public static bool AllowGestures;
        public List<AutomationElement> Children=new List<AutomationElement>();
        public AutomationElement Next; public Info Info=new Info(); public bool Broken;
        public Info Current { get { if(Broken) throw new Exception("secretcanary"); return Info; } }
        public AutomationElement FindFirst(TreeScope s,PropertyCondition c) {
            Searches.Add(Info.ClassName+":"+c.Property+":"+c.Value);
            if(FailOverflow && c.Value=="NotifyIconOverflowWindow") throw new Exception("secretcanary");
            foreach(var n in Children) {
                if(((string)c.Property=="Name"?n.Info.Name:n.Info.ClassName)==c.Value) return n;
                var found=n.FindFirst(s,c); if(found!=null) return found;
            }
            return null;
        }
        public AutomationElement[] FindAll(TreeScope s,PropertyCondition c) {
            Searches.Add(Info.ClassName+":"+c.Property+":"+c.Value);
            if(FailOverflow && c.Value=="NotifyIconOverflowWindow") throw new Exception("secretcanary");
            var matches=new List<AutomationElement>();
            foreach(var n in Children) {
                if(((string)c.Property=="Name"?n.Info.Name:n.Info.ClassName)==c.Value) matches.Add(n);
                matches.AddRange(n.FindAll(s,c));
            }
            return matches.ToArray();
        }
        public Point GetClickablePoint() {
            if(!AllowGestures) throw new Exception("unexpected_gesture");
            Clicks.Add(Info.Name); return new Point();
        }
    }
    public class Point { public double X=10,Y=20; }
    public class TreeWalker {
        public static TreeWalker ControlViewWalker=new TreeWalker();
        public int Calls;
        public AutomationElement GetFirstChild(AutomationElement n) { Calls++; return n.Children.Count==0?null:n.Children[0]; }
        public AutomationElement GetNextSibling(AutomationElement n) { Calls++; return n.Next; }
    }
}
public static class OMRNative {
    public static List<uint> Events=new List<uint>();
    public static bool SetCursorPos(int x,int y) { return x==10 && y==20; }
    public static void mouse_event(uint flags,int dx,int dy,int data,UIntPtr extra) { Events.Add(flags); }
}
'@
function Node([string]$class,[string]$name='',[string]$id='') {
    $n=[System.Windows.Automation.AutomationElement]::new()
    $n.Info.ClassName=$class; $n.Info.Name=$name; $n.Info.AutomationId=$id
    $n
}
function Append($parent,$child) {
    if ($parent.Children.Count) { $parent.Children[$parent.Children.Count-1].Next=$child }
    $parent.Children.Add($child)
}
$walker=[System.Windows.Automation.TreeWalker]::ControlViewWalker
$tray=Node 'Shell_TrayWnd'
$tray.Next=Node 'private-window' 'privatecanary'
Append $tray (Node 'fixture' 'observed-label' 'observed-id')
$result=GetTraySurfaceSnapshot $tray $walker
if ($result.status -cne 'complete' -or $result.nodes.Count -ne 2 -or
    $result.nodes[1].name -cne 'observed-label' -or $result.nodes[1].automation_id -cne 'observed-id' -or
    $result.nodes[1].control_type -cne 'ControlType.Button' -or $result.nodes[1].depth -ne 1) { throw 'tray_metadata_missing' }
'PASS tray: exact metadata from scoped surface'
$missing=GetTraySurfaceSnapshot $null $walker
$outside=GetTraySurfaceSnapshot (Node 'private-window' 'privatecanary') $walker
if ($missing.status -cne 'not-exposed' -or $outside.status -cne 'refused-root' -or $outside.nodes.Count) { throw 'tray_root_scope_failed' }
'PASS tray: missing and non-shell roots never enumerated'
$wide=Node 'Shell_TrayWnd'
1..100 | ForEach-Object { Append $wide (Node 'fixture' ('n'*200) ('i'*200)) }
$walker.Calls=0
$result=GetTraySurfaceSnapshot $wide $walker
if ($result.status -cne 'limited' -or $result.nodes.Count -ne 64 -or $walker.Calls -gt 130 -or
    $result.nodes[1].name.Length -ne 120 -or $result.nodes[1].automation_id.Length -ne 120) { throw 'tray_node_or_string_bound_failed' }
'PASS tray: 64-node traversal and 120-character string bounds'
$deep=Node 'NotifyIconOverflowWindow'; $cursor=$deep
1..10 | ForEach-Object { $child=Node 'fixture' "depth$_"; Append $cursor $child; $cursor=$child }
$result=GetTraySurfaceSnapshot $deep $walker
if ($result.status -cne 'limited' -or $result.nodes.Count -ne 5 -or $result.nodes[-1].depth -ne 4) { throw 'tray_depth_bound_failed' }
'PASS tray: four descendant levels, no deeper metadata'
$broken=Node 'Shell_TrayWnd'; $bad=Node 'fixture'; $bad.Broken=$true; Append $broken $bad
$result=GetTraySurfaceSnapshot $broken $walker
if ($result.status -cne 'read-failed' -or $result.nodes.Count -ne 1 -or
    (ConvertTo-Json $result -Depth 8) -match 'secretcanary') { throw 'tray_external_error_leaked' }
'PASS tray: partial metadata and fixed read-error status'
# Execute unchanged Reopen body, removing only assembly loads at the OS seam.
$branches=@($ast.FindAll({param($n)
    $n -is [System.Management.Automation.Language.IfStatementAst] -and
    $n.Clauses[0].Item1.Extent.Text -ceq '$Action -eq ''Reopen'''
},$true))
if ($branches.Count -ne 1) { throw 'reopen_boundary_changed' }
$branch=$branches[0].Clauses[0].Item2
$loads=@($branch.FindAll({param($n)
    $n -is [System.Management.Automation.Language.CommandAst] -and $n.GetCommandName() -eq 'Add-Type'
},$true))
if ($loads.Count -ne 2) { throw 'uia_load_boundary_changed' }
$body=$branch.Extent.Text.Substring(1,$branch.Extent.Text.Length-2)
foreach($load in $loads) { $body=$body.Replace($load.Extent.Text,'') }
$reopen=[scriptblock]::Create($body)
$serializers=@($ast.FindAll({param($n)
    $n -is [System.Management.Automation.Language.PipelineAst] -and
    $n.Extent.Text.StartsWith('@{error=$code; diagnostics=$diagnostics} | ConvertTo-Json')
},$true))
if ($serializers.Count -ne 1) { throw 'native_error_serializer_changed' }
$serialize=[scriptblock]::Create($serializers[0].Extent.Text)
# Compare integration only: exact provider helper is exercised in its own child.
function GetTrayProviderComparison($desktop,$walker) {
    $script:comparisons++
    if ($script:nextDesktop) { [System.Windows.Automation.AutomationElement]::RootElement=$script:nextDesktop }
    @{status=$script:providerStatus; tray_surface=@{status='complete'; nodes=@(@{name='after-proxy'; depth=0})}}
}
function GetOwnedWindow($app,$identity,$diagnostics) {
    $script:identityChecks++
    if ($script:identityChanged) { throw 'window_identity_changed' }
}
$script:nextDesktop=$null; $script:providerStatus='registered'; $script:identityChecks=0; $script:identityChanged=$false
$app=@{}; $identity=@{}; $AppPid=42
$script:comparisons=0
foreach($overflowPresent in @($false,$true)) {
    $desktop=Node 'desktop' 'privatecanary'; $tray=Node 'Shell_TrayWnd'
    Append $tray (Node 'fixture' 'actual-chevron-label' 'actual-chevron-id')
    Append $desktop $tray
    if ($overflowPresent) { Append $desktop (Node 'NotifyIconOverflowWindow' 'overflow-observed') }
    Append $desktop (Node 'private-window' 'privatecanary')
    [System.Windows.Automation.AutomationElement]::RootElement=$desktop
    $diagnostics=@{}; $code=''
    try { & $reopen } catch { $code=$_.Exception.Message }
    if ($code -cne 'exact_omr_tray_icon_not_exposed' -or $diagnostics.chevron_attempted -or
        $diagnostics.stage -cne 'find-exact-icon') { throw 'tray_primary_error_or_gestures_changed' }
    if (-not $diagnostics.ContainsKey('tray_surface') -or -not $diagnostics.ContainsKey('overflow_surface')) { throw 'tray_failure_snapshot_missing' }
    $json=& $serialize
    $decoded=$json | ConvertFrom-Json
    if ($json -match 'privatecanary|secretcanary' -or $decoded.diagnostics.tray_surface.nodes[1].name -cne 'actual-chevron-label') { throw 'tray_scope_or_json_depth_failed' }
    if ($decoded.diagnostics.provider_comparison.status -cne 'registered' -or
        $decoded.diagnostics.provider_comparison.tray_surface.nodes[0].name -cne 'after-proxy') { throw 'provider_comparison_json_depth_failed' }
    $expected=if($overflowPresent){'complete'}else{'not-exposed'}
    if ($decoded.diagnostics.overflow_surface.status -cne $expected) { throw 'tray_existing_overflow_missing' }
    "PASS tray: exact Reopen failure, no gesture, overflow-present=$overflowPresent, JSON intact"
}
[System.Windows.Automation.AutomationElement]::FailOverflow=$true
$bad=Node 'fixture'; $bad.Broken=$true; Append $tray $bad
$diagnostics=@{}; $code=''
try { & $reopen } catch { $code=$_.Exception.Message }
$json=& $serialize
if ($code -cne 'exact_omr_tray_icon_not_exposed' -or $comparisons -ne 3 -or
    $diagnostics.tray_surface.status -cne 'read-failed' -or
    $diagnostics.overflow_surface.status -cne 'read-failed' -or $json -match 'secretcanary') { throw 'tray_read_error_masked_primary' }
'PASS tray: snapshot and overflow lookup failures cannot mask primary error'
[System.Windows.Automation.AutomationElement]::FailOverflow=$false
foreach($case in @('normal','fresh-icon','fresh-overflow','no-improvement','provider-missing','provider-invalid','provider-failed','identity-changed','ambiguous-icon','ambiguous-root','ambiguous-chevron','ambiguous-menu','wrong-menu-owner')) {
    $script:comparisons=0; $script:identityChecks=0; $script:identityChanged=$case -eq 'identity-changed'
    $script:providerStatus=switch($case) {
        'provider-missing' {'provider-file-missing'}
        'provider-invalid' {'identity-mismatch'}
        'provider-failed' {'registration-failed'}
        default {'registered'}
    }
    $first=Node 'desktop'; $firstTray=Node 'Shell_TrayWnd'; Append $first $firstTray
    Append $firstTray (Node 'Button' '' '1502')
    $fresh=Node 'desktop'; $freshTray=Node 'Shell_TrayWnd'; Append $fresh $freshTray
    $icon=Node 'fixture' 'OMR Desktop — routeur local'
    if ($case -eq 'fresh-overflow') {
        Append $freshTray (Node 'Button' 'Show hidden icons')
        $overflow=Node 'NotifyIconOverflowWindow'; Append $overflow $icon; Append $fresh $overflow
    } elseif ($case -eq 'ambiguous-chevron') {
        Append $freshTray (Node 'Button' 'Show hidden icons')
        Append $freshTray (Node 'Button' 'Show hidden icons')
    } elseif ($case -ne 'no-improvement') { Append $freshTray $icon }
    if ($case -eq 'ambiguous-icon') { Append $freshTray (Node 'fixture' 'OMR Desktop — routeur local') }
    if ($case -eq 'ambiguous-root') { Append $fresh (Node 'Shell_TrayWnd') }
    $menu=Node 'MenuItem' 'Ouvrir OMR Desktop'; Append $fresh $menu
    if ($case -eq 'wrong-menu-owner') { $menu.Info.ProcessId=99 }
    if ($case -eq 'ambiguous-menu') { Append $fresh (Node 'MenuItem' 'Ouvrir OMR Desktop') }
    $script:nextDesktop=$fresh
    [System.Windows.Automation.AutomationElement]::RootElement=if($case -eq 'normal'){$fresh}else{$first}
    [System.Windows.Automation.AutomationElement]::Clicks.Clear()
    [System.Windows.Automation.AutomationElement]::AllowGestures=$true
    [System.Windows.Automation.AutomationElement]::Searches.Clear()
    [OMRNative]::Events.Clear()
    $diagnostics=@{}; $code=''
    try { & $reopen } catch { $code=$_.Exception.Message }
    $expected=switch($case) {
        {$_ -in @('normal','fresh-icon','fresh-overflow')} {''}
        'identity-changed' {'window_identity_changed'}
        {$_ -in @('ambiguous-icon','ambiguous-root','ambiguous-chevron','ambiguous-menu')} {'tray_control_ambiguous'}
        'wrong-menu-owner' {'owned_omr_tray_menu_not_exposed'}
        default {'exact_omr_tray_icon_not_exposed'}
    }
    if ($code -cne $expected -or $comparisons -ne [int]($case -ne 'normal')) { throw "tray_retry_status_$case`: $code" }
    $shouldRetry=$case -notin @('normal','provider-missing','provider-invalid','provider-failed')
    $retried=$diagnostics.ContainsKey('provider_retry_attempted') -and $diagnostics.provider_retry_attempted
    if ($identityChecks -ne [int]$shouldRetry -or $retried -ne ($shouldRetry -and $case -ne 'identity-changed')) { throw "tray_retry_identity_$case" }
    $clicks=@([System.Windows.Automation.AutomationElement]::Clicks)
    if ($case -in @('normal','fresh-icon','fresh-overflow')) {
        $expectedClicks=if($case -eq 'fresh-overflow'){'Show hidden icons|OMR Desktop — routeur local|Ouvrir OMR Desktop'}else{'OMR Desktop — routeur local|Ouvrir OMR Desktop'}
        $expectedEvents=if($case -eq 'fresh-overflow'){'2,4,8,16,2,4'}else{'8,16,2,4'}
        if (($clicks -join '|') -cne $expectedClicks -or ([OMRNative]::Events -join ',') -cne $expectedEvents) { throw "tray_retry_gesture_$case" }
    } elseif ($case -in @('ambiguous-menu','wrong-menu-owner')) {
        if (($clicks -join '|') -cne 'OMR Desktop — routeur local') { throw 'unowned_menu_clicked' }
    } elseif ($clicks.Count) { throw "unidentified_control_clicked_$case" }
    $trayRootQueries=@([System.Windows.Automation.AutomationElement]::Searches | Where-Object { $_ -ceq 'desktop:ClassName:Shell_TrayWnd' }).Count
    if ($trayRootQueries -ne (1+[int]($shouldRetry -and $case -ne 'identity-changed'))) { throw 'tray_retry_not_bounded_or_not_fresh' }
    "PASS retry: $case; exact selectors, bounded retry, identity and original gestures"
}
foreach($case in @('observed-native','wrong-name','wrong-class','wrong-id','wrong-kind','wrong-owner','disabled','offscreen','wrong-scope')) {
    $script:comparisons=0; $script:identityChecks=0; $script:identityChanged=$false
    $script:providerStatus='registered'; $script:nextDesktop=$null
    $desktop=Node 'desktop'; $tray=Node 'Shell_TrayWnd'; Append $desktop $tray
    $area=Node 'TrayNotifyWnd'; Append $tray $area
    $chevron=Node 'Button' 'Notification Chevron' '1502'
    if($case -eq 'wrong-name') { $chevron.Info.Name='' }
    if($case -eq 'wrong-class') { $chevron.Info.ClassName='ToolbarWindow32' }
    if($case -eq 'wrong-id') { $chevron.Info.AutomationId='1503' }
    if($case -eq 'wrong-kind') { $chevron.Info.ControlType.ProgrammaticName='ControlType.Pane' }
    if($case -eq 'wrong-owner') { $chevron.Info.ProcessId=99 }
    if($case -eq 'disabled') { $chevron.Info.IsEnabled=$false }
    if($case -eq 'offscreen') { $chevron.Info.IsOffscreen=$true }
    if($case -eq 'wrong-scope') { Append $tray $chevron } else { Append $area $chevron }
    $overflow=Node 'NotifyIconOverflowWindow'; Append $overflow (Node 'fixture' 'OMR Desktop — routeur local'); Append $desktop $overflow
    Append $desktop (Node 'MenuItem' 'Ouvrir OMR Desktop')
    [System.Windows.Automation.AutomationElement]::RootElement=$desktop
    [System.Windows.Automation.AutomationElement]::Clicks.Clear()
    [System.Windows.Automation.AutomationElement]::AllowGestures=$true
    $diagnostics=@{}; $code=''
    try { & $reopen } catch { $code=$_.Exception.Message }
    if($case -eq 'observed-native') {
        if($code -or ([System.Windows.Automation.AutomationElement]::Clicks -join '|') -cne 'Notification Chevron|OMR Desktop — routeur local|Ouvrir OMR Desktop') { throw "observed_chevron_failed: $code" }
    } else {
        $expected=if($case -in @('wrong-name','wrong-scope')){'exact_omr_tray_icon_not_exposed'}else{'notification_chevron_identity_refused'}
        if($code -cne $expected -or [System.Windows.Automation.AutomationElement]::Clicks.Count) { throw "unsafe_chevron_$case`: $code" }
    }
    "PASS observed chevron: $case; positive name/class/id/kind/owner/scope required"
}
'PASS: synthetic tray diagnostics/retry only; no native Windows GUI executed.'
