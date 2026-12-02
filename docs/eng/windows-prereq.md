# Windows prerequisites

What must be in place on a PC that runs the client for the first time, what is handled
automatically, and what a person has to do beforehand.

> Korean version: [`../kor/windows-prereq.md`](../kor/windows-prereq.md)

## 0. How to read this

**Every section has a check method and a pass condition.** If a section does not say what to look
at to pass, that section is unfinished.

Most are commands, but **some sections have no command.** Section 11 (LAN discovery) is not a state
to check but a workaround a person performs, so it records a procedure and a pass condition instead
of a command.

**Sections 1-7 block progress when they are not in place. Sections 8-13 are constraints you must
know.** The first group stops you when it fails. In the second group, if you do not recognise the
symptom you end up fixing the wrong place.

Each section header states its verification status.

| Mark | Meaning |
|------|---------|
| **Measured** | The check command was run on one Windows 11 24H2 machine and the pass condition is decided from that output |
| **Partly measured** | The command was run, but **the pass condition is not decided yet.** What is missing is stated |
| **Unverified** | Not run. The reason and what would verify it are stated |

Currently 8 sections are measured, 2 partly measured, 1 unverified, 2 human-checked (sections 10 and 13).

**No measurement dates are written in the body.** The raw records of the measurements are in
`commit_history/` and `field-test/`. This document holds only the current spec and the
pass criteria.

**A failed query and "absent" are distinguished.** Each kind of query is handled differently.

- Queries that gate progress (sections 3 and 8) return 0 only for `ObjectNotFound` and raise every
  other error
- Sections 2 and 7 keep the decision in scripts, and those scripts report the same distinction as
  an `unknown` verdict. `unknown` is not a pass
- Informational queries (the policy value and `Zone.Identifier` in section 13) use `-ErrorAction
  SilentlyContinue`, and state on the spot that absence is the normal case

> **Why.** Reading a permission failure as "absent" walks past leftovers.

**"Measured" means the command runs on this machine, not that it was confirmed with the demo
artefact.** Pass conditions that target our own adapter are checked by `scripts/adapter-check.ps1`
with the adapter on this machine. Each section states what was seen on the real thing.

**Output from one machine is a fact about that one machine.** Adapter names, metrics and ranges
differ per machine. What to compare is not the value itself but the pass criterion. Each
section states its criterion.

End-to-end verification on a freshly reset PC is not the completion condition of this
document. Among the automatic handling by the client, that
of sections 1, 2, 3, 4, 7, 8 and 9 is implemented. The Qt and VC++ runtime bundling of section 4 is done by
`scripts/package-gui.ps1`.

## 1. Administrator rights

**Status: measured**

Creating the Wintun adapter, assigning the IP and adding the route all require administrator
rights. **This is a Windows API premise, not something confirmed on this machine.** What was
measured here is only whether the shell is elevated.

Which of the three operations fails, and with which error, was not checked. The client does not rely
on that error shape; it checks the rights before creating the adapter and blocks there
([`architecture.md`](architecture.md) chapter 7 Adapter lifetime).

**Owner: person.** The client can elevate itself (UAC relaunch), but the user has to consent.

**Release builds put a manifest that requires administrator rights into the executable.** It is the CMake option `SANGTACHI_REQUIRE_ADMIN`.
Double-clicking it in Explorer brings up the UAC consent prompt, and launching it from a non-elevated shell makes Windows refuse to create the
process. That build needs an elevated shell even when launched with `--no-adapter`. Test builds do not include it. Tests launch from a
non-elevated shell with `--no-adapter`, and look at the startup failure of the criterion below. On this machine, launching that build from a
non-elevated shell was seen to be refused. The decision is [ADR 0030](decisions/0030-startup-input-and-console-screen.md).

**The GUI executable gets the same manifest.** If UAC consent is refused, Windows does not create the process. So no window appears and
there is no message at all. The decision is [ADR 0034](decisions/0034-decisions-before-phase-8.md).

```powershell
([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
  [Security.Principal.WindowsBuiltInRole]::Administrator)
```

The expected output is `True`. A PowerShell that was not started as administrator prints `False`.

**Pass criterion.** Proceed only on `True`. On `False` the client stops before creating the adapter
and reports what is needed. **Blocking before start is better than failing while creating the
adapter.** A mid-way failure leaves the leftovers of section 3.

**This requirement already exists.** The firewall rule registration later (section 2) does not
*newly* create the need for administrator rights. [ADR 0002](decisions/0002-no-rebinding-recovery.md)
listed "administrator rights become required" as a cost of option a, but adapter creation already
needs them. The marginal cost is "one more rule with rights we already have".

## 2. Firewall and network profile

**Status: measured.** The default inbound policy and the profile classification of existing
adapters were actually observed. Our newly created adapter being classified as `Public` was seen in
`scripts/adapter-check.ps1`. That a rule scoped to the adapter stays bound to the adapter after it is
deleted and recreated was also seen (Rules the client creates, below). That the client creates and
verifies the rules is checked by `scripts/adapter-check.ps1` in an elevated shell. That the rules
the client creates actually let the peer's ICMP echo requests and TCP 25565 through was seen in the two-device
measurement (the `ping` and file transfer of the [`roadmap.md`](roadmap.md) Phase 7 verification).

Windows Firewall is **inbound-block by default.** A newly created virtual adapter has no gateway,
so it is classified as an "unidentified network", and that gets the Public profile. Under Public,
ICMP echo requests and inbound TCP 25565 are blocked.

Tunnel UDP differs by direction.

- Replies to flows we sent first pass through stateful handling. This was confirmed by measurement
- **Unsolicited inbound does not pass.** In the same measurement all 6 cases were `blocked`. If
  that direction is needed, an inbound allow rule must exist

**Do not conclude that those 6 cases are due to the firewall.** The verdict is what
[`tools/nat-probe/unsolicited-firewall-test.ps1`](../../tools/nat-probe/unsolicited-firewall-test.ps1)
asked the Windows Filtering Platform, and no control run with the firewall off was made. Attributing
it to the firewall alone is confirmed when a peer exists and the inbound measurement is run.

**Do not read the two documents as describing the same phenomenon.**

- [`protocol.md`](protocol.md) 10.4 Endpoint Learning explains an observation of the same kind (UDP
  that differs only in source port does not arrive) as NAT port-restricted filtering
- The 6 cases here are a local policy query, while that one is a measurement across the network. A
  different path can have a different cause

**Owner: client + person.** The client creates and verifies the rules for our adapter (Rules the
client creates, below). Removing them is a person's job. The Minecraft (Java) exception has to be
checked by a person because of section 12.

### Checking the default policy

