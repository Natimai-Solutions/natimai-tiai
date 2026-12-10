# Agent MSI installer

*Version française : [README.md](README.md)*

Each release publishes, alongside the bare `.exe` files, an installer
`tiai-agent-windows-<arch>.msi` (`amd64` and `arm64`), built by the `msi` job
of [release.yml](../../.github/workflows/release.yml) from
[Package.wxs](Package.wxs) (WiX v4+). The name does not carry the version: it
is in the release tag and in the package itself ("Installed apps" shows it). It
opens up deployment by **GPO Software Installation** — impossible with a bare
`.exe` — and also serves as a clean manual installation (visible in
"Installed apps", standard update and uninstallation).

The [GPO startup script](../gpo/README.en.md) remains the recommended vector
for a fleet: it also handles updating the binary and (re)applying the settings
at each boot. The MSI is the alternative when an internal policy mandates
*Software Installation*, or to install a few computers by hand.

## What the package does

- copies `tiai-agent.exe` to `%ProgramFiles%\Tiai`;
- registers the **TiaiAgent** service (automatic start, restart on failure
  after 15 s, counter reset after 24 h — the same settings as
  `tiai-agent install`) and starts it;
- writes to `HKLM\SOFTWARE\Tiai` the values passed as properties (see
  below) — the ones the agent already reads on top of its optional
  `config.yaml`.

Enrollment (DPAPI token in `%ProgramData%\Tiai`) remains the agent's business
at first start: nothing to do on the installer side.

## Properties

All optional — a missing value writes nothing and the agent applies its
default or what the GPO has already set in the registry.

| Property | Registry value written | Format |
|---|---|---|
| `APIBASEURL` | `ApiBaseURL` | URL, e.g. `https://tiai.natimai.local` |
| `ENROLLMENTSECRET` | `EnrollmentSecret` | string (hidden in the MSI logs) |
| `LOGLEVEL` | `LogLevel` | `INFO` or `DEBUG` |
| `HEARTBEATINTERVALSECONDS` | `HeartbeatIntervalSeconds` | integer > 0 |
| `WUCOLLECTINTERVALSECONDS` | `WUCollectIntervalSeconds` | integer > 0 |
| `WUINSTALLTIMEOUTSECONDS` | `WUInstallTimeoutSeconds` | integer > 0 |
| `DEFENDERFULLSCANTIMEOUTSECONDS` | `DefenderFullScanTimeoutSeconds` | integer > 0 (default 28800 = 8 h) |
| `REPORTSESSIONUSERNAME` | `ReportSessionUsername` | `1` or `0` (not `true`/`false`) |
| `REPORTSOFTWARE` | `ReportSoftware` | `1` or `0` (`0` = hardware inventory only) |
| `REPORTLOCALADMINS` | `ReportLocalAdmins` | `1` or `0` — members of the local Administrators group (disabled if absent; account names, to be decided with the DPO (data protection officer)) |
| `REPORTWINGETPACKAGES` | `ReportWingetPackages` | `1` or `0` — winget packages and available version (disabled if absent) |
| `INVENTORYCOLLECTINTERVALSECONDS` | `InventoryCollectIntervalSeconds` | integer > 0 |
| `LOCATION` | `Location` | free text, e.g. `"Lycée de Tamanui"` — the computer's location, by which the console filters the fleet and the relayed wake picks a neighboring computer |
| `ALLOWINSECUREHTTP` | `AllowInsecureHTTP` | `1` or `0` (not `true`/`false`, which the GPO script takes) — `1` accepts an `APIBASEURL` with `http://` (direct HTTP port of a test network); absent, the agent refuses an `http://` URL: the service stays "Running" but does not contact the server, and writes so in `agent.log` |

```powershell
# Silent installation with configuration
msiexec /i tiai-agent-windows-amd64.msi /qn `
    APIBASEURL=https://tiai.natimai.local `
    ENROLLMENTSECRET=<secret>

# Diagnostics: verbose log
msiexec /i tiai-agent-windows-amd64.msi /qn /l*v install.log APIBASEURL=...
```

Without `APIBASEURL` (and no pre-existing registry value), the installation
succeeds anyway: the service starts, notices the missing URL, writes so in
`%ProgramData%\Tiai\agent.log` and **retries** (one minute, then further and
further apart up to a quarter of an hour). It therefore starts again on its own
as soon as the value is set — by GPO, for example — without waiting for a
computer restart.

Same behavior for an `APIBASEURL` with `http://` without `ALLOWINSECUREHTTP=1`:
the service runs, does not contact the server, and repeats in `agent.log`
`agent: cannot run yet (api_base_url … is http://…)` until the
`AllowInsecureHTTP` value is set or the URL is switched to `https://`.
Conversely, an agent that is working only rereads the registry when its
service starts: a value changed afterwards (removing the authorization, for
example) only takes effect at its next restart.

## Updating and uninstalling

- **Update**: install the MSI of the new version, without uninstalling
  anything (*major upgrade* — the old version is removed automatically,
  service stopped then restarted). The registry values and
  `%ProgramData%\Tiai` are **kept**: no need to pass the properties again.
- **Uninstallation**: `msiexec /x` (or "Installed apps"). The service and the
  program files are removed; `HKLM\SOFTWARE\Tiai` and `%ProgramData%\Tiai`
  (enrollment token, logs) are deliberately left in place — a reinstallation
  finds the computer as it was. Delete them by hand for a permanent removal.

## Deployment by GPO Software Installation

Assign the MSI **per computer** (Computer Configuration → Policies →
Software Settings → Software installation) from a share readable by
`Domain Computers`. Two ways to pass the configuration:

1. **Registry through GPO Preferences** (the simplest): deploy the bare MSI
   and push `ApiBaseURL` (and the rest) through Computer Configuration →
   Preferences → Windows Settings → Registry, key `HKLM\SOFTWARE\Tiai`. This is
   exactly what the startup script already does.
2. **MST transform**: GPO does not pass `msiexec` properties; to fix them in
   the deployment, create a `.mst` (Orca, InstEd, `wix msi`) that sets
   `APIBASEURL` & co., and attach it to the package in the GPO.

With each new version: replace the package in the GPO (*upgrade* of the old
one) — or prefer the startup script, which updates on its own.

## Building locally

```powershell
# Compiles the agent (Go required) then produces dist/tiai-agent-windows-amd64.msi
.\deploy\msi\build.ps1 -Version 0.3.0

# From an already compiled binary, for arm64
.\deploy\msi\build.ps1 -Version 0.3.0 -Arch arm64 -AgentExe .\dist\tiai-agent-windows-arm64.exe
```

The script installs the [`wix`](https://wixtoolset.org) tool (global dotnet
tool) and the `WixToolset.Util.wixext` extension if they are missing — pinned
version, identical to the CI's — and accepts the [WiX v7 OSMF
EULA](https://wixtoolset.org/osmf/) for the current user (mandatory since
August 2026, otherwise every `wix` command fails with WIX7015).

Note on versions: Windows Installer only accepts a numeric `x.y.z`
version — the suffix of a dev build (`0.0.0-dev.abc123`) is truncated for the
MSI, but the full version remains in the binary (`tiai-agent.exe version`).
