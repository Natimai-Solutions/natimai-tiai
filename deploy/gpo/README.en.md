# Deploying the agent by GPO

*Version française : [README.md](README.md)*

The vector documented here is a **computer startup script**, run by
`LocalSystem` before any session is opened — which is what it takes to register
the service and for machine-scope DPAPI — and which also handles updating the
binary and reapplying the settings at each boot. Releases also publish a `.msi`
installer for those who prefer *Software Installation* or a manual install:
see [deploy/msi/](../msi/README.en.md).

[`Install-TiaiAgent.ps1`](Install-TiaiAgent.ps1) is idempotent: it runs at
each startup, compares the binary on the share with the installed one (SHA-256)
and only does something if they differ. A computer that is already up to date
exits immediately.

## 1. Preparing the share

Put the *release* binary and the script, for example, in
`\\natimai.local\NETLOGON\Tiai\`:

```
tiai-agent.exe            # renamed from the release's tiai-agent-windows-amd64.exe
Install-TiaiAgent.ps1
enrollment-secret.txt     # optional, see §3
```

Two points that cause most deployments to fail:

- **The script runs under the machine account**, not under the user. The share
  must be readable by `Domain Computers` (share **and** NTFS permissions).
  `NETLOGON` already is.
- A `.exe` downloaded from GitHub carries a zone marker. Run
  `Unblock-File .\tiai-agent.exe` before putting it on the share.

**The script is not a release file** — the release only publishes the
`.exe` files, the `.msi` files and `SHA256SUMS.txt`: it is taken from this
folder of the repository, at the release tag, and copied by hand to the share.
With each new version, **first copy the new script, and only then change the
GPO parameters** (§2). A parameter that the script on the share does not know
yet — `-AllowInsecureHttp` against an earlier script, for example — is
rejected by PowerShell before the first line of the script: nothing is written
to `deploy.log`, and no computer is installed or updated, at every startup, as
long as the old script remains on the share.

Note the hash published in the release's `SHA256SUMS.txt`: it is checked when
copying, **and** it is passed to the script as `-ExpectedHash` (§2) so that
each computer re-checks it at each startup. Without this pin, anyone who gets
write access to the share has their binary run as SYSTEM on the whole fleet at
the next boot; with it, they would also have to modify the GPO.

## 2. Creating the GPO

Linked to the computers' OU, in **Computer Configuration → Policies → Windows
Settings → Scripts (Startup/Shutdown) → Startup**, **Scripts** tab (not
"PowerShell Scripts": going through `powershell.exe` avoids depending on the
local *ExecutionPolicy*):

| Field | Value |
|---|---|
| Script Name | `powershell.exe` |
| Script Parameters | `-NoProfile -ExecutionPolicy Bypass -File \\natimai.local\NETLOGON\Tiai\Install-TiaiAgent.ps1 -SourceExe \\natimai.local\NETLOGON\Tiai\tiai-agent.exe -ApiBaseUrl https://tiai.natimai.local -ExpectedHash <SHA-256 from SHA256SUMS.txt>` |

`-ExpectedHash` is optional but recommended: the script then refuses a binary
on the share that does not carry this hash (the computer keeps its current
version). With each new release, update **both together**: the binary put on
the share and the hash in the GPO parameters.

For a fleet where the **name** of the logged-on user must not be reported to
the server, add `-ReportSessionUsername false` to the parameters above: the
console will then see that a session is open, without knowing whose. The
setting is written at the computer's next startup, and the agent applies it at
the following start of its service (§4), without reinstalling.

For a **multi-site** fleet, link one GPO per site (or a WMI filter) and add
`-Location "Lycée de Tamanui"`: each computer then reports its location, the
console filters the fleet by site, and the relayed Wake-on-LAN wake knows which
neighboring computer to call on (DEPLOYMENT.en.md, "Waking computers", item 4).
Without the parameter, the registry value is not touched; `-ClearLocation`
removes it.

`-ApiBaseUrl` with `http://` (direct HTTP port of the backend, test network
only) requires `-AllowInsecureHttp true`: without it, the agent refuses the
URL, since the enrollment secret and then the token would travel in clear
text. Its service does not stop for all that: it stays "Running", does not
contact the server, and writes why in `agent.log` every 1 to 15 minutes
(`agent: cannot run yet (api_base_url … is http://…)`); the script also reports
it in `deploy.log` (`WARN` line). Setting the value afterwards fixes it at the
next attempt, without a restart.

- **Format.** `true` or `false` here; `1` or `0` in the `ALLOWINSECUREHTTP`
  property of the [MSI](../msi/README.en.md). Any other value makes PowerShell
  reject the line, with the same effect as an unknown parameter (§1).
- **Order.** The parameter only exists in this version's script: copy the
  script to the share **before** adding it to the GPO (§1). On a fleet
  installed with `http://`, add it **at the latest at the same time** as the
  binary that requires it (agent published after v1.1.0): the script writes the
  registry before restarting the service.
