# Exact provider diagnostic functions with child-local CLR seams, never native UIA.
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
Add-Type @'
using System;
using System.Collections.Generic;
using System.Reflection;
using System.Reflection.Emit;
// Actual CLR types/fields, including the namespace declared in WPF v10 Main.cs.
namespace UIAutomationClientsideProviders {
    public static class UIAutomationClientSideProviders {
        public static System.Windows.Automation.ClientSideProviderDescription[] ClientSideProviderDescriptionTable =
            new System.Windows.Automation.ClientSideProviderDescription[1];
    }
}
public static class ProviderTypes {
    public const string Name="UIAutomationClientsideProviders.UIAutomationClientSideProviders";
    public static Assembly Create(string mode) {
        var assembly=AssemblyBuilder.DefineDynamicAssembly(new AssemblyName("Fixture"+Guid.NewGuid().ToString("N")),AssemblyBuilderAccess.Run);
        var module=assembly.DefineDynamicModule("Fixture");
        var tableType=typeof(System.Windows.Automation.ClientSideProviderDescription[]);
        var attrs=mode=="type-private"?TypeAttributes.NotPublic:TypeAttributes.Public;
        Type parent=typeof(object);
        if(mode=="field-inherited") {
            var b=module.DefineType("Parent",TypeAttributes.Public);
            b.DefineField("ClientSideProviderDescriptionTable",tableType,FieldAttributes.Public|FieldAttributes.Static);
            parent=b.CreateType();
        }
        var t=module.DefineType(mode=="type-case"?Name.Replace("Clientside","ClientSide"):Name,attrs,parent);
        if(mode!="field-missing" && mode!="field-inherited" && mode!="field-property") {
            var flags=mode=="field-private"?FieldAttributes.Private:FieldAttributes.Public;
            if(mode!="field-instance") flags|=FieldAttributes.Static;
            t.DefineField("ClientSideProviderDescriptionTable",mode=="field-type"?typeof(object[]):tableType,flags);
        }
        if(mode=="field-property") {
            var p=t.DefineProperty("ClientSideProviderDescriptionTable",PropertyAttributes.None,tableType,null);
            var get=t.DefineMethod("get_ClientSideProviderDescriptionTable",MethodAttributes.Public|MethodAttributes.Static|MethodAttributes.SpecialName,tableType,Type.EmptyTypes);
            get.GetILGenerator().Emit(OpCodes.Ldnull); get.GetILGenerator().Emit(OpCodes.Ret); p.SetGetMethod(get);
        }
        if(mode=="field-read-error") {
            var init=t.DefineTypeInitializer().GetILGenerator();
            init.Emit(OpCodes.Ldstr,"secretcanary");
            init.Emit(OpCodes.Newobj,typeof(Exception).GetConstructor(new[]{typeof(string)})); init.Emit(OpCodes.Throw);
        }
        var type=t.CreateType();
        var field=type.GetField("ClientSideProviderDescriptionTable",BindingFlags.Public|BindingFlags.Static|BindingFlags.DeclaredOnly);
        if(field!=null && field.FieldType==tableType && mode!="table-null" && mode!="field-read-error")
            field.SetValue(null,Array.CreateInstance(tableType.GetElementType(),mode=="table-empty"?0:1));
        return type.Assembly;
    }
}
public class FixtureSigner {
    public string SubjectValue="CN=Microsoft Corporation, O=Microsoft Corporation, C=US";
    public string Case;
    public string Subject {
        get { if(Case=="org-read-error") throw new Exception("secretcanary"); return SubjectValue; }
        set { SubjectValue=value; }
    }
    public string GetNameInfo(System.Security.Cryptography.X509Certificates.X509NameType type,bool issuer) {
        if(Case=="name-read-error") throw new Exception("secretcanary");
        if(Case=="wrong-name") return "secretcanary";
        if(Case=="name-case") return "microsoft corporation";
        return State.Mode=="wrong-signer"?"Other Corporation":"Microsoft Corporation";
    }
}
public class FixtureName {
    public string Name, CultureName=""; public Version Version=new Version(10,0,0,0);
    public byte[] Token=new byte[]{49,191,56,86,173,54,78,53};
    public string FullName { get { return Name+", Version="+Version+", Culture="+(CultureName==""?"neutral":CultureName)+", PublicKeyToken="+Convert.ToHexString(Token).ToLowerInvariant(); } }
    public byte[] GetPublicKeyToken() { return Token; }
    public static FixtureName GetAssemblyName(string path) {
        State.Reads++; State.Paths.Add(path);
        if(State.Mode=="read-error") throw new Exception("secretcanary");
        return State.Candidate;
    }
}
public class FixtureAssembly {
    public FixtureName Identity; public string Location, ImageRuntimeVersion="v4.0.30319";
    public Type GetType(string name,bool throwOnError,bool ignoreCase) {
        State.TypeLookups++;
        if(name!=ProviderTypes.Name || throwOnError || ignoreCase) throw new Exception("type_lookup_contract_changed");
        if(State.Mode=="type-error") throw new Exception("secretcanary");
        if(State.Mode=="type-missing") return null;
        var assembly=State.Mode=="type-forwarded"?ProviderTypes.Create("normal"):State.ProviderRuntime;
        return assembly.GetType(name,throwOnError,ignoreCase);
    }
    public override bool Equals(object other) { return Object.ReferenceEquals(other,State.ProviderRuntime); }
    public override int GetHashCode() { return State.ProviderRuntime.GetHashCode(); }
    public FixtureName GetName() { return Identity; }
    public static FixtureAssembly GetAssembly(Type type) { return State.Client; }
    public static FixtureAssembly LoadFrom(string path) {
        State.Loads++; State.Paths.Add(path);
        if(State.Signatures!=2) throw new Exception("load_before_provenance");
        if(State.Mode=="load-error") throw new Exception("secretcanary");
        var a=new FixtureAssembly { Identity=State.Candidate, Location=path };
        if(State.Mode=="loaded-path") a.Location="/untrusted/other.dll";
        if(State.Mode=="loaded-name") a.Identity=new FixtureName { Name="other" };
        if(State.Mode=="loaded-case") a.Identity=new FixtureName { Name=State.Candidate.Name.ToLowerInvariant(), Token=State.Candidate.Token };
        if(State.Mode=="loaded-token") a.Identity=new FixtureName { Name=State.Candidate.Name };
        if(State.Mode=="loaded-version") a.Identity=new FixtureName { Name=State.Candidate.Name, Token=State.Candidate.Token, Version=new Version(99,0,0,0) };
        if(State.Mode=="loaded-culture") a.Identity=new FixtureName { Name=State.Candidate.Name, Token=State.Candidate.Token, CultureName="fr" };
        State.Assemblies.Add(a); return a;
    }
}
public class FixtureDomain {
    public static FixtureDomain CurrentDomain=new FixtureDomain();
    public FixtureAssembly[] GetAssemblies() {
        if(State.Mode=="inventory-error") throw new Exception("privatecanary");
        return State.Assemblies.ToArray();
    }
}
public static class State {
    public static string Mode;
    public static string SignatureFile,SignatureCase;
    public static object ObservedCertificate;
    public static FixtureAssembly Client; public static FixtureName Candidate;
    public static Assembly ProviderRuntime;
    public static System.Windows.Automation.ClientSideProviderDescription[] Registered;
    public static List<FixtureAssembly> Assemblies=new List<FixtureAssembly>();
    public static List<string> Paths=new List<string>();
    public static int Reads,Loads,Registrations,Signatures,LegacyRegistrations,TypeLookups;
}
namespace System.Windows.Automation {
    public struct ClientSideProviderDescription { }
    public class AutomationElement { public static object ClassNameProperty="class"; }
    public enum TreeScope { Descendants }
    public class PropertyCondition {
        public string Value;
        public PropertyCondition(object property,string value) { Value=value; }
    }
    public static class ClientSettings {
        public static void RegisterClientSideProviderAssembly(FixtureName name) {
            State.LegacyRegistrations++;
            // WPF v10 ProxyManager.RegisterProxyAssembly: real case-sensitive CLR lookup.
            var t=State.ProviderRuntime.GetType(name.Name+".UIAutomationClientSideProviders");
            if(t==null) throw new Exception("ProxyAssemblyNotLoadedException");
            throw new Exception("legacy_registration_must_not_be_used");
        }
        public static void RegisterClientSideProviders(ClientSideProviderDescription[] table) {
            State.Registrations++; State.Registered=table;
            var expected=State.ProviderRuntime.GetType(ProviderTypes.Name).GetField("ClientSideProviderDescriptionTable").GetValue(null);
            if(State.Signatures!=2 || State.Loads!=1 || State.Registrations!=1 || !Object.ReferenceEquals(table,expected))
                throw new Exception("table_registration_contract_changed");
            if(State.Mode=="register-error") throw new Exception("secretcanary");
        }
    }
}
public class FixtureDesktop {
    public List<string> Searches=new List<string>();
    public object FindFirst(System.Windows.Automation.TreeScope s,System.Windows.Automation.PropertyCondition c) {
        Searches.Add(c.Value);
        if(State.Mode=="lookup-error") throw new Exception("privatecanary");
        return c.Value=="Shell_TrayWnd"?c.Value:null;
    }
}
'@
# Bind seams before parsing unchanged function text; never rewrite production code.
$types=[psobject].Assembly.GetType('System.Management.Automation.TypeAccelerators')
$types::Add('Reflection.Assembly',[FixtureAssembly])
$types::Add('Reflection.AssemblyName',[FixtureName])
$types::Add('AppDomain',[FixtureDomain])
$tokens=$null; $errors=$null
$ast=[System.Management.Automation.Language.Parser]::ParseFile((Join-Path $PSScriptRoot 'windows_native.ps1'),[ref]$tokens,[ref]$errors)
if ($errors.Count) { throw 'native_parse_failed' }
$names=@('GetUIAAssemblyInventory','GetTrayProviderComparison')
$functions=@($ast.FindAll({param($n)
    $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -in $names
},$true))
if ($functions.Count -ne 2) { throw 'uia_provider_comparison_missing' }
foreach($f in $functions) { . ([scriptblock]::Create($f.Extent.Text)) }
$serializers=@($ast.FindAll({param($n)
    $n -is [System.Management.Automation.Language.PipelineAst] -and
    $n.Extent.Text.StartsWith('@{error=$code; diagnostics=$diagnostics} | ConvertTo-Json')
},$true))
if ($serializers.Count -ne 1) { throw 'native_error_serializer_changed' }
$serialize=[scriptblock]::Create($serializers[0].Extent.Text)
function Test-Path([string]$LiteralPath,[string]$PathType) {
    if ($PathType -cne 'Leaf' -or $LiteralPath -ine $script:providerPath) { throw 'unscoped_file_probe' }
    $script:probes++
    [State]::Mode -cne 'missing'
}
function Get-Item {
    [CmdletBinding()]param([string]$LiteralPath,[switch]$Force)
    if ($LiteralPath -cnotin @($PSHOME,[State]::Client.Location,$script:providerPath)) { throw 'unscoped_item_probe' }
    $reparse=([State]::Mode -eq 'reparse-provider' -and $LiteralPath -eq $script:providerPath) -or
        ([State]::Mode -eq 'reparse-client' -and $LiteralPath -eq [State]::Client.Location) -or
        ([State]::Mode -eq 'reparse-root' -and $LiteralPath -eq $PSHOME)
    [pscustomobject]@{Attributes=$(if($reparse){[IO.FileAttributes]::ReparsePoint}else{[IO.FileAttributes]::Normal}); PSIsContainer=($LiteralPath -eq $PSHOME)}
}
function Get-AuthenticodeSignature {
    [CmdletBinding()]param([string]$LiteralPath)
    if ($LiteralPath -cnotin @([State]::Client.Location,$script:providerPath)) { throw 'unscoped_signature_probe' }
    [State]::Signatures++
    $logical=if ($LiteralPath -eq $script:providerPath) { 'provider' } else { 'client' }
    if ([State]::SignatureFile -in @($logical,'both')) {
        $case=[State]::SignatureCase
        if ($case -eq 'read-error') { throw 'secretcanary' }
        $cert=if ($null -ne [State]::ObservedCertificate) { [State]::ObservedCertificate }
            else { $fake=[FixtureSigner]::new(); $fake.Case=$case; $fake }
        $status=switch ($case) {
            {$_ -in @('UnknownError','NotSigned','HashMismatch','NotTrusted','NotSupportedFileFormat','Incompatible')} { $_ }
            'unknown-status' { 'secretcanary' }
            default { 'Valid' }
        }
        if ($case -eq 'no-signer') { $cert=$null }
        if ($null -eq [State]::ObservedCertificate) {
            switch ($case) {
                'wrong-org' { $cert.Subject='CN=secretcanary, O=Other Corporation, C=US' }
                'near-org' { $cert.Subject='CN=secretcanary, O=Microsoft Corporation Other, C=US' }
                'org-case' { $cert.Subject='CN=secretcanary, O=microsoft corporation, C=US' }
            }
        }
        return @{Status=$status; SignerCertificate=$cert}
    }
    if ([State]::Mode -eq 'signature-error') { throw 'secretcanary' }
    $status='Valid'; $cert=[FixtureSigner]::new()
    if ($LiteralPath -eq $script:providerPath) {
        switch ([State]::Mode) {
            'untrusted-signature' { $status='NotTrusted' }
            'not-signed' { $status='NotSigned' }
            'hash-mismatch' { $status='HashMismatch' }
            'no-certificate' { $cert=$null }
            'wrong-organization' { $cert.Subject='CN=Microsoft Corporation, O=Other Corporation, C=US' }
            'near-organization' { $cert.Subject='CN=Microsoft Corporation, O=Microsoft Corporation Other, C=US' }
        }
    } elseif ([State]::Mode -eq 'client-signature') { $status='NotTrusted' }
    @{Status=$status; SignerCertificate=$cert}
}
function GetTraySurfaceSnapshot($surface,$walker) {
    if ($walker -cne 'same-walker') { throw 'walker_changed' }
    $script:snapshots++
    if ($surface -and $surface -cne 'Shell_TrayWnd') { throw 'unscoped_snapshot' }
    @{status=$(if($surface){'complete'}else{'not-exposed'}); nodes=@(@{name='after-proxy'; depth=0})}
}
function Reset([string]$mode) {
    [State]::SignatureFile=$null; [State]::SignatureCase=$null
    [State]::ObservedCertificate=$null
    [State]::Mode=$mode; [State]::Reads=0; [State]::Loads=0; [State]::Registrations=0; [State]::Registered=$null
    [State]::LegacyRegistrations=0; [State]::TypeLookups=0
    [State]::ProviderRuntime=if ($mode -match '^(type-case|type-private|field-|table-)') {
        [ProviderTypes]::Create($mode)
    } else { [UIAutomationClientsideProviders.UIAutomationClientSideProviders].Assembly }
    [State]::Candidate=[FixtureName]::new(); [State]::Candidate.Name='UIAutomationClientSideProviders'
    [State]::Candidate.Token=[Convert]::FromHexString('b77a5c561934e089')
    [State]::Client=[FixtureAssembly]::new(); [State]::Client.Identity=[FixtureName]::new()
    [State]::Client.Identity.Name='UIAutomationClient'
    $folder=$PSHOME
    [State]::Client.Location=Join-Path $folder 'UIAutomationClient.dll'
    $script:providerPath=Join-Path $folder 'UIAutomationClientSideProviders.dll'
    [State]::Assemblies.Clear(); [State]::Paths.Clear(); [State]::Assemblies.Add([State]::Client)
    $private=[FixtureAssembly]::new(); $private.Identity=[FixtureName]::new(); $private.Identity.Name='privatecanary'
    [State]::Assemblies.Add($private)
    $script:probes=0; $script:snapshots=0; [State]::Signatures=0
}
$clr=[UIAutomationClientsideProviders.UIAutomationClientSideProviders].Assembly
if ($null -ne $clr.GetType('UIAutomationClientSideProviders.UIAutomationClientSideProviders') -or
    $null -eq $clr.GetType('UIAutomationClientsideProviders.UIAutomationClientSideProviders')) { throw 'real_clr_case_contract_changed' }