The decision lives in [`tools/winprereq/Test-FirewallPolicy.ps1`](../../tools/winprereq/Test-FirewallPolicy.ps1).
The cases are inside the script and run with `-SelfTest`. The case counts are in [`tools/winprereq/README.md`](../../tools/winprereq/README.md).

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File tools\winprereq\Test-FirewallPolicy.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File tools\winprereq\Test-FirewallPolicy.ps1 -InterfaceAlias '<adapter name>'
powershell -NoProfile -ExecutionPolicy Bypass -File tools\winprereq\Test-FirewallPolicy.ps1 -SelfTest
```

**Pass condition. The last line is `VERDICT: pass` and the exit code is 0.** `unknown` (code 2) is
not a pass but "cannot decide". Before Phase 6, when our adapter does not exist, `unknown` is normal
when `-InterfaceAlias` is given. If even one confirmed defect exists, the verdict is `fail` even
when undecidable items are present too.

The script looks at three things. **What it looks at is this section's job; how it counts is the
script's job.**

- Is the default inbound policy of all three profiles Block
- **Is it not `BlockInboundAlways`.** That mode ignores every inbound allow rule. Registering a
  rule then does nothing, so this section and option a of
  [ADR 0002](decisions/0002-no-rebinding-recovery.md) are neutralised wholesale
- **Is the profile firewall enabled.** Even with a Block policy, inbound is not blocked when the
  firewall is off. Then the cause of an observed "blocked" is not the firewall

Measured output from this machine.

```
Domain Profile Settings:
----------------------------------------------------------------------
Firewall Policy                       BlockInbound,AllowOutbound

Private Profile Settings:
----------------------------------------------------------------------
Firewall Policy                       BlockInbound,AllowOutbound

Public Profile Settings:
----------------------------------------------------------------------
Firewall Policy                       BlockInbound,AllowOutbound
Ok.
```

All three profiles were `Enabled: True`.

**Do not filter lines by English words.** The decision is made on values only.

> **Why.** The labels of `netsh` are translated according to the display language, so a filter like
> `Select-String 'Profile Settings|State'` catches nothing on a Korean-display Windows. The value
> `BlockInbound` is a keyword and is not translated.

> **Do not decide with `Get-NetFirewallProfile`.** On the same machine it shows this.
>
> ```
> Name                 : Public
> Enabled              : True
> DefaultInboundAction : NotConfigured
> ```
>
> `NotConfigured` does not mean "not set"; it means "use the built-in default", and that default
> is Block. So a check written as `DefaultInboundAction -eq 'Block'` is false on a healthy machine.
> This is exactly the trap of recurrence-prevention rule 3 (first check that a correct
> implementation passes). The script pins this counterexample as a case.

### Checking the profile classification

```powershell
Get-NetConnectionProfile | Select-Object InterfaceAlias, NetworkCategory, IPv4Connectivity
```

Measured output. The physical Wi-Fi is already `Public`, and another tunnel adapter (Tailscale) is
`Private`.

```
InterfaceAlias NetworkCategory IPv4Connectivity
-------------- --------------- ----------------
Wi-Fi                   Public         Internet
Tailscale              Private     LocalNetwork
```

**Pass criterion.** After our adapter exists, look at the `NetworkCategory` of its entry. If it is
`Public`, either change it to Private or register a `-Profile Any` rule that is independent of the
profile.

**Use a narrowly scoped rule instead of changing the profile.** Changing the profile opens *every*
Private rule attached to that adapter, so the exposure is large, and on an unidentified network it
can fail outright because of local security policy. A Wintun adapter without a gateway is exactly
that case.

**`-Profile Any` alone is not enough.** It means "matches under any profile", so it opens on the
physical network as well. **Narrow it to our adapter and the exact protocol and port.**

```powershell
New-NetFirewallRule -DisplayName 'sangtachi-tunnel-in' `
  -Direction Inbound -Action Allow -Profile Any `
  -InterfaceAlias '<adapter name>' -Protocol TCP -LocalPort 25565
