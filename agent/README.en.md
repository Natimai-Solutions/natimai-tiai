# Tia'i — Agent (Windows)

*Version française : [README.md](README.md)*

Lightweight Windows service, deployed by GPO, that polls the server,
reports the computer's Defender state, its registered antivirus (third-party
included), the open user session, its IP address and its **Windows Update**
state, and runs the commands requested from the console: Defender scan /
signature update, Windows update search and installation, restart, and a closed
catalogue of Windows maintenance and diagnostic commands.

## Layout

```
main.go                    CLI commands (run / init-config / install / repair / uninstall / start / stop / status / version)
internal/
  config/    ProgramData config (config.yaml) + registry override (HKLM\SOFTWARE\Tiai); DPAPI-encrypted token (token.dat); computer location; proxy
  dpapi/     DPAPI wrapper (CryptProtectData, machine scope); passthrough outside Windows
  identity/  identity resolution (SMBIOS UUID via WMI / fallback to agent UUID) + fingerprint (registry MachineGuid, TPM EK best-effort)
  sysinfo/   hostname / AD domain / OS version
  api/       HTTP client (enroll / heartbeat / result)
  collector/ Defender: state + threats via WMI (ROOT\Microsoft\Windows\Defender); scans + updates via PowerShell
             registered antivirus (third-party included) via WMI (root\SecurityCenter2), read-only
             open user session via the WTS API (wtsapi32)
             main IP address via GetAdaptersAddresses (iphlpapi)
             maintenance/diagnostics: closed catalogue of System32 tools (maintenance*.go)
             Windows Update: WUA COM API driven from PowerShell, JSON output (wu*.go)
             restart: shutdown.exe /r /t 60 (system*.go)
             Wake-on-LAN relay: magic packet broadcast on the computer's subnets (wol.go)
  queue/     durable local queue (undelivered command results) + back-off
  logging/   file log (agent.log, simple rotation) + INFO/DEBUG level
  service/   Windows service (golang.org/x/sys/windows/svc); install/repair also restrict the ACLs (via acl/)
  acl/       SYSTEM + Administrators DACL on HKLM\SOFTWARE\Tiai and %ProgramData%\Tiai (same SDDL as MSI/GPO)
  winpath/   absolute paths of system binaries (System32, powershell.exe) — never the PATH
  agent/     polling loop + command execution
  msg/       the agent's own messages: code + parameters for the console, French text alongside
  models/    transport-layer types
```

## Defender access (plan §2.6)

- **Reading** (state, threats) via **WMI** — no process spawned per cycle:
  `MSFT_MpComputerStatus`, `MSFT_MpThreatDetection` + `MSFT_MpThreat` (joined on `ThreatID`).
- **Actions** (scans, signature updates) via **PowerShell**: `Start-MpScan`, `Update-MpSignature` —
  `powershell.exe` launched by its absolute path
  (`%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe`), never through the `PATH`.
- `AMRunningMode` is reported with the state: it is what tells "Defender
  off" apart from "Defender **passive** because a third-party antivirus has taken over"
  (`Normal` / `Passive` / `SxS Passive Mode` / `EDR Block Mode`; empty before
  Windows 10 1903, where the property does not exist).

### Defender command time limits

The command worker is **sequential**: a scan that never returned (Defender
engine stuck on a failed definition update, PowerShell host hung on a WMI
provider) froze every following command on the computer — a `reboot`
included — for the lifetime of the service. Each Defender command therefore
has a maximum duration, like the maintenance catalogue:

| Type | Max duration | `running` | Why |
|---|---|---|---|
| `quick_scan` | 1 h | — | a few minutes normally: beyond that, the scan is stuck, not slow |
| `full_scan` | `defender_full_scan_timeout_seconds`, **8 h** by default | yes | reads every file on every fixed disk, throttled by Defender to keep the computer usable: minutes on a small SSD, hours on a large spinning disk. A working day covers the low end of that range while still freeing the worker the same day |
| `update_signatures` | 30 min | — | one definition download (full package at worst), same budget as a WU search |

As with `wu_install_timeout_seconds`, only the budget that depends on the
fleet — size and type of the disks — is configurable (YAML or registry value
`DefenderFullScanTimeoutSeconds`); the other two are hang detectors.
`full_scan` now posts the intermediate `running` status: the console used to
show "Delivered" for the whole duration of the scan.