foreach($case in @('normal','already-loaded','loaded-other-folder','ambiguous','missing','name','version','culture','unsigned','token','read-error','load-error','loaded-path','loaded-name','register-error','lookup-error','inventory-error')) {
    Reset $case
    switch ($case) {
        {$_ -in @('already-loaded','loaded-other-folder','ambiguous')} {
            if ($case -eq 'loaded-other-folder') { $script:providerPath=Join-Path ([IO.Path]::GetTempPath()) 'gac-provider/UIAutomationClientSideProviders.dll' }
            $a=[FixtureAssembly]::new(); $a.Identity=[State]::Candidate; $a.Location=$script:providerPath
            [State]::Assemblies.Add($a)
            if ($case -eq 'ambiguous') { [State]::Assemblies.Add($a) }
        }
        'name' { [State]::Candidate.Name='other' }
        'version' { [State]::Candidate.Version=[version]'99.0.0.0' }
        'culture' { [State]::Candidate.CultureName='fr' }
        'unsigned' { [State]::Candidate.Token=[byte[]]@() }
        'token' { [State]::Candidate.Token=[byte[]]@(1,2,3) }
    }
    $desktop=[FixtureDesktop]::new()
    $r=GetTrayProviderComparison $desktop 'same-walker'
    $expected=switch($case) {
        'loaded-other-folder' { 'path-refused' }
        {$_ -in @('normal','already-loaded')} { 'registered' }
        'ambiguous' { 'loaded-provider-ambiguous' }
        'inventory-error' { 'provider-read-failed' }
        'missing' { 'provider-file-missing' }
        {$_ -in @('name','version','culture','unsigned','token')} { 'identity-mismatch' }
        'read-error' { 'provider-read-failed' }
        'load-error' { 'load-failed' }
        {$_ -in @('loaded-path','loaded-name')} { 'loaded-identity-mismatch' }
        'register-error' { 'registration-failed' }
        'lookup-error' { 'registered' }
    }
    if ($r.status -cne $expected) { throw "provider_status_$case`: $($r.status) != $expected" }
    $canLoad=$case -notin @('loaded-other-folder','ambiguous','inventory-error','missing','name','version','culture','unsigned','token','read-error')
    $canRegister=$canLoad -and $case -notin @('load-error','loaded-path','loaded-name')
    $expectedProbes=[int]($case -notin @('loaded-other-folder','ambiguous','inventory-error'))
    if ([State]::Loads -ne [int]$canLoad -or [State]::Registrations -ne [int]$canRegister -or $probes -ne $expectedProbes) { throw "provider_side_effect_$case" }
    if ($case -in @('normal','already-loaded')) {
        if ([State]::Signatures -ne 2 -or $r.provenance -cne 'microsoft-authenticode' -or
            $r.candidate.identity -cne 'UIAutomationClientSideProviders, Version=10.0.0.0, Culture=neutral, PublicKeyToken=b77a5c561934e089') { throw 'real_identity_or_provenance_changed' }
        if (-not [object]::ReferenceEquals([State]::Registered,[UIAutomationClientsideProviders.UIAutomationClientSideProviders]::ClientSideProviderDescriptionTable) -or
            ($desktop.Searches -join ',') -cne 'Shell_TrayWnd,NotifyIconOverflowWindow' -or $snapshots -ne 2 -or
            $r.tray_surface.status -cne 'complete' -or $r.overflow_surface.status -cne 'not-exposed') { throw 'provider_comparison_scope_or_identity_changed' }
    } elseif ($case -ne 'lookup-error' -and ($snapshots -or $desktop.Searches.Count)) { throw 'snapshot_after_failed_registration' }
    if ($case -eq 'lookup-error' -and ($r.tray_surface.status -cne 'read-failed' -or $r.overflow_surface.status -cne 'read-failed')) { throw 'provider_read_failure_missing' }
    $json=$r | ConvertTo-Json -Depth 8 -Compress
    if ($json -match 'secretcanary|privatecanary|/installed|/untrusted') { throw 'provider_private_data_leaked' }
    if ($case -eq 'normal' -and ($r.loaded_before.assemblies.Count -ne 1 -or $r.loaded_after.assemblies.Count -ne 2)) { throw 'actual_loaded_inventory_missing' }
    if ($case -eq 'already-loaded' -and $r.loaded_before.assemblies.Count -ne 2) { throw 'auto_loaded_provider_ignored' }
    if ($case -eq 'inventory-error' -and ($r.loaded_before.status -cne 'read-failed' -or $r.loaded_after.status -cne 'read-failed')) { throw 'inventory_failure_hidden' }
    if ([State]::LegacyRegistrations) { throw 'legacy_registration_reintroduced' }
    "PASS provider: $case"
}
Reset 'untrusted-signature'
$r=GetTrayProviderComparison ([FixtureDesktop]::new()) 'same-walker'
if ($r.status -cne 'provenance-refused' -or [State]::Loads -or [State]::Registrations -or $snapshots) { throw 'untrusted_signature_accepted' }
'PASS provider: untrusted signature refused before load'
foreach ($case in @('provider-client-token','client-token','client-name','client-version','client-culture',
    'not-signed','hash-mismatch','wrong-signer','wrong-organization','near-organization','no-certificate','signature-error','client-signature',
    'reparse-provider','reparse-client','reparse-root','client-outside','preloaded-token','mixedcase-loaded','ambiguous-case',
    'loaded-case','loaded-token','loaded-version','loaded-culture')) {
    Reset $case
    $expected='identity-mismatch'; $loads=0; $registers=0
    switch ($case) {
        'provider-client-token' { [State]::Candidate.Token=[State]::Client.Identity.Token }
        'client-token' { [State]::Client.Identity.Token=[State]::Candidate.Token }
        'client-name' { [State]::Client.Identity.Name='OtherClient' }
        'client-version' { [State]::Client.Identity.Version=[Version]'99.0.0.0' }
        'client-culture' { [State]::Client.Identity.CultureName='fr' }
        {$_ -in @('not-signed','hash-mismatch','wrong-signer','wrong-organization','near-organization','no-certificate','signature-error','client-signature')} { $expected='provenance-refused' }
        {$_ -in @('reparse-provider','reparse-client','reparse-root')} { $expected='path-refused' }
        'client-outside' { [State]::Client.Location=Join-Path ([IO.Path]::GetTempPath()) 'UIAutomationClient.dll'; $expected='path-refused' }
        {$_ -in @('preloaded-token','mixedcase-loaded','ambiguous-case')} {
            $a=[FixtureAssembly]::new(); $a.Identity=[FixtureName]::new()
            $a.Identity.Name='uiautomationclientsideproviders'; $a.Identity.Token=[State]::Candidate.Token
            $a.Location=$script:providerPath; [State]::Assemblies.Add($a)
            if ($case -eq 'preloaded-token') { $a.Identity.Token=[State]::Client.Identity.Token; $expected='loaded-identity-mismatch' }
            elseif ($case -eq 'ambiguous-case') {
                $b=[FixtureAssembly]::new(); $b.Identity=[State]::Candidate; $b.Location=$script:providerPath
                [State]::Assemblies.Add($b); $expected='loaded-provider-ambiguous'
            } else { $expected='registered'; $loads=1; $registers=1 }
        }
        'loaded-case' { $expected='registered'; $loads=1; $registers=1 }
        {$_ -in @('loaded-token','loaded-version','loaded-culture')} { $expected='loaded-identity-mismatch'; $loads=1 }
    }
    $desktop=[FixtureDesktop]::new(); $r=GetTrayProviderComparison $desktop 'same-walker'
    if ($r.status -cne $expected) { throw "provider_status_$case`: $($r.status) != $expected" }
    if ([State]::Loads -ne $loads -or [State]::Registrations -ne $registers) { throw "provider_side_effect_$case" }
    if ($registers) {
        if ([State]::Signatures -ne 2 -or $r.provenance -cne 'microsoft-authenticode' -or $snapshots -ne 2) { throw "provider_provenance_missing_$case" }
        if ($case -eq 'mixedcase-loaded' -and ($r.source -cne 'loaded-provider' -or $r.loaded_before.assemblies.Count -ne 2)) { throw 'mixedcase_provider_ignored' }
    } elseif ($snapshots -or $desktop.Searches.Count) { throw "provider_snapshot_after_refusal_$case" }
    if (($r | ConvertTo-Json -Depth 8 -Compress) -match 'secretcanary|privatecanary|/untrusted') { throw "provider_diagnostic_leak_$case" }
    if ([State]::LegacyRegistrations) { throw 'legacy_registration_reintroduced' }
    "PASS provider: $case"
}
foreach ($case in @('type-missing','type-case','type-private','type-forwarded','type-error',
    'field-missing','field-private','field-instance','field-property','field-inherited','field-type',
    'field-read-error','table-null','table-empty')) {
    Reset $case
    $expected=if ($case -like 'type-*') { 'provider-type-refused' }
        elseif ($case -eq 'field-read-error' -or $case -like 'table-*') { 'provider-table-refused' }
        else { 'provider-field-refused' }
    $desktop=[FixtureDesktop]::new(); $r=GetTrayProviderComparison $desktop 'same-walker'
    if ($r.status -cne $expected) { throw "provider_status_$case`: $($r.status) != $expected" }
    if ([State]::Signatures -ne 2 -or [State]::Loads -ne 1 -or [State]::TypeLookups -ne 1 -or
        [State]::Registrations -or [State]::LegacyRegistrations -or $snapshots -or $desktop.Searches.Count) { throw "provider_side_effect_$case" }
    if (($r | ConvertTo-Json -Depth 8 -Compress) -match 'secretcanary|privatecanary|Fixture') { throw "provider_diagnostic_leak_$case" }
    "PASS provider: $case"
}
function ExpectedSignatureCheck([string]$file,[string]$case) {
    $row=@{file=$file; status='Valid'; signer_present=$null; simple_name_matches=$null; organization_matches=$null; predicate='accepted'}
    if ($case -eq 'read-error') { $row.status='unavailable'; $row.predicate='signature-read-failed'; return $row }
    if ($case -in @('UnknownError','NotSigned','HashMismatch','NotTrusted','NotSupportedFileFormat','Incompatible','unknown-status')) {
        $row.status=if ($case -eq 'unknown-status') { 'other' } else { $case }
        $row.predicate='status'; return $row
    }
    $row.signer_present=$case -cne 'no-signer'
    if (-not $row.signer_present) { $row.predicate='signer'; return $row }
    if ($case -eq 'name-read-error') { $row.predicate='simple-name-read-failed'; return $row }
    $row.simple_name_matches=$case -cnotin @('wrong-name','name-case')
    if (-not $row.simple_name_matches) { $row.predicate='simple-name'; return $row }
    if ($case -eq 'org-read-error') { $row.predicate='organization-read-failed'; return $row }
    $row.organization_matches=$case -cnotin @('wrong-org','near-org','org-case')
    if (-not $row.organization_matches) { $row.predicate='organization' }
    $row
}
foreach ($file in @('client','provider')) {
    foreach ($case in @('valid','UnknownError','NotSigned','HashMismatch','NotTrusted','NotSupportedFileFormat','Incompatible',
        'unknown-status','read-error','no-signer','wrong-name','name-case','name-read-error','wrong-org','near-org','org-case','org-read-error')) {
        Reset 'normal'; [State]::SignatureFile=$file; [State]::SignatureCase=$case
        $desktop=[FixtureDesktop]::new(); $r=GetTrayProviderComparison $desktop 'same-walker'
        if (-not $r.ContainsKey('signature_checks') -or $r.signature_checks.Count -ne 2) { throw 'bounded_signature_checks_missing' }
        $diagnostics=@{provider_comparison=$r}; $code='exact_omr_tray_icon_not_exposed'
        $json=& $serialize
        $decoded=$json | ConvertFrom-Json -AsHashtable
        if ($decoded.error -cne $code) { throw 'signature_diagnostic_primary_error_changed' }
        $roundtrip=$decoded.diagnostics.provider_comparison
        for ($i=0; $i -lt 2; $i++) {
            $logical=@('client','provider')[$i]
            $expected=ExpectedSignatureCheck $logical $(if ($file -ceq $logical) { $case } else { 'valid' })
            $actual=$roundtrip.signature_checks[$i]
            if ((($actual.Keys | Sort-Object) -join ',') -cne (($expected.Keys | Sort-Object) -join ',')) { throw 'signature_diagnostic_shape_changed' }
            foreach ($key in $expected.Keys) {
                if (($actual[$key] | ConvertTo-Json -Compress) -cne ($expected[$key] | ConvertTo-Json -Compress)) {
                    throw "signature_diagnostic_$file`_$case`_$key"
                }
            }
        }
        $valid=$case -ceq 'valid'
        if ($r.status -cne $(if ($valid) { 'registered' } else { 'provenance-refused' }) -or [State]::Signatures -ne 2 -or
            [State]::Loads -ne [int]$valid -or [State]::Registrations -ne [int]$valid -or
            $snapshots -ne (2*[int]$valid) -or $desktop.Searches.Count -ne (2*[int]$valid) -or [State]::LegacyRegistrations) { throw "signature_effect_$file`_$case" }
        if ($r.ContainsKey('provenance') -ne $valid) { throw 'provenance_before_both_accepted' }
        if ($json -match 'secretcanary|privatecanary|Subject|SignerCertificate|/untrusted' -or $json.Contains($PSHOME)) { throw 'signature_private_data_leaked' }
        "PASS provenance: $file $case"
    }
}
Reset 'normal'; [State]::SignatureFile='both'; [State]::SignatureCase='read-error'
$r=GetTrayProviderComparison ([FixtureDesktop]::new()) 'same-walker'
if ($r.status -cne 'provenance-refused' -or [State]::Signatures -ne 2 -or [State]::Loads -or [State]::Registrations -or $snapshots -or
    $r.signature_checks.Count -ne 2 -or @($r.signature_checks | Where-Object { $_.predicate -cne 'signature-read-failed' }).Count) { throw 'both_signature_errors_not_diagnosed' }