```

Without `-InterfaceAlias` the same rule also applies to Wi-Fi. If ICMP must be opened, use
`-Protocol ICMPv4 -IcmpType 8` the same way. **Write the type too.** Without the type the rule
opens all ICMP, and the script judges it `wide` or `unknown`.

**Some machines cannot use `-InterfaceAlias`.** On such machines the measures in this section
cannot be followed as written. The script's `scope-param` line decides that.

**Create both rules and leave them enabled.** TCP 25565 and ICMP echo are each needed; opening
only one leaves the other not working.

- A disabled rule does not count as coverage. The script's `endpoint-coverage` line decides whether
  both are covered
- A wide rule, or a rule bound to the wrong adapter, does not count as coverage
- Whether the rule is properly narrowed is decided by the script's `-InterfaceAlias` mode

If you insist on changing the classification, this is the command, and **since it can fail, check
the result.**

```powershell
Set-NetConnectionProfile -InterfaceAlias '<adapter name>' -NetworkCategory Private
Get-NetConnectionProfile -InterfaceAlias '<adapter name>' | Select-Object NetworkCategory
```

### Rules the client creates

**Right after creating the adapter, the client checks the two rules below and creates them if they are
missing.** It does not remove them. The place is the startup stage of [`architecture.md`](architecture.md)
chapter 7 Adapter lifetime. A `--no-adapter` run skips it.

| Name | Group | What it opens |
|------|-------|---------------|
| `Sangtachi-TCP-25565-In` | `Sangtachi` | Inbound allow, TCP, local port 25565 |
| `Sangtachi-ICMPv4-Echo-In` | `Sangtachi` | Inbound allow, ICMPv4, echo request (type 8) |

Both rules have the same shape as the `New-NetFirewallRule` example above. The profile is `Any` and the
interface is our adapter alone. The host and the player use the same rules. One process can be both
through the lobby.

**Verify before use.** A rule that already existed and a rule just created go through the same
verification. For each rule, everything below is checked. The principle is whether it has the shape it
was created with.

| Check | What it stops |
|-------|---------------|
| Exactly one rule has that name | One of several rules with the same name being wide |
| The group is `Sangtachi` | A rule the removal command below does not catch |
| It is enabled | Counting a disabled rule as coverage |
| Direction is inbound and action is allow | A rule changed to block |
| The interface is our adapter alone | A rule on every adapter, or a rule bound to another adapter |
| Protocol, port and ICMP type match the table above | A port or type that is wider or different |
| Profile, address, program and service are `Any` | A rule with conditions that keep it from applying, or a rule different from the one created |

**It also checks that the firewall is not in `BlockInboundAlways` mode.** That mode ignores every allow
rule (Checking the default policy, above). Other block rules on the same port are not checked. A person
checks them, like the Java rules of section 12.

**Startup fails if verification fails, cannot be decided, or a rule cannot be created.** Cannot be
decided means a query failed (section 0). The `ERROR` line carries the name of the rule that did not
match and the check. That rule is removed by name (`Remove-NetFirewallRule -DisplayName '<name>'`), because
a rule whose group was changed is not caught by the group command below. The client does not fix or remove
an existing rule.

> **Why.** A matching name alone is not a reason to delete someone else's policy. Using a rule that looks
> different would mean trusting a widely open rule as ours.

**[`Initialize-FirewallRules.ps1`](../../tools/winprereq/Initialize-FirewallRules.ps1) next to the
executable makes the decision.** Like the subnet overlap check in section 7, it is called with Windows
PowerShell from `System32` and judged by the exit code. The case table lives inside the script and runs with
`-SelfTest`. The rule names have no spaces because a name is carried as a value of the `ERROR` line
([`architecture.md`](architecture.md) chapter 9 Log Output).

**A rule remembers its interface by GUID.** This was checked in an elevated shell by creating the rules
with the adapter up, ending the client, and starting it again. The procedure is
[`tools/winprereq/Probe-FirewallRuleBinding.ps1`](../../tools/winprereq/Probe-FirewallRuleBinding.ps1),
which prints output for a person to read without a verdict.

- The rule text in the registry had `IF={<adapter GUID>}`
- While the adapter was gone, the rule's `InterfaceAlias` showed the GUID string. When an adapter with
  the same GUID came back up, it returned to the name
- The rules neither disappeared nor got disabled

Our adapter's GUID is a constant (section 3), so a rule created once stays bound on the next run.

**This is the removal command.** Run it in an elevated PowerShell.

```powershell
Remove-NetFirewallRule -Group 'Sangtachi'
```

## 3. Cleaning up leftover adapters, addresses and routes

**Status: partly measured.** The query commands were run and a leftover adapter belonging to
someone else (OpenVPN TAP) was actually visible. `scripts/adapter-check.ps1` showed that after our
client is killed no adapter with its GUID remains, and that starting it again creates the adapter
again. **The path where an address stored against the same GUID remains was not observed.** Its
cleanup follows the paragraph after the table below and has not been seen on the real thing.

Some drivers end without deleting the adapter. The OpenVPN TAP adapter above was left that way.
Creating the same name again over such a leftover gives a duplicate-creation error.

**Owner: client.** At start-up, right after creating the adapter, it deletes the IPv4 addresses left
under its own GUID. If an adapter with that GUID already exists, it does not delete it and start-up
fails (table below). The order belongs to
[`architecture.md`](architecture.md) chapter 7 Adapter lifetime.

```powershell
Get-NetAdapter -IncludeHidden | Select-Object Name, InterfaceDescription, Status
```

A leftover is actually visible in the measured output. `이더넷 4` is an unused OpenVPN TAP adapter
left in the disconnected state.

```
Name                     InterfaceDescription                       Status
----                     --------------------                       ------
이더넷 4                 TAP-Win32 Adapter V9                       Disconnected
Wi-Fi                    Realtek 8852CE WiFi 6E PCI-E NIC           Up
Tailscale                Tailscale Tunnel                           Up
vEthernet (FSE HostVnic) Hyper-V Virtual Ethernet Container Adapter Up
```

**Pass criterion.** Do not delete by name. You could delete someone else's adapter with a
matching name.

**Ownership is decided by the recorded `InterfaceGuid` alone.** It is the same criterion as
section 7 Subnet overlap. Neither the name nor `InterfaceDescription` is evidence of ownership.
Someone else can use both of them identically.

> **Why.** Getting this wrong deletes someone else's adapter. It is more destructive than section 7
> excluding an adapter from its computation on the same criterion, so there is no reason to lower
> the bar here.

**The record is a constant in the client code.** The adapter name, the Wintun tunnel type and the
GUID live in `client/include/sangtachi/adapter.hpp`. Wintun takes the GUID at creation, so the client
is the side that knows the value. Being a constant, the record cannot be lost, and there is no
state file. The tunnel type is `Wintun`, so the adapter description becomes `Wintun Tunnel`. That is
because the own-adapter exclusion of section 7 only excludes an adapter whose description is Wintun.

| State | Action |
|-------|--------|
| No adapter has that GUID | Create it |
| An adapter has that GUID | Another process is using it. Wintun's creation fails and it is a startup failure. Do not delete it |
| An adapter has the same name but a different GUID | It is someone else's. Do not delete it |

**Even after a forced kill our adapter did not remain.** After killing the process, no adapter
with that GUID was in `Get-NetAdapter -IncludeHidden` (Wintun 0.14.1, this machine). What `wintun.h`
documents is only the deletion on `WintunCloseAdapter`, so this is an observation. What can remain is
an address stored against the same GUID, and the client deletes every IPv4 address of the adapter
right after creating it.

**Leftover addresses and routes are deleted on the same criterion.** Only what is attached to the
interface with that GUID is in scope. Deleting by range (`10.100.0.0/24`) alone touches someone
else's adapter that uses the same range.

**Look at all three.** Deleting the adapter alone removes the address and route with it, but there
is an intermediate state where the adapter is alive and only the address remains.

```powershell
function Invoke-NetQuerySafe([scriptblock]$Query) {
  try { return @(& $Query) }
  catch {
    $isNoMatch = ($_.CategoryInfo.Category -eq 'ObjectNotFound') -and
                 ($_.FullyQualifiedErrorId -like 'CmdletizationQuery_NotFound*')
    if ($isNoMatch) { return @() }
    throw
  }
}
@(Invoke-NetQuerySafe { Get-NetAdapter   -Name '<adapter name>'           -ErrorAction Stop }).Count
@(Invoke-NetQuerySafe { Get-NetIPAddress -InterfaceAlias '<adapter name>' -ErrorAction Stop }).Count
@(Invoke-NetQuerySafe { Get-NetRoute     -InterfaceAlias '<adapter name>' -ErrorAction Stop }).Count
```

**Pass criterion. All three must be `0` for a clean state.**

**Do not decide "absent" with `-ErrorAction SilentlyContinue`.** This is the same distinction as
`Get-RouteSafe` in section 8 Duplicate on-link route creation, with the three queries wrapped in
one wrapper.

> **Why.** A permission failure or a service fault produces the same empty output and reports clean
> without seeing the leftovers.

Measured confirmation. Running all three with a nonexistent name gave `0` for each, and a real
adapter gave `1`. The original errors were all `Category=ObjectNotFound`, and the IDs were
`CmdletizationQuery_NotFound_Name,Get-NetAdapter`,
`CmdletizationQuery_NotFound_InterfaceAlias,Get-NetIPAddress`,
`CmdletizationQuery_NotFound_InterfaceAlias,Get-NetRoute` respectively.

## 4. Distribution packaging

**Status: measured.** The Wintun subsection was run in the build and in
`scripts/adapter-check.ps1`. The Qt subsection was decided from the module list of a GUI process started from the
distribution.

Three runtimes ship with the distribution: Wintun, which opens the virtual adapter, Qt, which draws the GUI, and the VC++ runtime, which Qt and the executable use. OpenSSL is linked statically into the executable, so no extra file ships; its notice and the full Apache License 2.0 text are added to `NOTICE.txt` ([`architecture.md`](architecture.md) chapter 11 External Dependencies).

**The process must be able to write to the distribution folder.** The local record file is
created in a `records` folder next to the executable and the log file in a `logs` folder, and
failing to create them is a startup failure ([`architecture.md`](architecture.md) chapter 9 Local
Record File, Log Output). Placing it under
`Program Files` breaks this condition when run without administrator rights. On this machine,
`icacls "C:\Program Files"` gives `BUILTIN\Users` only `(RX)` and `(GR,GE)` on child items, with
no write permission.

### Wintun DLL and signature

**Status: measured.** The build runs the three criteria below on every configure
(`sangtachi_fetch_wintun` in `cmake/Wintun.cmake`). Changing the expected values one at a time was
seen to stop the configure. The run-time check ran at startup in `scripts/adapter-check.ps1`.

**The expected values live in [`cmake/Wintun.cmake`](../../cmake/Wintun.cmake).** They are the
version, the download URL, the zip hash, the DLL hash, and the `Subject`. This document does not copy
the values.

Wintun ships as a single DLL with the driver embedded in it. **The architecture must match**
(`bin/amd64/wintun.dll` for the x64 client). The build and the client do not run the PE header
procedure below separately. The DLL hash is bound to that very `bin/amd64/wintun.dll`, so a file of
another architecture is caught by criterion 3.

**Owner: build + client (check at run time).** The build runs the three criteria below on the
distribution it downloaded. At startup the client loads only the `wintun.dll` next to the
executable, and before loading it compares its SHA-256 with the expected value. A mismatch is a
startup failure. The signature is not checked again at run time. If the hash matches, it is the very
file the build judged.

```powershell
$sig = Get-AuthenticodeSignature .\wintun.dll
$sig.Status
$sig.SignerCertificate.Subject
Get-FileHash .\wintun.dll -Algorithm SHA256 | Select-Object -ExpandProperty Hash
```

**Pass criterion. All three must hold.**

1. `Status` is `Valid`. `NotSigned` or `HashMismatch` means the distribution is corrupted or the
   file is wrong
2. `Subject` must be the **expected publisher**. `Valid` means "someone trusted signed it", so
   swapping in a different signed DLL also passes. Compare the whole string against the expected
   value
3. The DLL hash must equal the expected value

**The published hash is the zip's.** The official site publishes only the SHA-256 of the release
zip. Comparing the DLL hash against that value means criterion 3 can never hold. So the expected DLL
hash is computed from `bin/amd64/wintun.dll` extracted from a zip whose hash matches the published
one. Upgrading the version follows the same order.

**The certificate validity period is not judged.** The signing certificate of 0.14.1, the version observed, has already
expired, but the signature carries a timestamp, so `Status` is `Valid`. Treating expiry as a failure
would reject a correct distribution.

Shape check. Running it against this machine's `kernel32.dll` gave `Status: Valid`,
`Subject: CN=Microsoft Windows, O=Microsoft Corporation, ...`, and with the expected publisher set
to `CN=WireGuard LLC` the comparison gave `False`. **That means a check that looks only at
`Status` would pass here.**

We downloaded the release zip of 0.14.1, the version observed, and ran the three criteria; all matched the expected values.
PowerShell 7's `Get-AuthenticodeSignature` and Windows PowerShell 5.1's
`X509Certificate.CreateFromSignedFile` produced the same `Subject` string.

**This confirms the origin of the DLL; it does not guarantee that the driver loads.** The
Authenticode signature is on the DLL file; the kernel driver must separately pass catalog signing
and the driver signing policy. Whether the driver loaded is confirmed by the result of adapter
creation. On failure the cause is recorded in `C:\Windows\INF\setupapi.dev.log`.

The architecture is read from the PE header.

```powershell
$fs = $null; $br = $null
try {
  $fs = [IO.File]::OpenRead('.\wintun.dll')
  $br = New-Object IO.BinaryReader($fs)
  if ($fs.Length -lt 0x40) { throw 'too small' }
  $fs.Position = 0x3C
  $pe = $br.ReadInt32()
  if ($pe -lt 0x40 -or $pe + 6 -gt $fs.Length) { throw "bad e_lfanew $pe" }
  $fs.Position = $pe
  if ($br.ReadUInt32() -ne 0x00004550) { throw 'no PE signature' }   # 'PE\0\0'
  '0x{0:X}' -f $br.ReadUInt16()
}
finally {
  if ($br) { $br.Close() }
  elseif ($fs) { $fs.Close() }
}
```

**Pass criterion.** It must be `0x8664`. `0x14C` is x86 and `0xAA64` is ARM64. **Anything else, or
a `throw`, is undecidable and not a pass.**

**Why the four signature bytes are checked first.** Trusting the value at `0x3C` and reading
straight on yields some two bytes even from a non-PE or truncated file, and those get used as the
verdict. If `0x8664` comes up by chance it is a false pass. The length checks and the `finally`
are of the same kind. Rule 7, "a procedure that decides writes its validation first", applies to
procedures inside documents too.

**When blocked.** A driver load failure shows up as the adapter creation API failing. At that point
it is indistinguishable from missing administrator rights (section 1), so the client must check the
two conditions **separately** and say which one is the cause.

### Qt runtime

**Status: measured.** The distribution was built, and the pass criterion below was decided from the module list of a GUI process started on this machine. It has
not been run on a PC without the Qt and VC++ runtimes installed.

**Premise.** The Qt runtime ships with the distribution. [`spec.md`](spec.md) FR-15 fixes what the
GUI does, and without the runtime none of it can come up.

**What is decided.** The decision is [ADR 0034](decisions/0034-decisions-before-phase-8.md).

| Item | Value |
|------|-----|
| Version | Qt 6.12.0 |
| Module | Qt Widgets |
| Linking | Dynamic. `windeployqt` gathers the Qt DLLs and plugins of the distribution |
| Licence | LGPLv3. The distribution includes Qt's `LICENSE` as `LICENSE-Qt.txt` and the notice as `NOTICE.txt` |
| Executable in the distribution | Only `sangtachi_gui.exe`. The console executable is not included |
| Not included | Qt components the window does not use: translations, software OpenGL, the D3D and DXC compilers, network, SVG, image formats, icon engines, and touch input plugins |
| VC++ runtime | The installer is not included; the DLLs are placed next to the executable. Only what the executables and DLLs in the distribution actually import is included |

**How to build it.** [`scripts/package-gui.ps1`](../../scripts/package-gui.ps1) does the release build (which embeds the server address, the server public key pin, the telemetry service address, and the administrator manifest) and
gathers the distribution in one go. At the end it runs a closure check. Every DLL imported by the executables and DLLs in the distribution must be in the distribution or
in Windows, and the VC++ runtime and Qt are not assumed to be in Windows. If even one is missing, it fails.

```powershell
pwsh -File scripts/package-gui.ps1 -Server <name or IPv4> -ServerPin sha256//<base64> -QtDir <Qt kit root> [-Telemetry <name or IPv4>]
```

`-ServerPin` is the pin from [`control_plane.md`](control_plane.md) 3.6 TLS. The GUI takes no arguments, so it is built in. `-QtDir` is the root of the MSVC 64-bit kit (the parent of the folder that holds `bin\windeployqt.exe`). Without `-Telemetry` the build has no default telemetry service address ([`architecture.md`](architecture.md) 3.5 Startup Inputs).

**The distribution.** This is the one built on this machine. 16 files, 30,155,983 bytes.

| Group | Files | Bytes |
|------|------|------:|
| Our files | `sangtachi_gui.exe`, `wintun.dll`, `Test-SubnetOverlap.ps1`, `Initialize-FirewallRules.ps1` | 1,008,561 |
| Qt | `Qt6Core.dll`, `Qt6Gui.dll`, `Qt6Widgets.dll`, `platforms\qwindows.dll`, `styles\qmodernwindowsstyle.dll` | 27,919,384 |
| VC++ runtime | `msvcp140.dll`, `msvcp140_1.dll`, `msvcp140_2.dll`, `vcruntime140.dll`, `vcruntime140_1.dll` | 1,182,880 |
| Notices | `LICENSE-Qt.txt`, `NOTICE.txt` | 45,158 |

**Pass criterion.** The GUI comes up from the distribution alone. The user is not asked to install Qt, the VC++ runtime, or a development environment. With the
window open from the distribution's `sangtachi_gui.exe`, decide from the modules that process loaded. It passes when every module loaded from outside the
distribution folder is a Windows component. A Windows component is a file whose signature is valid (`Valid`) and whose signer name (`CN`) is exactly
`Microsoft Windows`.

```powershell
$p = Get-Process sangtachi_gui
$dist = Split-Path $p.Path
$p.Modules | Where-Object { -not $_.FileName.StartsWith("$dist\") } | ForEach-Object {
    $s = Get-AuthenticodeSignature $_.FileName
    '{0} | {1} | {2}' -f $s.Status, $s.SignerCertificate.Subject, $_.FileName
}
```

The release build runs elevated, so run this in an administrator PowerShell. On every line the first field must be `Valid` and the second must start with
`CN=Microsoft Windows,`. If even one line does not, it fails. If the list is empty or the command errors, do not decide.

**Result.** Run with the distribution above. Of 100 modules, 12 came from the distribution folder, the same 12 executables and DLLs as the table above. The other
88 are all `Valid` and signed by `CN=Microsoft Windows`.

> **Why.** The Qt and VC++ runtimes are installed on this machine. It can still decide because it sees directly where each module was loaded from. If an
> installed runtime fills in a DLL missing from the distribution, that module comes from outside the distribution and its signer is not `Microsoft Windows`.
> On this machine `vcruntime140.dll` and `msvcp140.dll` installed in `System32` are signed by `CN=Microsoft Windows Software Compatibility Publisher`, and the
> Qt DLLs by `CN=The QT Company Oy`. It does not classify by path or file name. The VC++ redistributable installs into `System32`, and the names to filter
> cannot be listed completely. The closure check above reads only import tables, so it does not see DLLs loaded at run time such as the Qt platform and style
> plugins. The list is taken when the window is up and does not include modules loaded by later actions. The pass criterion ends at the window coming up, so
> that scope is enough.

**Owner: person (at build time).** What gets bundled is decided when the distribution is built. `windeployqt` gathers it.

## 5. Minecraft server bind address

**Status: partly measured.** A player connected to `10.100.0.1:25565` and entered the world
([`experiments.md`](experiments.md) 3.1 First Session). The check commands below were not run.

If `server-ip` in `server.properties` is set to **another interface's address**, connections
arriving at the virtual IP `10.100.0.1:25565` are refused. Left empty, it binds to all interfaces.

**Owner: person.** It is a configuration file on the server side.

Set this in `server.properties`.

```
server-ip=
server-port=25565
```

Check from the client PC after the server is up.

```powershell
Test-NetConnection -ComputerName 10.100.0.1 -Port 25565
```

**Pass criterion.** `TcpTestSucceeded : True` is required. On `False`, check in order.

1. Did the server process bind to that address — see "Bind check" below
2. Is the server PC firewall blocking inbound 25565 — section 2 Firewall and network profile
3. Is the tunnel carrying the packet — that is a tunnel layer problem, not this section

**Bind check.** Run the following on the server PC.

```powershell
Invoke-NetQuerySafe { Get-NetTCPConnection -LocalPort 25565 -State Listen } |
  Select-Object LocalAddress, LocalPort, OwningProcess
```

It is wrapped in `Invoke-NetQuerySafe` from section 3 to **separate a failed query from "absent"**
as section 0 requires. This query feeds a decision that gates progress, so producing empty output
with `-ErrorAction SilentlyContinue` would make "nothing is listening" and "the query failed" look
the same.

If `LocalAddress` is `0.0.0.0` or `10.100.0.1`, pass. If only a single other address is present,
the problem is this section. **Empty output means nothing is listening: the server did not come up
or it uses another port.** That is not a problem of this section.

**If only `::` is shown, the result is undecidable.** Whether the IPv6 wildcard also accepts IPv4
depends on the socket's dual-stack setting, and this query cannot tell. In that case the result of
the `Test-NetConnection 10.100.0.1 -Port 25565` above is the decision.

**Do not use `netstat -ano | findstr 25565`.** It also catches lines whose remote port is 25565,
and it does not distinguish listening from not listening.

## 6. Control plane EC2

**Status: measured.** Both decisions below were run against the deployed server. Inside the instance,
`ss -ltnp4 'sport = :8000'` showed `0.0.0.0:8000`, and `Test-NetConnection` on this development machine
showed `TcpTestSucceeded : True`. A person checked the security group's inbound TCP 8000 in the console.

Four things each block the connection.

| Item | Symptom |
|------|---------|
| The security group has no inbound rule | The connection times out. No response, not a refusal |
| The server bound to `127.0.0.1` | Works inside the instance and not from outside |
| The public IP changed on restart | Section 10 |
| The server key differs from the pin built into the client | The connection succeeds but every request is a transport error. The log's `control.transport` records the pin mismatch ([`control_plane.md`](control_plane.md) 3.6 TLS) |

**Owner: person.**

Check the bind address inside the instance. **The control plane is Linux EC2** ([`spec.md`](spec.md)).
Port 8000 comes from `CONTROL_PORT` in [`control_plane.md`](control_plane.md) 2.6 Constants. If
that value changes, the port in the commands below changes with it. The following are Linux
commands.

```bash
ss -ltnp 'sport = :8000'
```

**Decide with an IPv4-only query.**

```bash
ss -ltnp4 'sport = :8000'
```

**Pass criterion. `0.0.0.0:8000` or `*:8000` must appear.** If nothing appears, it is not
accepting over IPv4. `127.0.0.1:8000` is reachable only inside the instance.

**Do not treat a result showing only `[::]:8000` in the query above as a pass.** That is why the
IPv4-only query is the decision, and the final confirmation is the external connection below.

> **Why.** Under the Linux default (`net.ipv6.bindv6only=0`) a dual-stack socket also accepts IPv4,
> but that sysctl can be changed.

Check reachability from the client PC.

```powershell
Test-NetConnection -ComputerName <EC2 public address> -Port 8000
```

**Pass criterion.** `TcpTestSucceeded : True`. On a timeout, check the security group first.

## 7. Subnet overlap

**Status: measured.** The decision lives in [`tools/winprereq/Test-SubnetOverlap.ps1`](../../tools/winprereq/Test-SubnetOverlap.ps1)
and it was run on this machine. The cases are inside the script and run with `-SelfTest` (counts in `tools/winprereq/README.md`). With an
address and route up on our live adapter, `scripts/adapter-check.ps1` ran this script twice. Given
the GUID it excluded our adapter and gave `proceed`; without it, our own `/24` route gave `pick
another range`.

If `10.100.0.0/24` overlaps the real LAN, a Hyper-V virtual switch or another VPN, traffic goes to
the wrong interface, or conversely **we shadow someone else's range.** Check before creating the
adapter.

**Owner: client.** On a block condition it stops. See "When blocked" below.

**Windows picks routes by longest prefix match.** What we will create is a `/24` on-link route.
Overlapping routes are split into three classes by prefix length.

**This table is the source of the pass criterion.**

| Overlapping existing route | Longest-match result | Verdict |
|----------------------------|----------------------|---------|
| Length `> 24` (`10.100.0.5/32`) | **The existing one wins** | **Block** (`BLOCK-route`) |
| Length `= 24` (`10.100.0.0/24`) | Same length, so **the metric decides.** Creation itself may fail as a duplicate | **Block** (`BLOCK-route`) |
| Length `2~23` (`10.0.0.0/8`) | Our `/24` wins | **Block** (`BLOCK-shadow`). Our winning is the problem. It shadows the real hosts in that range |
| Length `0~1` (`0.0.0.0/0`, `0.0.0.0/1` of a full-tunnel VPN) | Our `/24` wins | **Normal.** `/0` exists on any ordinary internet-connected machine and `/1` comes from full-tunnel VPNs |

**The second row is a block, not a warning.** Our `/24` wins, so the tunnel works, but the user can
no longer reach the `10.100.0.x` hosts they used to reach. Working while cutting off someone
else's is not better than not working. `-AllowShadow` exists for the case where a person knows
that range is actually empty. The default is block.
**The client does not expose this override to users.** The check the client calls always uses the default,
and `-AllowShadow` is used only when a person runs the script directly ([ADR 0033](decisions/0033-allowshadow-is-not-exposed-to-users.md)).

**Do not decide by string comparison.** `DestinationPrefix -like '10.100.0.*'` **misses overlaps
whose string differs.** Confirmed values.

```
10.100.0.0/24    like-match=True
10.100.0.5/32    like-match=True
10.100.0.0/23    like-match=True
10.100.0.0/16    like-match=True
10.0.0.0/8       like-match=False   <- overlaps but is missed
0.0.0.0/1        like-match=False   <- overlaps but is missed
```

`10.0.0.0/8` covers our range, so it is `BLOCK-shadow`, yet the string match does not catch it. The
more fundamental problem is that **the string does not tell you the prefix length.** Separating the
three classes above needs the length, so parse and compare.

**Check method.**

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File tools\winprereq\Test-SubnetOverlap.ps1 -Target 10.100.0.0/24
powershell -NoProfile -ExecutionPolicy Bypass -File tools\winprereq\Test-SubnetOverlap.ps1 -SelfTest
```

**Pass condition. The last line is `VERDICT: proceed` and the exit code is 0.**

- `pick another range` (code 1) is a block. For the action see "When blocked" below
- **`unknown` (code 2) is not a pass.** It means a query or a parse failed. Remove the cause and
  run again. If a definite block is present as well, `pick another range` wins
- Changing the target range with `-Target` moves the decision with it. Addresses are also turned
  into `/32` and fed into the same overlap check, so it does not go quietly wrong on a `/23` or
  `/20` alternative range. **Only lengths 2~32 are accepted.** `/0` and `/1` are not virtual LAN
  ranges, and they would collide with the `catch-all` exemption below and hide same-length
  conflicts

**There is an order. Run the section 3 cleanup first, then this check.** If our adapter is alive
with the address or route of a previous run, it overlaps our own range and produces "change the
range" because of itself. That is why our own adapter is excluded from the computation.

**Name and driver description are not proof of ownership.** Anyone else can use both identically.
Reading someone else's Wintun adapter with our name as ours makes a real conflict slip through
quietly. The only ownership mark is `InterfaceGuid`.

**Contract the client must keep.**

- The GUID of our adapter is the constant of section 3
- Pass that value as `-OwnInterfaceGuid` when calling this check. `-OwnAlias` is not grounds for
  exclusion; it is only for checking once more that the name matches

Exclude only when exactly one adapter matches by GUID, its description is Wintun, and the name
matches too. If any one of those is off, **exclude nothing and write the reason in the output.** A
failed query goes the same way.

> **Why.** A false block is better than a false pass. It is the same rule as "do not delete someone
> else's adapter with a matching name" in section 3 Cleaning up leftover adapters, addresses and
> routes.

Measured output from this machine.

```
Verdict   Len Prefix    Interface
-------   --- ------    ---------
catch-all   0 0.0.0.0/0 Wi-Fi

BLOCK routes: 0
BLOCK addresses: 0
VERDICT: proceed
```

**The decision formula and its counterexamples are not kept in the document** (recurrence-prevention
rules 5, 6, 7). Rejecting prefix formats, `[int]''` becoming `0`, digit limits, IPv6 input,
comparing with the shorter mask, excluding our own adapter — all of it is in the script's case
table. A second copy of the table in the document gets fixed on one side only and drifts. The
previous version had actually drifted that way.

**When blocked, v1 stops.** It writes the overlapping route on one `ERROR` line and ends. The
user brings that interface down or changes that network's range and starts again.

**There is no alternative range. Stopping is the final v1 behaviour.** When the range changes both
sides must use the same value, so it must be a value the control plane hands out, but the
operations of [`control_plane.md`](control_plane.md) 4 Operations have no such field and 2.5
Virtual IP pool pins the range as a constant. If the client decides alone, the two sides use
different ranges. That is why "pick an alternative range" is not written as a measure. Why the
control plane does not carry the range, and the rejected alternatives, belong to
[ADR 0026](decisions/0026-decisions-before-phase-6.md).

**Limit.** If the overlapping side is an interface the user cannot bring down, such as a corporate
VPN, v1 cannot be used on that machine.

## 8. Duplicate on-link route creation

**Status: measured (automatic creation observed)**

When an address is assigned as `/24`, Windows **creates the on-link route automatically.** Adding
the same route explicitly afterwards gives an "already exists" error.

**Owner: client.**

In the measured route table, assigning one address produced three lines.

```
10.0.0.0    255.255.255.0   On-link   10.0.0.49   286     <- subnet on-link
10.0.0.49   255.255.255.255 On-link   10.0.0.49   286     <- host
10.0.0.255  255.255.255.255 On-link   10.0.0.49   286     <- broadcast
```

**Pass criterion.** After `New-NetIPAddress -PrefixLength 24`, do not create that subnet route
separately. If you must create it, check first.

```powershell
function Get-RouteSafe([string]$prefix) {
  try { return @(Get-NetRoute -DestinationPrefix $prefix -ErrorAction Stop) }
  catch {
    $isNoMatch = ($_.CategoryInfo.Category -eq 'ObjectNotFound') -and
                 ($_.FullyQualifiedErrorId -like 'CmdletizationQuery_NotFound*')
    if ($isNoMatch) { return @() }
    throw
  }
}
@(Get-RouteSafe '10.100.0.0/24').Count
```

**Decide by count.** Create on `0`, otherwise do not.

**Do not paper over it with `-ErrorAction SilentlyContinue`.** Return 0 only for absent, raise
everything else.

> **Why.** Then "absent" and "could not see it because of missing permission or a service fault"
> become the same result. Misreading it as absent and creating fails as a duplicate, and by then
> the cause is already gone.

Measured confirmation. A nonexistent prefix gave `0`, an existing prefix (`10.0.0.0/24`) gave `1`,
and the original error was
`Category=ObjectNotFound`, `FullyQualifiedErrorId=CmdletizationQuery_NotFound_DestinationPrefix,Get-NetRoute`.

**Do not swallow errors.** A duplicate error that may be ignored and a permission failure must be
handled differently. The leftover queries in section 3 Cleaning up leftover adapters, addresses and
routes need the same distinction.

> **Why.** The reason for not matching on shape is the same as `Get-TestRuleSafe` in
> `unsolicited-firewall-test.ps1`. That script ran into the same "no match" arriving in changing
> exception shapes first.

## 9. Address tentative state

**Status: measured**

Right after an address is assigned, duplicate address detection (DAD) has not finished and the
address is in the `Tentative` state. Binding or sending at that point fails intermittently.

**Owner: client.** Wait until it becomes `Preferred`.

```powershell
Get-NetIPAddress -AddressFamily IPv4 |
  Select-Object InterfaceAlias, IPAddress, AddressState
```

Measured output. Both states exist at the same time on the same machine.

```
InterfaceAlias  IPAddress       AddressState
--------------  ---------       ------------
이더넷 4        169.254.187.141 Tentative
Wi-Fi           10.0.0.49       Preferred
Tailscale       100.102.127.59  Preferred
```

**Pass criterion.** Move to the next step after the `AddressState` of our address becomes
`Preferred`. **Do not wait with a fixed delay.** `Start-Sleep 2` breaks on a slow machine and
wastes time on a fast one. Poll the state.

**There are four ways this ends. Waiting for `Preferred` alone hangs forever.**

| Observation | Action |
|-------------|--------|
| `Preferred` | Move to the next step |
| `Duplicate` or `Invalid` | **Stop as a failure.** DAD found a conflict, so waiting does not change it. Run the section 3 cleanup and end |
| The query result is empty or an error | The adapter is gone or the query failed. Stop on the same path. "A failed query and absent are distinguished" from section 0 applies here too |
| None of the above, and the limit is exceeded | Stop. **The limit is 10 seconds.** DAD normally finishes within a second, and exceeding it means the stack is not responding |

Run the section 3 cleanup on every path that stops. Otherwise the adapter, address and route are
left behind.

**Alternative.** DAD has little meaning on a point-to-point tunnel adapter. Turning it off removes
the `Tentative` phase.

```powershell
Set-NetIPInterface -InterfaceAlias '<adapter name>' -AddressFamily IPv4 -DadTransmits 0
```

This value applies **to that interface only.** If you turn it off, leave a code comment saying why.

## 10. EC2 public IP change

**Status: human-checked (console).** An Elastic IP was attached to the instance. The `describe-addresses` decision
command below has not been run yet. This project does not use a DNS name and gives the client an IPv4 literal.
So the DNS decision below is skipped.

An auto-assigned public IPv4 changes when the instance is stopped and started. Hard-coding the
address in the client breaks the demo on the day. **An attached Elastic IP does not change.** That
is the measure below.

**Owner: person.** Attach an Elastic IP. In an operation that uses a DNS name, point that name at
the Elastic IP and give the client the name ([`control_plane.md`](control_plane.md) 3.2 Address). In that
case it is not one of the two, but both. If only DNS is used and the address behind it changes, a client that is already running keeps going to the
old address, because the client resolves once at startup ([`concurrency.md`](concurrency.md)
chapter 8 The `[control]` Thread).

```bash
aws ec2 describe-addresses \
  --filters "Name=instance-id,Values=<demo instance ID>" \
  --query 'length(Addresses)'
```

**Pass criterion. The output must be `1`.** `0` means no Elastic IP is attached and the address
changes on every restart. If 2 or more, a person checks what is attached.

**In an operation that uses a DNS name, check the DNS side too. It is both, so there are two decisions.** Call the Elastic IP obtained
above `<EIP>`, and the name given to the client `<name>`.

```powershell
(Resolve-DnsName -Name '<name>' -Type A).IPAddress
```

**Pass criterion. The output must be `<EIP>` and nothing else.** A different address, or an empty
result, means the A record does not point at that Elastic IP. If several appear, the client uses
only the first IPv4 (`control_plane.md` 3.2 Address), so it comes to depend on which one arrives
first. Reduce it to one.

**Skip this half when the client is given an IPv4 literal in operation.** `--server` accepts both a
name and a literal (`control_plane.md` 3.2 Address). An Elastic IP is still needed then. When the
literal changes, a person has to tell the others again before the demo.

If you need the list, look with the same filter.

```bash
aws ec2 describe-addresses \
  --filters "Name=instance-id,Values=<demo instance ID>" \
  --query 'Addresses[].{ip:PublicIp,assoc:InstanceId,alloc:AllocationId}'
```

**Do not query the whole account.** Counting without the filter lets **another project's Elastic
IP make the check pass.** Several EIPs in one account is common, and the fact that one of them is
attached says nothing about our instance.

**Cost.** A public IPv4 address is charged per hour even while attached to an instance. The old
rule of charging only while unattached no longer applies. When the demo is over, delete the
instance and release the Elastic IP too.

**Pricing changes, so check the current pricing page before use.**

## 11. Minecraft LAN discovery does not work

**Status: unverified (literature basis).** There is no record of checking whether the other side's server shows in the "LAN game" list.

"Open to LAN" in Minecraft Java Edition advertises by multicast. The widely quoted value is
`224.0.2.60:4445`, but **it was not confirmed directly and may differ by edition and version.**

**The conclusion does not depend on that value.** Our tunnel is unicast point-to-point and carries
no multicast at all. Whatever the address, the peer's server does not appear in the "LAN games"
list.

**Owner: person.** The workaround is entering the address directly.

On the multiplayer screen, enter `10.100.0.1:25565` under `Direct Connection`.

**Pass criterion.** Connecting is normal. **Not appearing in the list is not a defect.** Treating
it as a defect and trying to fix the tunnel becomes out-of-scope work.

**Write this limitation into the demo script.** Saying it up front is better than explaining "why
does it not show up in the list" on the spot during the review.

## 12. Java path-based firewall exception

**Status: measured (rule existence confirmed)**

The firewall exception for the Minecraft server is registered by the **path** of `javaw.exe`.
Updating Java changes the version part of the path (`jdk-21.0.1` → `jdk-21.0.2`) and the exception
becomes void. The rule remains but does not work, so it is hard to notice.

**Owner: person.**

```powershell
Get-NetFirewallApplicationFilter | Where-Object { $_.Program -match 'java' } |
  Select-Object Program, @{n='Rule';e={($_ | Get-NetFirewallRule).DisplayName}}
```

This machine had **2** rules pointing at java.

**Pass criterion.** Each `Program` path shown must be **a file that actually exists.**

```powershell
Get-NetFirewallApplicationFilter | Where-Object { $_.Program -match 'java' } |
  ForEach-Object {
    $path = [Environment]::ExpandEnvironmentVariables($_.Program)
    '{0,-5} {1}' -f (Test-Path $path), $path
  }
```

```
True  C:\users\...\java-runtime-epsilon\windows-x64\java-runtime-epsilon\bin\javaw.exe
```

Any line whose first column is `False` is a dead rule. Register it again with the new path.

**Expand environment variables first.** A rule's `Program` may be of the form
`%ProgramFiles%\...`, and feeding it to `Test-Path` as-is **makes a perfectly good rule show
`False`.** On this machine `%ProgramFiles%\Common Files` was `False` before expansion and `True`
after.

**Do not print as a table.** Printing `Program` and `Exists` together with `Format-Table -AutoSize`
**truncates the verdict column** because the paths are long. On this machine the `Exists` column
actually disappeared. A verdict command that does not show the verdict is useless.

## 13. SmartScreen and Defender

**Status: human-checked (owner report).** The policy value was checked on this machine. The pass
condition (runs without a warning on the demo PC) was checked by the owner. When `sangtachi_gui.exe` of
the GUI distribution was run on the friend's PC and the demo PCs, no SmartScreen warning appeared. The
output of the commands below was not kept.

SmartScreen is **reputation-based.** It does not block unconditionally for lack of a signature; it
shows "Windows protected your PC" for an executable with no reputation. Files downloaded from the
internet carry the Mark of the Web and are treated more strictly.

**Our build artefact is at risk of being caught here.** It is unsigned. Whether it has built reputation was not checked. That no
warning appeared on the PCs above is a fact about those PCs and that delivery method. A locally built
file usually does not carry MOTW, so whether a warning actually appears depends on how the binary was
brought onto the demo PC.

**Owner: person.**

```powershell
(Get-ItemProperty 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\System' -Name EnableSmartScreen `
  -ErrorAction SilentlyContinue).EnableSmartScreen