- **Removal.** Without the parameter, the `AllowInsecureHTTP` registry value is
  not touched; `-AllowInsecureHttp false` removes a previously set
  authorization. An agent that is already running, however, only rereads the
  registry when its service starts (§4): it carries on with `http://` until
  its next restart.

Also enable **Computer Configuration → Policies → Administrative Templates →
System → Logon → Always wait for the network at computer startup and logon**.
Without it, the first startup can begin before the share is reachable
(the script waits all the same up to `-ShareTimeoutSeconds`, 120 s by default).

## 3. The enrollment secret

GPO script parameters are stored in `scripts.ini`, in SYSVOL, **readable by
any authenticated user** — the same problem as with registry preferences
(MS14-025). Do not put the secret there.

Instead, put `enrollment-secret.txt` next to the binary, in a folder whose
ACLs only allow `Domain Computers` and the administrators: the script reads it
if `-EnrollmentSecret` is empty. The secret is in any case only used once per
computer; the agent then switches to its personal token (DPAPI-encrypted in
`token.dat`).

## 4. What the script does on the computer

1. checks the binary on the share against `-ExpectedHash` if provided, then
   copies it to `C:\Program Files\Tiai\` (service stopped first if the binary
   changes → this is the update mechanism: you replace the file on the share,
   and the computers update at their next startup);
2. writes `HKLM\SOFTWARE\Tiai` (`ApiBaseURL`, `EnrollmentSecret`, `LogLevel`,
   intervals, `ReportSessionUsername`, `AllowInsecureHTTP`, `Location`) — **on
   every run**: a GPO change therefore reaches the registry at the computer's
   next startup (see below for when the agent reads it);
3. restricts the ACLs of `HKLM\SOFTWARE\Tiai` and `C:\ProgramData\Tiai` to
   SYSTEM + Administrators: by default, any user of the computer could read the
   enrollment secret and the encrypted token there;
4. `install` + `Automatic` + `start`.

**When the agent reads the registry.** When its service starts, and only
then. Yet, when a computer starts up, the service is usually already running
when the script executes: the value it has just written is only applied at the
**next** start of the service — computer restart, or
`Restart-Service TiaiAgent`. Two exceptions: the script that replaces the
binary restarts the service after writing the registry, so the agent update
carries the new settings with it; and an agent waiting for a usable
configuration (no `ApiBaseURL`, `http://` URL without authorization) rereads
it at each attempt, every 1 to 15 minutes. The `Deploy*` values of software
deployment, set elsewhere, are reread for each command.

No `config.yaml` is put in place: the agent tolerates its absence and
configures itself from the registry and its default values. `ApiBaseURL` is the
only mandatory setting — without it, the service runs without contacting the
server, writes so in `agent.log` and retries until the value arrives.

Logs: `C:\ProgramData\Tiai\deploy.log` (the script) and `agent.log` (the agent).

## 5. Deploying without waiting for a restart

A startup script does not rerun on `gpupdate`. For the fleet that is already
on, add to the same GPO an **Immediate Task** (Computer Configuration →
Preferences → Control Panel Settings → Scheduled Tasks → New → *Immediate Task
(At least Windows 7)*), run as `NT AUTHORITY\SYSTEM`, with the same
`powershell.exe` line. It runs at the next policy refresh.

## 6. Removing the agent

Taking a computer out of the GPO's scope uninstalls nothing. Plan a shutdown
script (*Shutdown*) or an immediate task:

```powershell
& 'C:\Program Files\Tiai\tiai-agent.exe' uninstall   # stops the service then deletes it
Remove-Item 'C:\Program Files\Tiai' -Recurse -Force
Remove-Item 'C:\ProgramData\Tiai' -Recurse -Force    # token, fallback identity, queue, logs
Remove-Item 'HKLM:\SOFTWARE\Tiai' -Recurse -Force
```

`uninstall` **only** deletes the service registration: the binary,
`C:\ProgramData\Tiai` and the registry values stay in place, hence the
following lines. This is intentional — for a simple update, you precisely want
to keep the token and the local queue.

Note that purging `C:\ProgramData\Tiai` does not necessarily give the computer
a new identity: the anchor is the SMBIOS UUID, `agent_id` being only a
fallback. On real hardware the computer therefore comes back with the same
`machine_uuid` — with no consequence, since enrollment is idempotent on the
server side.

## Notes

- **ARM64 computers**: the script does not choose the architecture. Use a
  second GPO with a WMI filter
  (`SELECT * FROM Win32_Processor WHERE Architecture = 12`) pointing to the
  `windows-arm64` binary.
- **Signing**: releases are signed (Authenticode) when the repository holds
  the code signing certificate, see [DEPLOYMENT.en.md](../../DEPLOYMENT.en.md)
  § "Signing the agent". Without it, the binary ships unsigned: no impact
  here (the service is started by the SCM, not by a double-click), but
  SmartScreen warns during manual tests. Signed or not, `-ExpectedHash`
  remains the control that matters here: the integrity of the binary is checked
  on each computer against a value that only the GPO carries — the signature
  says who produced it, the hash that it is exactly the one the GPO chose.