'PASS provenance: both read errors retained without loading'
# Public DER from the real Windows probe. X509 extraction is real; Authenticode
# status and provider effects are simulated above, never revalidated on this host.
$fixture=Get-Content -LiteralPath (Join-Path $PSScriptRoot 'fixtures/windows-dotnet-signer-41217442331.json') -Raw | ConvertFrom-Json
$der=[Convert]::FromBase64String($fixture.certificate_public_der_base64)
$observed=[Security.Cryptography.X509Certificates.X509Certificate2]::new($der)
$hash=[Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($observed.RawData)).ToLowerInvariant()
if ($hash -cne '35e68cd82f647085ef7da13ce37929fa2d298fae6cb1d41c66a00709d00c8eae' -or
    $hash -cne $fixture.certificate_sha256 -or $observed.HasPrivateKey -or
    $observed.GetNameInfo([Security.Cryptography.X509Certificates.X509NameType]::SimpleName,$false) -cne '.NET' -or
    $observed.get_Subject() -cne 'CN=.NET, O=Microsoft Corporation, L=Redmond, S=Washington, C=US') { throw 'observed_public_x509_changed' }
'PASS observed-signer: real public DER hash/name/subject, no private key'
function NewSyntheticSigner([string]$subject) {
    $key=[Security.Cryptography.RSA]::Create(2048)
    try {
        $request=[Security.Cryptography.X509Certificates.CertificateRequest]::new(
            $subject,$key,[Security.Cryptography.HashAlgorithmName]::SHA256,[Security.Cryptography.RSASignaturePadding]::Pkcs1)
        $signed=$request.CreateSelfSigned([DateTimeOffset]::UtcNow.AddMinutes(-1),[DateTimeOffset]::UtcNow.AddMinutes(5))
        try { [Security.Cryptography.X509Certificates.X509Certificate2]::new($signed.RawData) }
        finally { $signed.Dispose() }
    } finally { $key.Dispose() }
}
$substitutes=@{
    'wrong-name'='CN=Other, O=Microsoft Corporation, C=US'
    'name-case'='CN=.net, O=Microsoft Corporation, C=US'
    'near-name'='CN=.NET Other, O=Microsoft Corporation, C=US'
    'wrong-org'='CN=.NET, O=Other Corporation, C=US'
    'near-org'='CN=.NET, O=Microsoft Corporation Other, C=US'
    'org-case'='CN=.NET, O=microsoft corporation, C=US'
}
$certificates=@{}
try {
    foreach ($case in $substitutes.Keys) { $certificates[$case]=NewSyntheticSigner $substitutes[$case] }
    foreach ($file in @('client','provider','both')) {
        foreach ($case in @('valid','NotTrusted','NotSigned','HashMismatch','no-signer','read-error',
            'wrong-name','name-case','near-name','wrong-org','near-org','org-case','ambiguous-provider')) {
            Reset 'normal'
            if ($case -eq 'ambiguous-provider') {
                $a=[FixtureAssembly]::new(); $a.Identity=[State]::Candidate; $a.Location=$script:providerPath
                [State]::Assemblies.Add($a); [State]::Assemblies.Add($a)
            }
            [State]::SignatureFile=$file; [State]::SignatureCase=$case
            [State]::ObservedCertificate=if ($certificates.ContainsKey($case)) { $certificates[$case] } else { $observed }
            $desktop=[FixtureDesktop]::new(); $r=GetTrayProviderComparison $desktop 'same-walker'
            $valid=$case -ceq 'valid'; $ambiguous=$case -ceq 'ambiguous-provider'
            $expected=if ($ambiguous) { 'loaded-provider-ambiguous' } elseif ($valid) { 'registered' } else { 'provenance-refused' }
            if ($r.status -cne $expected) { throw "observed_signer_$file`_$case`: $($r.status) != $expected" }
            if ([State]::Signatures -ne $(if ($ambiguous) { 0 } else { 2 }) -or
                [State]::Loads -ne [int]$valid -or [State]::Registrations -ne [int]$valid -or
                [State]::LegacyRegistrations -or $snapshots -ne (2*[int]$valid) -or
                $desktop.Searches.Count -ne (2*[int]$valid) -or $r.ContainsKey('provenance') -ne $valid) { throw 'observed_signer_effects_changed' }
            if (-not $ambiguous) {
                foreach ($check in $r.signature_checks) {
                    $targeted=$file -cin @($check.file,'both')
                    $predicate=if (-not $targeted -or $valid) { 'accepted' }
                        elseif ($case -in @('NotTrusted','NotSigned','HashMismatch')) { 'status' }
                        elseif ($case -eq 'no-signer') { 'signer' }
                        elseif ($case -eq 'read-error') { 'signature-read-failed' }
                        elseif ($case -in @('wrong-name','name-case','near-name')) { 'simple-name' }
                        else { 'organization' }
                    if ($check.predicate -cne $predicate) { throw "observed_signer_predicate_$file`_$case" }
                    if ($predicate -eq 'accepted' -and ($check.simple_name_matches -ne $true -or $check.organization_matches -ne $true)) { throw 'observed_signer_not_conjunctive' }
                }
            }
            $json=$r | ConvertTo-Json -Depth 8 -Compress
            if ($json -match 'secretcanary|privatecanary|SignerCertificate|CN=|35e68cd8' -or $json.Contains($PSHOME)) { throw 'observed_signer_diagnostic_leak' }
            "PASS observed-signer: $file $case"
        }
    }
} finally {
    $observed.Dispose()
    foreach ($cert in $certificates.Values) { $cert.Dispose() }
}
Reset 'normal'
1..10 | ForEach-Object { [State]::Assemblies.Add([State]::Client) }
$r=GetUIAAssemblyInventory
if ($r.status -cne 'limited' -or $r.assemblies.Count -ne 6) { throw 'provider_inventory_bound_failed' }
'PASS provider: loaded inventory bounded and unrelated assemblies excluded'
'PASS: synthetic provider comparison only; no installed Windows assembly or GUI qualified.'