When the limit is reached, PowerShell is killed and the command fails with a
message that names the budget and what to do ("time limit exceeded: the
Defender full scan did not finish within 8 h. … raise
defender_full_scan_timeout_seconds …"). Killing the client **frees the worker
without necessarily stopping the scan**, which runs inside the Defender service
and may run to completion: the message asks to check the date of the last scan
before running it again, since a scan started on top of a running scan only
gets "a scan is already running". A service stop, on the other hand, is
reported as an interruption, not as a timeout.

## Remote maintenance commands

Beyond Defender, the agent runs a **closed catalogue** of Windows maintenance
and diagnostic commands (see `plan-commandes-distantes.md`).

**The catalogue *is* the security model.** The server only sends a **type
identifier** — `{id, type}`, protocol unchanged: **no argument crosses the
network**. The executable and its fixed arguments live in the
[`maintenanceCatalogue`](internal/collector/maintenance.go) table, inside the
agent binary. A compromised server can therefore only trigger one of these
eleven actions, never arbitrary code. **Excluded on principle**, and not to be
reintroduced piecemeal: any free-form script runner, and any modification of
the registry, files, firewall or accounts.

**A single, bounded exception**: the relayed wake (`wake_on_lan`, see
"Wake-on-LAN relay" below) carries the MAC address of the computer to wake — a
`target_mac` field on the command. The agent parses it as an EUI-48 address
and nothing else (six bytes or rejection), **never** takes the destination
from the server (broadcast on its own subnets, UDP/9) and makes nothing out of
it but a magic packet. The worst a compromised server can get is waking
machines on the relay's segment, which is the feature itself.

| Type | Command | Family | Max duration | `running` |
|---|---|---|---|---|
| `gpo_update` | `gpupdate /target:computer /force` | Maintenance | 5 min | — |
| `flush_dns` | `ipconfig /flushdns` | Maintenance | 5 min | — |
| `time_resync` | `w32tm /resync` | Maintenance | 5 min | — |
| `cert_pulse` | `certutil -pulse` | Maintenance | 5 min | — |
| `spooler_reset` | stop spooler → purge the queue → restart (native Go) | Maintenance | 5 min | — |
| `sfc_scan` | `sfc /scannow` | Integrity | 30 min | yes |
| `dism_restore_health` | `dism /online /cleanup-image /restorehealth` | Integrity | 2 h | yes |
| `dism_component_cleanup` | `dism /online /cleanup-image /startcomponentcleanup` | Disk | 1 h | yes |
| `chkdsk_scan` | `chkdsk /scan` | Disk | 1 h | yes |
| `gpo_report` | `gpresult /r /scope:computer` | **Diagnostics** | 5 min | — |
| `net_config` | `ipconfig /all` | **Diagnostics** | 5 min | — |

To these are added the four Phase 2 commands, described in detail below:

| Type | Effect | Family | Max duration | `running` |
|---|---|---|---|---|
| `wu_scan` | immediate WU search + refreshes the reported state | Windows Update | 30 min | — |
| `wu_install` | installs **software** updates (drivers excluded) | Windows Update | 2 h (configurable) | yes |
| `wu_install_full` | installs updates **and drivers** | Windows Update | 2 h (configurable) | yes |
| `wu_reset` | stop the 4 WU services → rename `SoftwareDistribution` and `catroot2` → restart (native Go) | Windows Update | 10 min | yes |
| `reboot` | `shutdown /r /t 60` with a message to the user | Power | 1 min | — |
| `shutdown` | `shutdown /s /t 60` with a message to the user | Power | 1 min | — |

Scope notes:

- `gpupdate` runs with `/target:computer`: the agent is `LocalSystem`, there is
  no user hive to refresh — the console label says so.
- `chkdsk /scan` is the **online** scan: it reports without repairing, so
  without tying up the computer. Repair (`/spotfix`) is outside the catalogue.
- `spooler_reset` goes through the **service control manager** rather than
  `net stop spooler`: the API gives the service's real state instead of a
  localised sentence, and makes it possible to **wait** for the actual stop
  before deleting the files — otherwise the purge races a service that has not
  yet released its handles. Only `.spl` and `.shd` files are deleted; the
  service is restarted even if the purge failed.
- `wu_reset` is Microsoft's "Reset Windows Update components" procedure,
  written natively for the same reasons as `spooler_reset`: the service control
  manager gives the real state and makes it possible to **wait** for the actual
  stop before renaming — a folder still in use cannot be renamed. Three
  ordering rules carry the safety of the whole: the renames only happen once
  **all** services are stopped; a service that could not be stopped
  **cancels** the renames rather than letting them fail one by one; the
  services are restarted whatever happens in between. Only the services the
  command actually stopped are restarted — `wuauserv` and `msiserver` start on
  demand, and a service disabled by GPO must stay disabled. A `.old` left by a
  previous run is deleted before renaming: the article's `ren` fails on the
  second run, whereas replaying the procedure on a stubborn computer is the
  normal case.
- Left out of `wu_reset`, although they appear in older or third-party
  variants of the same recipe: re-registering the WU DLLs with `regsvr32` (no
  effect since Windows 8), `netsh winsock reset` and rewriting security
  descriptors with `sc sdset`. None is needed on a supported version, and each
  is harder to undo than everything the command does put together.
- `netsh winsock reset` stays out: it requires a restart afterwards. The
  `reboot` command now exists, but it is triggered **separately and
  explicitly** — chaining one onto the other would amount to restarting a
  computer without anyone having asked for it.

### Power rationing (`reboot`, `shutdown`)

`reboot` and `shutdown` are the only two commands whose effect outlives the
process that runs them, and the only ones that can cost a user their work. The
console asks for confirmation and the server refuses to queue a second one
until the first has finished — but neither runs on the computer concerned. The
agent therefore decides for itself
([`internal/agent/power.go`](internal/agent/power.go)), where neither a console
mistake, nor a duplicated queue, nor a compromised server can reach. Same
reasoning as the closed catalogue: the agent decides what it actually does.

**A single guard for both**, not one per command: what is rationed is the
computer going down. A computer that has just restarted should no more be shut
down than restarted again. `shutdown` makes the case even clearer than `reboot`
ever did: the server can now wake a computer by Wake-on-LAN, so a `shutdown`
left in the queue would meet the machine it has just woken and switch it off
straight away, in a loop and with no witness.

Two rules, and a refusal is reported as a **failure** with its reason — never
a silent success:

- **At least 10 minutes between two power operations.** Measured on the
  computer's *uptime* (`GetTickCount64`) as well as in the process's memory: an
  agent that only remembered its own restarts would forget each of them exactly
  when it matters, since the restart takes the process with it. A queue that
  kept offering a `reboot` would otherwise loop the computer indefinitely, each
  boot erasing the trace of the previous one. A failed uptime read does not
  block: this is a rationing rule, not a security boundary.
- **A scheduled shutdown or restart blocks the rest of the catalogue** for
  5 min. The worker runs commands one at a time, so a long command queued
  *after* a `reboot` cannot start before it — but a `reboot` queued *before* it
  returns within a few milliseconds, and the machine then goes down sixty
  seconds after the start of a `dism` busy rewriting the component store. The
  ordering protects in one direction only; this rule protects the other.
  Bounded to 5 min because an operation can be cancelled (`shutdown /a`): past
  that delay the agent resumes normal operation. The refusal reason names the
  pending operation — "a shutdown of this computer is already scheduled" —
  rather than a command type.

`/s` and neither `/p` nor `/f`: a shutdown that skips the notification, or that
force-closes applications without asking them, is exactly what the 60 s delay
exists to prevent. The computer powers off in both cases; the only difference
is the chance the user gets to save their work. No `/hybrid` either: a computer
shut down with Windows fast startup leaves its network card in a state where
Wake-on-LAN is unreliable, and the console would then offer a wake that works
on some computers and not on others.

> **Waking (`wake_on_lan`) does not go through the agent** and is not part of
> this catalogue: the target computer is off. The server sends the magic
> packet — see `backend/app/features/wol/`. What the agent contributes is the
> MAC address (§ "IP & MAC address").

**Absolute paths, never the `PATH`.** Each executable is resolved as
`%SystemRoot%\System32\<exe>`. The agent runs as `LocalSystem`: a writable
directory placed before System32 in the `PATH` would otherwise turn each of
these commands into SYSTEM code execution. The rule applies to **everything**
the agent launches, PowerShell included (Defender scans, Windows Update, TPM
reading): resolution is centralised in
[`internal/winpath`](internal/winpath/winpath.go), and no call may hand a bare
name such as `"powershell"` back to `exec`.

**Encoding: there isn't one, there are four.** This is the trap of this piece
of work, and it is measured, not assumed (French Windows 11, output captured
through a pipe):

| Tool | Writes in | How it is handled |
|---|---|---|
| `ipconfig`, `w32tm`, `gpupdate`, `chkdsk` | **OEM** code page (CP850) | `MultiByteToWideChar(CP_OEMCP)` conversion — the default |
| `certutil` | **ANSI** code page (CP1252) | declared `encANSI` in the catalogue |
| `gpresult`, `dism` | **UTF-8** | detected automatically: UTF-8 identifies itself |
| `sfc` | **UTF-16LE** interleaved with nulls | declared `encUTF16LE`, *and checked* on the bytes |

It is **not** the console code page: on the same machine,
`GetConsoleOutputCP()` answered 65001 while `ipconfig` was emitting CP850.
What matters is that the output is redirected, not what the terminal is set
to — and as a service, there is no terminal at all. Without this handling, an
`ipconfig /all` reports "Carte r�seau" and an `sfc` reports gibberish.

**Output.** Carriage returns are replayed the way a console would (everything
before the last `\r` of a line has been overwritten): the hundreds of progress
lines from `dism` and `sfc` thus shrink to their last frame, without depending
on any language or format. The result is truncated to **64 KiB** before
sending (the server caps it again on receipt).

**Intermediate status.** The four long commands post `{status: "running"}`
before starting: without it, the console would show "Delivered" for twenty
minutes of `sfc`. It is a progress hint, not a result — sending is
*best-effort*, never queued, and the server rejects a `running` that arrives
after a verdict.

**Exit codes.** Translated only when the meaning is documented (`dism` 3010 =
success with restart required, `0x800f081f` = repair source unreachable →
message pointing to WU/WSUS; `w32tm` + `0x80070426` = W32Time service stopped;
known `chkdsk` codes). The rest is reported raw rather than guessed, but in
hexadecimal when it is an HRESULT: `0x80070005` is recognizable, `2147942405`
says nothing.

The command worker remains **sequential**: a long command delays the following
ones on the same computer. This behaviour is deliberate, and made visible by
`running`.

## Windows Update

The agent reports what each computer has **pending** — applicable updates not
yet installed, restart required, dates of the last successful search and
installation — and can **install them remotely** from the console (see
`plan-phase2-windows-update.md`).

**WUA COM API, not PSWindowsUpdate.** Everything goes through
`Microsoft.Update.Session`, driven from PowerShell and read as JSON on the Go
side. The PSWindowsUpdate module would have been shorter to write but is
**not** shipped with Windows: an agent deployed by GPO can neither assume it is
present on a computer, nor start installing it. WUA is *in-box* on every
supported version.

**The computer's update source is respected.** The search queries whatever the
computer is configured to query: the **WSUS** server enforced by GPO if there
is one, Windows Update otherwise. Nothing forces Microsoft Update — that would
mean distributing patches the administrator has not approved.

### Slow cycle, never in the heartbeat

A WU search takes **minutes** (13 s on an up-to-date computer, much longer on
a computer a year behind). It therefore has its own pace:

| | Value | Why |
|---|---|---|
| First collection | ~2 min after startup | not to weigh on boot while a user is waiting for their session |
| Cycle | `wu_collect_interval_seconds`, **6 h** by default | well within the *Patch Tuesday* rhythm; at 15 min the whole fleet would be querying WSUS constantly |
| Max duration of a search | 30 min | hang detector, not a budget |
| Max duration of an installation | `wu_install_timeout_seconds`, **2 h** by default | a cumulative update over a slow link |

The result is cached, and the `windows_update` block is attached to a heartbeat
**only if it contains a reading the server has not yet acknowledged**. Without
this filter, some thirty updates with their titles would be resent every 60 s
to tell nobody anything new — and the server would rewrite the same rows on
every poll.

Tracking uses a **generation counter**, not a boolean: a collection that
finishes *while* a heartbeat is in flight must not be marked as sent by that
heartbeat's acknowledgment, otherwise the fresh reading would stay cached until
the next cycle — six hours later.

**All WUA operations are serialised** by a shared mutex: the background
collection, a `wu_scan` and an installation can never open two WUA sessions at
the same time. That is the documented way to get "another installation is
already running" from Windows, and with a six-hour cycle the collision would
inevitably end up happening.

### What is reported

Per update: WUA identifier **with its revision number**, KB, title, MSRC
severity, type (software / driver), categories, whether it is already
downloaded, and its size.

The revision is part of the key because Microsoft **revises an update without
changing its `UpdateID`**: the revised version is a different thing to install,
and merging them would hide the revision on the server side.

The **type** comes from `IUpdate.Type` (1 = software, 2 = driver), falling back
on the "Drivers" category if the property comes back as 0. This fallback is
not decorative: it is precisely on this distinction that the two installation
commands part ways.

On the server side, the list has **replacement semantics** — unlike threats,
which accumulate. An installed update disappears from the agent's report and
disappears from the database: the console must never offer to install a KB
that is already in place. Only `first_seen` survives, and it is what answers
"how long has this computer been lagging behind on this patch".

The dates of the last search / installation come from
`Microsoft.Update.AutoUpdate.Results`, *best-effort* in their own
`try/catch`: they are missing on a computer whose automatic updates are driven
by policy, and losing the whole patch list over a missing date would be a bad
trade.

### Installing

Two command types rather than one with a flag: the protocol carries **only a
type name**, never an argument, and that constraint is the security model of
the whole catalogue.

| | WUA search criterion |
|---|---|
| `wu_install` | `IsInstalled=0 and IsHidden=0 and Type='Software'` |
| `wu_install_full` | `IsInstalled=0 and IsHidden=0` |

The driver filter is **in the criterion**, not in a loop afterwards: WUA
neither evaluates nor downloads them, and the two variants then differ only by
one documented keyword.

Sequence: search → `AcceptEula()` on what is about to be installed → download
of what is missing → installation of **what was actually downloaded**. That
last point matters: `Install()` fails as a whole if handed an update that has
not been downloaded, which would turn a failed download into "no update
installed".

Updates whose `InstallationBehavior.CanRequestUserInput` is true are **left
out**: the agent runs as `LocalSystem` in session 0, nobody would ever see the
prompt and the installation would stay stuck until the time limit. They are
counted and flagged in the result.

The result is readable in both cases, success or failure — it is the per-KB
detail that has value, and a failure without it would send the administrator
back to the computer's Windows Update log, which is exactly what this feature
exists to avoid:

```
2 updates selected, 2 installed.
KB5063878 — 2026-08 Cumulative Update: installed
KB5062660 — Defender update: installed with errors (0x80240017)

Restart required to finish the installation ("Restart the computer" command).
```

WUA `ResultCode` → verdict: 2 (*Succeeded*) and 3 (*SucceededWithErrors*)
count as applied — the update **is** installed, and a failed side effect
deserves to be shown without turning the whole command red. 4 (*Failed*), 5
(*Aborted*) and selected updates never installed make the command fail. Zero
applicable updates is a **success**: that is exactly what the computer was
asked to reach.

**Error codes.** As for maintenance, only documented codes are translated —
`wuauserv` service disabled (`0x80070422`), WSUS server unreachable
(`0x8024402C`), access to Windows Update forbidden by policy (`0x8024002E`),
TrustedInstaller busy (`0x80240016`)… — into a sentence that says **what to
do**, and always **next to** the raw code, never in its place. The rest is
reported as is rather than guessed.

After a `wu_scan`, as after an installation, the state is **read again
immediately**: the console sees the new number of updates and the "restart
required" flag — which only becomes true at that moment — at the next
heartbeat, a minute later, without waiting for the six-hour cycle.

### Restart

**Never automatic.** An update that requires a restart *reports* it, and
nothing more. The `reboot` command is triggered separately, explicitly, behind
a confirmation in the console: restarting a computer someone is working on is
an administrator's decision, not a side effect.

`shutdown.exe /r /t 60 /c "Redémarrage demandé par l'administrateur (Tiai)."`
rather than the `InitiateSystemShutdownEx` API: the tool already carries the
`SeShutdownPrivilege` privilege, the user notification and the message display.

The 60 s delay serves two purposes at once: the logged-on user sees the
warning and can save their work, and the agent has time to post the result
**before** the machine goes down. If the POST fails anyway, the durable local
queue replays it on return — the same mechanism that covers a scan finished
while the server was unavailable.

### PowerShell JSON output

The WU scripts use a wrapper separate from Defender's (`runPowerShellJSON`),
for two reasons, neither of them cosmetic.

First, the **payload must stay intact**: `runPowerShell` goes through
`Out-String`, whose formatter wraps lines at the host width — an update title
exceeds it effortlessly, and a JSON document cut at column 120 is no longer a
JSON document. Here the serialised string is written directly to the standard
output handle as UTF-8 bytes, bypassing the console encoder
(`[Console]::OutputEncoding` throws when no console is attached — the case of a
service).

Second, the **streams are separate**: a warning WUA might write to stderr must
not end up stuck in the middle of the object stdout carries.

The search criteria are injected **in Go**, before PowerShell sees the script,
and their single quotes are doubled: `Type='Software'` contains some, and
pasted as is it closes the literal halfway through. The script then did not
compile at all — on the *no drivers* variant, the one used by `wu_install`. A
test parses both scripts with PowerShell's own parser, precisely so that this
class of mistake is not discovered on a production computer.

## Third-party antivirus

The Defender classes only describe Defender: a computer protected by ESET or
Bitdefender shows up there as "antivirus off", and nowhere as protected. The
agent therefore also reads the Windows **Security Center** (WMI
`root\SecurityCenter2`, class `AntiVirusProduct`), where **every** antivirus
registers — it is the condition for Windows to stop warning the user, hence the
source of truth on "who is guarding this computer".

From it are taken the product's **display name** and two state bits extracted
from `productState`: real-time protection active, and signatures reported as up
to date. Nothing more is available: **no signature version, no date, no way to
trigger an update** — hence the read-only scope (the `quick_scan` /
`full_scan` / `update_signatures` commands remain Defender-specific).

`productState` is documented nowhere (the supported access is the `wscapi` COM
API, out of reach of a WMI query). Decoding is therefore **conservative**: only
values actually observed are translated, everything else is reported as
*unknown* rather than guessed — a wrongly asserted "protection disabled" on a
console screen is worse than a dash. Since vendors are also inconsistent about
the freshness bit, the server treats "freshness unknown" as acceptable and only
acts on an explicit "stale".

Three distinct answers, and the distinction is meaningful:

| Situation | Reported | Console |
|---|---|---|
| one registered product | name + state | the name, badge colored by state |
| registry readable and **empty** | block sent, empty name | "None" — a finding, not a missing measurement |
| registry unreadable | **block omitted** | "Unknown"; the server keeps the previous value |

The third case is the **permanent** state on a **Server** SKU, which ships no
Security Center: the namespace does not exist and the query can only fail. The
failure is therefore logged **once**, then downgraded to `DEBUG` — otherwise the
log of every server in the fleet would repeat the same line every minute
forever.

When several products are registered — the normal case, not the exception:
Defender stays registered next to the third-party product that made it
passive — only one is elected:

| Criterion | Why |
|---|---|
| active product before stopped product | the question asked is "what is protecting the computer *now*"; an unreadable state ranks between the two, it may very well be running |
| third-party before Defender | if both are running, Windows has handed protection to the third party and Defender is passive — while its own WMI class keeps declaring itself active, exactly the trap this collector works around |
| smallest name | arbitrary but **stable** tie-break: two third-party antiviruses installed (pathological, but real) must not alternate from one poll to the next |

Defender is identified by its well-known `instanceGuid`, otherwise by the
`windowsdefender://` URI it registers as its executable path, and only as a
last resort by name — never by a plain "defender": "Bit**defender**" contains
it, and mistaking a third-party antivirus for Defender is precisely the error
not to make.

## User session

On every heartbeat the agent reports whether there is **a session open on the
computer**, via the **WTS API** (`WTSEnumerateSessions` +
`WTSQuerySessionInformationW`). It runs as `LocalSystem` in session 0:
`os/user` and `%USERNAME%` are useless there, whereas WTS enumerates all local
sessions whoever the caller is — this is precisely the API's use case, and it
costs one system call, with no process launched and no WMI query.

Ignored: session 0 (services), and any session without a user name — logon
screen, `RDP-Tcp` listener, `UMFD`/`DWM` stations. When several sessions
coexist (RDS, fast user switching), only one is elected: active before
disconnected, console before remote, and on a tie the smallest session
identifier so that the answer is stable from one poll to the next.

**Privacy.** The user name is personal data. The `report_session_username`
key (YAML) or the `ReportSessionUsername` registry value (`REG_DWORD`, `0` =
off) controls whether it is **reported**; presence itself is always reported.
The name is read locally — that is what makes it possible to tell a user
session from the logon screen — then dropped before serialisation: it never
leaves the computer when the option is off. It is **never** logged, at any
level. The console then shows "User logged on" without an identity. Default:
enabled.

> **Locked session = open session.** A locked computer stays `WTSActive`
> and will therefore be shown as in use. That is the intended meaning ("a user
> is logged on"), not "a user is in front of the screen": the WTS API cannot
> tell the two apart from session 0. An RDP session abandoned without logging
> off, on the other hand, is correctly reported as "disconnected".

The information is only as good as the last heartbeat (60 s by default): the
console shows it alongside the computer's "Last seen".

## IP & MAC address

The agent reports **one** IP address per computer, read again on every
heartbeat — not cached at startup like the hostname: a DHCP lease, a docking
station or a VPN changes it under an agent that has been running for weeks.
Read via **`GetAdaptersAddresses`** (`iphlpapi`) rather than the standard
library's `net.Interfaces()`, which exposes neither the interface metric nor
the presence of a default gateway — the two criteria that make the choice
deterministic instead of heuristic.

**Excluded** outright: loopback addresses (`127.0.0.0/8`, `::1`), link-local
addresses — `169.254.0.0/16`, the APIPA self-assignment of a computer whose
DHCP lease failed, and `fe80::/10` — and the unspecified address. Likewise
discarded are adapters that are not `IfOperStatusUp` (an unplugged card keeps
its static address, a disabled card its last lease) and tunnel
pseudo-interfaces (Teredo, ISATAP, 6to4).

When several addresses remain — less rare than it seems: laptop on a docking
station, computer with Hyper-V/WSL, VPN up — only one is elected, in this
order:

| Criterion | Why |
|---|---|
| IPv4 before IPv6 | it is the address an admin will ping or type into an RDP client; an IPv6 address is only reported for a computer that has no IPv4 at all |
| default gateway before no gateway | rules out *host-only* virtual switches (Hyper-V vEthernet, WSL, VirtualBox, VMware) that carry an address but reach no network — **without** filtering on card names, which no heuristic would reliably cover |
| lowest interface metric | it is Windows' own routing order: a docking station's Ethernet goes before the Wi-Fi that is still associated |
| interface index, then address | arbitrary but **stable** tie-break: on two truly equivalent cards, the displayed address must not flicker from one poll to the next |

If nothing remains, the agent does not send the field (rather than an empty
string): the server then keeps the last known address, dated by the computer's
"Last seen", instead of erasing information because of a failed read.

> Only one address is kept on the server side: the goal is to **reach** the
> computer, not to inventory its network cards. Interface details belong to the
> Inventory module (later phase).

### The MAC address and the mask travel with it

The same reading reports the **hardware address of the card that carries the
elected address** (`mac_address`) and the **mask of that address**
(`ip_prefix_length`), and it is this coupling that matters: the wake packet
names a MAC and is broadcast on the subnet of an IP. A MAC read from a
different card than the one reported, or a mask taken from elsewhere, would
make the server shout on the wrong network. All three are therefore elected
together, in a single pass — the inconsistency is unrepresentable rather than
patched up afterwards.

The mask comes from `OnLinkPrefixLength`, which `GetAdaptersAddresses` fills
in **per address**, not per card — two addresses on the same card can sit on
two different prefixes. Reporting it rather than assuming it on the server side
is what makes waking correct on a /16 fleet as well as on a /24 fleet, and on a
fleet that mixes both: a server default would only be right there by accident.
Rejected: zero — what Windows leaves when it has not filled in the field, and
just as much a `/0` whose broadcast address is `255.255.255.255`, that is, the
whole world or nothing, never the computer — and any value that exceeds the
address family. A rejected mask costs the mask, not the address: the server
then falls back on its `WOL_SUBNET_PREFIXLEN` setting, that is, on what it did
before this field existed.

Only **EUI-48** addresses (six bytes) are reported: a magic packet is six
`0xFF` bytes followed by the MAC repeated sixteen times, so neither the empty
address of a PPP or tunnel pseudo-adapter, nor the twenty bytes of an
InfiniBand card, nor the all-zero address that some virtual adapters report in
place of nothing can produce one. A card without a usable address does not
prevent the IP from being reported: losing the reachable address because the
MAC is unreadable would trade a working feature for a missing one.

Format `AA:BB:CC:DD:EE:FF` in uppercase — the server re-normalizes whatever
arrives anyway, so this is a courtesy, not a contract. As with the IP, a
missing field leaves the server on its last known value: a computer whose agent
could not read the card must not lose the only information that makes it
possible to switch it back on.

### Wake-on-LAN relay

The server sends the magic packet itself when it is on the computers' network.
Hosted elsewhere, it cannot — and then hands waking over to the fleet
(`WOL_RELAY_ENABLED` on the server side): the first **powered-on** computer in
the same location as the target (failing a location, in the same domain) to
contact it receives a `wake_on_lan` command carrying `target_mac`, and
[`RelayWake`](internal/collector/wol.go) broadcasts the packet from that
computer.

What the agent does, and what it does not do:

- the MAC is parsed as an EUI-48 address (colons, hyphens, dots or nothing);
  the null address and the broadcast address are rejected like everything
  else;
- the destination is **derived locally**: the directed broadcast address of
  each IPv4 subnet of the active cards (`net.Interfaces()`), loopback and
  APIPA excluded, `/31` and `/32` without broadcast discarded, duplicates
  merged. The server does not choose where the packet goes;
- UDP/9, three copies, one socket; the kernel routes each directed broadcast
  through the card of the matching subnet. Nothing to open in the relay's
  firewall (outbound traffic);
- the verdict, in French, names the MAC and each destination — it is what an
  administrator reads on the target computer's page, prefixed on the server
  side with "Relayed by <computer>". A successful send proves nothing about the
  wake: the protocol acknowledges nothing.

The target computer is never served its own command: it is off, and if it is
not, its first report closes the wake as successful. Nothing is required on the
agent side to enable the mode — it is a server setting — but a multi-site fleet
must report its **locations** (`location`), otherwise the server can only
designate "a computer in the domain", often on another site.

## Location

`location` (YAML) or `Location` (registry, `REG_SZ`): where the computer is,
as free text — "Lycée de Tamanui". Empty by default, because the agent has no
way of guessing it. Reported as is at enrolment and **on every heartbeat**,
empty value included: this is what makes it possible to *clear* on the server
side the location of a computer that has moved or whose GPO has removed the
setting, whereas an agent predating the field leaves the stored value
untouched. In the registry, it is the presence of the value that counts: an
empty `Location` overrides the YAML and removes the location.

## Compliance

The daily inventory carries three readings for the server's compliance
checks (C5). Nothing new in the heartbeat, and the inventory hash covers these
lists, sorted: a change is enough to send the inventory again.

| Reading | Setting | How it is read |
|---|---|---|
| Firewall | always | effective state of the domain, private and public profiles, read from the registry; the GPO value wins over the local one |
| Local administrators | `report_local_admins` (YAML) or `ReportLocalAdmins` (registry, `REG_DWORD`), **off when absent** | members of group S-1-5-32-544 (`DOMAIN\name` and SID), through `NetLocalGroupGetMembers`. These are account names: to be agreed with the DPO |
| winget packages | `report_winget_packages` (YAML) or `ReportWingetPackages` (registry, `REG_DWORD`), **off when absent** | `winget list --source winget` run as SYSTEM, cut off after 3 minutes: identifier, name, installed version and available version |

Unlike `ReportSoftware`, these two settings are off when the value is absent.
When present in the registry, it applies both ways: `1` turns the reading on,
`0` turns off what the YAML would have turned on. The MSI sets them with
`REPORTLOCALADMINS` and `REPORTWINGETPACKAGES`.

## Directory reading

Command `directory_read`: only the server queues it, and only for a computer
the console has designated as a directory reader (`DIRECTORY_VERIFY=relay`,
`DEPLOYMENT.en.md` § "Organising the fleet"). The agent reads through ADSI/LDAP,
with the machine account and read-only:

- the domain identity: DNS name, NetBIOS name, SID;
- the computer objects asked for: GUID, `sAMAccountName`, `dNSHostName`, DN,
  `location`, disabled or not;
- the AD subnets and their site.

The names asked for are filtered (10,000 at most, in batches of 200) and are
passed on standard input, not on the command line. The reading is cut off
after 5 minutes, then posted to `POST /api/v1/agent/directory/{id}`; a reading
without a domain identity is refused. An agent older than v1.3.0 answers
"command type not supported": designate an up-to-date reader.

## Proxy

`proxy_url` (YAML) or `ProxyURL` (registry, `REG_SZ`): how the agent reaches
the server. **Direct by default**, against Go's default, whose HTTP client
only reads `HTTP_PROXY` / `HTTPS_PROXY` / `NO_PROXY` — never the Windows proxy
settings nor their exception list. A fleet that pushes `HTTPS_PROXY` as a
system variable used to send every heartbeat to the school's proxy, which
answered 407 to an agent with no credentials to give it. The server is on the
local network: a direct connection is what every deployment wanted.
`environment` restores the old behaviour; a URL (`http://proxy:3128`,
`http://user:mdp@proxy:3128`, `socks5://…`) enforces that proxy. The choice is
logged once at startup, password redacted; an invalid value is logged and the
agent connects directly rather than refusing to start (`api.ParseProxy`).

## HTTPS and redirects

- **`http://` refused by default** (audit S22, agent released after v1.1.0).
  The enrolment secret, then the computer's token, would travel in clear
  text: an `api_base_url` using `http://` is an unusable configuration
  (`api_base_url "…" is http://: … use https://, or set AllowInsecureHTTP=1`).
  A scheme other than `http`/`https` is refused in all cases
  ([`config.checkScheme`](internal/config/config.go)).
- **What the agent then does.** The `run` command launched in the foreground
  stops on this error. The **service**, however, does not stop: it stays
  "Running" in the service manager, does not contact the server, and reloads
  its configuration every 1 to 15 minutes, each time writing
  `agent: cannot run yet (api_base_url … is http://…)` to `agent.log`
  ([`service.runAgent`](internal/service/service_windows.go)). It is therefore
  the log, not the service state, that says why a computer does not show up in
  the console; setting the option afterwards fixes it at the next attempt,
  without restarting the service.
- **The option.** Targeting the backend's direct HTTP port (mode A of
  [DEPLOYMENT.en.md](../DEPLOYMENT.en.md), test network) must be declared
  explicitly: `allow_insecure_http: true` (YAML), `AllowInsecureHTTP` = 1
  (registry, `REG_DWORD`, takes precedence over the YAML) or
  `init-config --allow-insecure-http`, which writes it to the YAML. The agent
  then reminds you of it in its log at every startup. On a fleet already
  installed with `http://`, set the value **before** updating the agent,
  otherwise the computers stop reaching the server. An agent already running
  only reloads its configuration when the service starts: removing the option
  only takes effect at its next restart.
- **No redirect followed.** Go's HTTP client would resend the
  `X-Enrollment-Secret` header to the target of a redirect: the agent follows
  none, and a 3xx is treated as a failed response
  ([`internal/api/client.go`](internal/api/client.go)). Practical consequence:
  `http://<server>` (Caddy's port 80, which redirects with a 301 to
  `https://`) does not work; target `https://<server>` directly.

## Identity & security

- Anchor = **SMBIOS/System UUID** (`Win32_ComputerSystemProduct.UUID`), falling back
  on a persisted agent UUID if the anchor is missing/denylisted (plan §2.3).
- Fingerprint (MachineGuid, SMBIOS UUID, TPM EK hash) reported separately for
  clone/tampering detection on the server side.
- Per-computer token **encrypted at rest via DPAPI** (machine scope, readable by
  the `LocalSystem` service), never written in clear text in the YAML.
- Machine scope alone would let **any local session** decrypt `token.dat`: the
  agent therefore mixes **per-computer entropy** into the encryption (32 random
  bytes, generated at first enrolment), stored in
  `HKLM\SOFTWARE\Tiai\TokenEntropy` — a key restricted to SYSTEM +
  Administrators. Both pieces are needed to decrypt. A token written before the
  entropy existed is re-encrypted with it on first load; lost entropy (key
  deleted, computer re-imaged) costs a re-enrollment, never a service that
  refuses to start.
- **ACLs of the two sensitive locations.** `HKLM\SOFTWARE\Tiai` (enrolment
  secret, `TokenEntropy`) would otherwise inherit from `HKLM\SOFTWARE`,
  readable by any authenticated user, and `%ProgramData%\Tiai` (`token.dat`)
  the read permissions of `%ProgramData%`. The three installation paths set the
  **same** protected DACL (no inheritance), with well-known SIDs rather than
  localised group names:

  | Location | SDDL |
  |---|---|
  | `HKLM\SOFTWARE\Tiai` | `D:P(A;CI;KA;;;SY)(A;CI;KA;;;BA)` |
  | `%ProgramData%\Tiai` | `D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)` |

  The MSI (`PermissionEx`) and the GPO script (`Set-Acl`) already did it;
  `tiai-agent install` and `repair` now do it too, natively
  (`SetSecurityInfo` / `SetNamedSecurityInfo`, [`internal/acl`](internal/acl/acl.go)),
  and the agent restricts the key itself **before** writing new entropy to it
  — the case of a key created some other way (GPO preference, manual launch). A
  test reads `Package.wxs` and `Install-TiaiAgent.ps1` back so that the SDDL
  strings do not diverge. A location that is already restricted is not
  rewritten (comparison on the principals and their rights, not on the SDDL
  string, which Windows reorders). A failure is a **warning**, never a failed
  installation — the GPO script's rule: an agent with readable secrets needs
  fixing, a computer without an agent is no longer monitored. The folder is
  only touched if it is the default folder or if the command has just created
  it: `--config C:\config.yaml` would otherwise restrict the whole of `C:\`; a
  pre-existing custom folder is flagged and left as is.
- A token the server no longer honors (revoked from the console) is
  **dropped on the first 401**: the agent then retries enrolment with the
  fleet secret. As long as the revocation holds, the server answers 403 and the
  agent waits; as soon as an admin clicks "Allow re-enrolment", the computer
  comes back on its own. Same wait for an enrolment **pending approval**: one
  enrolment attempt per step, the first after one minute, then doubling each
  time up to a 15-minute cap — 1, 2, 4, 8 then 15 minutes, each with jitter
  (between half the step and the step). An approval given from the console is
  thus picked up within the following minutes. In steady state, a computer
  nobody approves therefore retries every 7.5 to 15 minutes — 11 minutes on
  average, i.e. **about five attempts per hour per computer**, each one a line
  in the server's security log (the audit entry, for its part, stays
  deduplicated over 24 h). The agent's log has one line per step; this
  intended wait is not reported as stuck polling.

  **Only a success ends the wait.** A response that is neither a success nor
  one of the two refusals above — a 429, a 5xx, a network failure — does not
  bring it back to the first step: the agent waits for the longer of the wait
  step and the ordinary back-off, then resumes the wait where it was. (If a 429
  brought it back to one minute, a room of pending computers behind the same
  address would saturate the enrolment limiter indefinitely: each refusal from
  the limiter would set up another.) If enrolment succeeds and it is the next
  heartbeat that fails, the wait is over: it is an ordinary failure.

  **Enrolment limiter (429).** The server accepts 30 enrolments per
  5 minutes per source address, "pending" attempts included, and beyond that
  answers `429` with `Retry-After: 300`. On a LAN where each computer has its
  own address, it goes unnoticed; it matters when a whole site arrives through
  a single address (NAT of a remote site, VPN concentrator, proxy —
  `ProxyURL`). The agent:
  - **honors `Retry-After`** (seconds form) on every 429: never a new attempt
    before that delay, itself capped at 15 minutes;
  - during a wait, counts a 429 as one more refusal: the step doubles, as after
    an approval refusal;
  - at the 15-minute cap, reads a 429 as "this address is asking for more than
    the limiter grants" and moves to a **30-minute** step (15 to 30 with
    jitter, the value before v1.2.1), which it keeps until it enrols. About 70
    pending computers at five attempts per hour are enough to exceed the
    limiter's 360 enrolments per hour; each 429 slows one computer down, and
    they stop once the address's rate holds.

  Simulated against the server's limiter ([`hold_test.go`](internal/agent/hold_test.go),
  computers started together, measurements after the first hour): with 40
  computers behind one address, no step raised, at most 0.1% of attempts
  refused, and an approved computer enrolled in under 15 minutes; with 100
  computers, almost all on the 30-minute step, 4 to 5% of attempts refused, and
  an approved computer enrolled in under 30 minutes nine times out of ten, an
  hour at worst. Beyond about 130 computers behind the same address, the
  limiter starts refusing a significant share of attempts again (14% at 130,
  37% at 200) and an approved computer may wait more than an hour: that is the
  server's per-address limit, which would then need widening.
- **Token rotation.** A token copied off the computer (disk image, backup
  of `%ProgramData%`) must not work forever: the server renews it every
  `AGENT_TOKEN_ROTATE_DAYS` days (30 by default). The agent announces that it
  can do this (`supports_token_rotation: true` in every heartbeat); an earlier
  version does not announce it and is never asked. When the token is old
  enough, the heartbeat response carries `new_token`, and the agent
  ([`internal/agent/token.go`](internal/agent/token.go)):
  1. **writes it first** to `token.dat`, through the same path as enrolment
     (`config.SaveToken`: DPAPI machine scope + per-computer entropy),
     atomically — temporary file flushed to disk (`fsync`) then renamed over
     the old one, temporary file deleted on failure;
  2. only **switches over** afterwards: the next request, heartbeat or command
     result, carries the new token, and it is that request that makes the
     server retire the old one.

  If the write fails, the agent **keeps the old token** and logs it: the server
  still honors it as long as the new one has not been used, and offers another
  one at the next heartbeat. A response lost on the way has the same effect. In
  the reverse order — switch then write — a write failure would leave a
  `token.dat` containing a dead token at the next restart, hence a
  re-enrollment. The token itself is not logged at any level; the HTTP client
  protects it with a lock, since the polling loop changes it while the command
  worker is posting its results.

## Robustness (plan §2.9)

- Exponential back-off (capped at `backoff_max_seconds`) if the server is
  unreachable, **with jitter**: the actual delay is drawn uniformly between
  half the step and the step (*equal jitter*). Without it, a server outage
  synchronises the fleet — every agent fails in the same minute, doubles at the
  same pace up to the same cap, and the whole fleet comes back in the same
  minute with its queued results and its WU/inventory blocks. Neither *full
  jitter* (a retry a few seconds after the failure would hammer a downed
  server), nor ±20% (would exceed the documented cap). The first heartbeat
  after startup is not delayed: it is the computer's presence signal, and a
  startup is already its own spreading. The only exception to the cap: a `429`
  carrying `Retry-After` (seconds) is never retried before that delay, capped
  at 15 minutes — see "Enrolment limiter", § Identity & security.
- Durable local queue for **command results**: a scan finished while the
  server was down is replayed at the next contact — including the result of a
  `reboot`, if the computer goes down before the POST succeeds. After a
  `shutdown`, the replay waits for the computer to be switched back on — that
  is the honest behaviour: nobody is watching a machine that is off.
  State/threats are rebuilt on every heartbeat (not queued), and the Windows
  Update state stays cached until a heartbeat has actually delivered it.
- **Software package** folder (`C:\ProgramData\Tiai\packages\<id>`): an
  interrupted download stays there to resume where it stopped. What stays there
  is bounded by date (folder unused for 7 days) and by space:
  `DeployCacheMaxGB` (registry, 16 GiB by default, from 1 to 1,024; an unusable
  value is reported in the log and the default applied). At service startup and
  before each download, the oldest folders are removed until usage is back
  under the cap, the package about to be downloaded being counted at its
  announced size and never removed (audit S24). Each removal is a
  `deploy: removed package folder …` line in `agent.log`.

## Result messages: code and text

What the agent itself writes into a command result — a refusal, a timeout,
"3 update(s) pending.", the closing line of a deployment — goes out in two
forms (bilingual console, plan `dev/plan-console-bilingue.md`, I5):

- the **French text** in `output` or `error`, as always: it is what an older
  server stores and displays;
- a **code** and its **parameters**, the optional `message_code` and
  `message_params` fields of the result, which the console puts into words in
  its reader's language. The code describes the `error` of a failed result,
  the `output` of a successful one — the whole text, never part of it.

The sentences are written in `internal/msg/catalogue.go` and nowhere else; the
console's catalogue (`frontend/src/i18n/messages/commands.ts`) must say the
same thing word for word, which the shared cases
`internal/msg/testdata/messages_fr.json` check on both sides (to be
regenerated after a wording change: `go test ./internal/msg -update`).

When the `detail` of a message is itself a coded agent message (a download
refused because the server is busy, a signature refused because the file is
not signed), `msg.Wrap` passes on its code and parameters: `detail_code` and
`detail_<name>`. The console then writes the detail in the reader's language.

What stays uncoded, as text only: the **output of Windows tools** (`ipconfig`,
`gpresult`, `sfc`…, in the computer's language, quoted as is — including in a
`detail`, `summary` or `output` parameter), update titles and Windows error
messages quoted in a report, and a few internal causes quoted in a detail
(duplicate or unexpected key in a manifest, unreadable Authenticode signature,
"powershell: aucune sortie JSON"). The agent's composite texts — report of a
Windows Update installation, steps of a Windows Update reset, partial spooler
reset, double refusal "method B …; method A …", the "Restart required…"
sentence appended to DISM output — are coded: a list goes into a single
parameter, one item per line with its fields separated by tabs; the error
quoted by an item is nested like a detail (`e1`, `e1_code`, `e1_<name>`). The
output of a failed command, when the agent wrote it, carries its code next to
the error's (`output_code`, `output_<name>`). A message whose parameters exceed
what the server keeps (16 keys, 1,024 characters per text), or that a list
cannot carry (a title containing a line break), goes out without a code; a
failed command's output that is too long loses only its own code. The note
"[…] output truncated to N KiB by the agent" is not a code: the console
recognises it at the end of the text.

## Build & test

```bash
cd agent
go build -o tiai-agent.exe .
./tiai-agent.exe init-config --api-url https://tiai.natimai.local
./tiai-agent.exe run            # foreground (Ctrl+C to stop)
```

Deploying as a service:

```bash
./tiai-agent.exe install        # registers the service (auto-start + recovery) and restricts the ACLs
./tiai-agent.exe repair         # reapplies these settings (and the ACLs) to an already installed service
./tiai-agent.exe start
./tiai-agent.exe status
```

The service no longer stops by itself on an unusable configuration: it reloads
it, one minute later then at increasing intervals, and restarts on its own as
soon as it arrives (`ApiBaseURL` set by GPO after installation, WMI not yet
ready at startup, unreadable `token.dat` — which now means a re-enrollment
rather than a refusal to start). The SCM's three recovery actions are all
restarts: a computer that fell over several times in the day comes back on its
own instead of waiting for a human hand.

The agent self-enrolls on first start (`X-Enrollment-Secret` header), stores
the token it receives (DPAPI), then only uses `Authorization: Bearer <token>` —
a token the server renews by itself (see "Token rotation").

## Publishing an .exe on GitHub

[`.github/workflows/release.yml`](../.github/workflows/release.yml) builds the
Windows binaries and attaches them to the repository's *Releases* page. Nothing
to compile by hand, nothing to commit: the version comes from the tag.

```bash
git tag -a v0.2.0 -m "Agent v0.2.0"
git push origin v0.2.0
```

The workflow runs the tests, cross-compiles `windows/amd64` and
`windows/arm64`, builds the two `.msi` files, generates `SHA256SUMS.txt` and
creates the release with notes taken from the commits. Every release carries
the same five files: `tiai-agent-windows-amd64.exe`,
`tiai-agent-windows-arm64.exe`, the two `.msi` files with the same names and
`SHA256SUMS.txt`. No versioned name: the version is in the tag, in the binary
(`tiai-agent.exe version`) and in the checksums.
`tiai-agent-windows-amd64.exe` is the file to drop on the GPO share.

For a test binary without publishing, run the workflow by hand (*Actions* tab →
*Release* → *Run workflow*): the files come out as a build artifact, with the
embedded version being `0.0.0-dev.<sha>`.

**Version injected at build time.** `agent.Version` is a `var` overwritten by
`-ldflags -X`; the source code keeps `0.1.0` as the value for local builds. To
reproduce a release build locally:

```bash
GOOS=windows GOARCH=amd64 CGO_ENABLED=0 go build -trimpath \
  -ldflags "-s -w -X tiai/agent/internal/agent.Version=0.2.0" \
  -o tiai-agent.exe .
```

**Unsigned binary.** No code-signing certificate is used: on the first manual
launch, SmartScreen will show an "Unknown publisher" warning. No impact in a
GPO deployment (the service is installed by the system, not by a user
double-click), but it is to be expected for manual tests — and to be fixed with
a signing certificate if the agent is ever to be distributed outside the fleet.

## Logs

Logs go to **stderr and** to `<config folder>\agent.log`
(`C:\ProgramData\Tiai\agent.log` by default; rotated to `.old` beyond
5 MiB) — essential in service mode, where stderr goes nowhere.
Level via `log_level` (YAML) or the `LogLevel` registry value: `INFO` by
default (startup, identity, enrolment, commands run + duration, errors);
`DEBUG` also logs every silent heartbeat — useful to check that the agent is
actually polling during tests. The logged-on user's name is not logged at any
level; only the disabling of its reporting is logged, once at startup, to make
the setting auditable.

The code still compiles outside Windows (`*_other.go` stubs) for `go vet` /
pure-logic tests; the Defender/service/registry/DPAPI features are only active
on Windows.