```

This machine printed `1`.

**No output only means "there is no Group Policy override".** The effective behaviour is also set
by the Windows Security app or per-user settings, so do not conclude from this query alone. The
valid decision is to actually run that binary on the demo PC.

**First confirm what you are running.** The two methods below **turn off Windows' protection
against unsigned executables.** Turning it off without checking the origin creates exactly the
situation SmartScreen was trying to block.

```powershell
Get-FileHash .\sangtachi_gui.exe -Algorithm SHA256
```

**Pass condition.** This value **must equal the hash of the artefact I built.** Compare it with the
value obtained by the same command on the build machine. If they differ, do not run it. If the
demo PC is the build machine, this step is unnecessary.

**Bypass after confirming. There are two methods. First, remove the Mark of the Web from the
downloaded file.**

```powershell
Unblock-File -LiteralPath .\sangtachi_gui.exe
Get-Item -LiteralPath .\sangtachi_gui.exe -Stream Zone.Identifier -ErrorAction SilentlyContinue
```

If the second command prints nothing, **that file** has no MOTW. Alternate data streams are an
NTFS feature, so files on FAT32 or exFAT media never have one in the first place. In that case no
output means "this file system does not have it", not "it was removed".

**Second, move it by USB or build locally.** A file that arrived by those routes usually does not
carry MOTW. **It is not a guarantee.** Whichever route it came by, confirm with the
`Zone.Identifier` query above.

- NTFS-formatted media can carry alternate data streams intact
- Extracting a downloaded archive with the default Windows Explorer can attach MOTW to the
  contents. It depends on the archive tool and the Windows version

**Pass criterion.** If the executable starts without a warning on the demo PC, pass.

**No code signing.** Certificate cost and issuance time do not fit the semester schedule. Instead,
**run it once in advance** on the demo PC.

**"Blocked only once" applies to that file only.** After allowing it, the same file on the same
demo PC does not ask again. Any one of the four below makes it ask again.

- Rebuilding the binary
- Moving it to another path
- Running it under a different account
- Downloading it again

If the binary was changed right before the demo, run it once more with that file.

## 14. Automatic and manual

| # | Item | Who | When |
|---|------|-----|------|
| 1 | Administrator rights. Release builds have the manifest ask for UAC consent | person | every run |
| 2 | Firewall rules (the client creates and verifies, a person removes) | client + person | right after adapter creation |
| 3 | Leftover address cleanup | client | at start-up, right after creating the adapter. The GUI does it after showing the window |
| 4 | Bundling the Wintun, Qt, and VC++ runtimes. Checking the Wintun signature | build + client (check at run time) | when making the distribution and at run time |
| 5 | `server.properties` | person | when first setting up the server |
| 6 | EC2 security group and bind address | person | when setting up the instance |
| 7 | Subnet overlap check | client | before creating the adapter |
| 8 | Avoiding duplicate on-link routes | client | right after address assignment |
| 9 | Waiting for `Preferred` | client | right after address assignment |
| 10 | Elastic IP | person | when setting up the instance |
| 11 | Notice that LAN discovery does not work | person | in the demo script |
| 12 | Java path exception | person | after updating Java |
| 13 | SmartScreen bypass | person | first run on the demo PC |

**The Qt and VC++ runtime bundling of item 4 is done by `scripts/package-gui.ps1`.** Whether the bundling is
right is decided by the pass criterion of section 4 Qt runtime. The "Who" of each row copies the `Owner:` line of that
section.

## 15. Usability limits

The claim in [`spec.md`](spec.md) is "without manual port forwarding", and **that claim stands.**
No item in the table above requires router configuration.

**But the configuration burden did not disappear; its kind changed.** Instead it needs
administrator rights, driver loading, firewall rules and a server configuration file. Whether that
is easier than port forwarding needs a separate argument, and this document does not make it.
The final report treats it honestly.

To make the comparison explicit.

| | Port forwarding approach | This project |
|---|---|---|
| Router configuration | Required. The screen differs per model and it is impossible under CGNAT | None |
| Administrator rights | Not required | **Required** |
| Driver | Not required | **Required** (Wintun) |
| Firewall | 1 exception for the server port | Server port exception (the client creates it on our adapter) + checking the Java rules (section 12) |
| Burden on both sides | Server side only | **Both sides** |

**Neither side is unilaterally easier.** Only in environments where the router cannot be touched
(CGNAT, dormitories, a router owned by parents) does this approach become the only option. That
condition is written as a premise of the report.
