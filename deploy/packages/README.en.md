# Software deployment — user guide

*Version française : [README.md](README.md)*

Tia'i installs and uninstalls software on the computers from the console,
in three ways:

| Way | For what | What is authoritative on the computer |
|---|---|---|
| **winget** | Common software from the Microsoft repository: Firefox, Chrome, 7-Zip, VLC, LibreOffice, Adobe Reader… | The GPO turns winget on for the computer. winget downloads the installer and checks its hash. |
| **Signed package** (method B) | Everything else: a `.exe` or a `.msi` with its command line, and accompanying files (a `.iss` answer file, a licence file…). | The package is signed by **your** certificate, which the GPO approves. |
| **Approved publisher** (method A, fallback) | A `.exe` signed by its publisher, when you do not want to or cannot sign it yourself (e.g. Pronote, signed by INDEX EDUCATION SAS). | The GPO approves the publisher's name, and Windows validates the file's signature. |

All three are **off by default**. As long as no GPO opens them, a computer
refuses any installation and writes so in the command's result. The Tia'i
server cannot change anything about that: this is intentional. The computer
only runs what **your domain** has approved, even if the server were
compromised.

---

## 1. Enabling on the computers (GPO)

All the values are set in `HKLM\SOFTWARE\Tiai`, the key that the agent already
protects (SYSTEM and Administrators only). In the computers' GPO:
**Computer Configuration → Preferences → Windows Settings → Registry →
New → Registry Item**, hive `HKEY_LOCAL_MACHINE`, key `SOFTWARE\Tiai`.

| Value | Type | Content |
|---|---|---|
| `DeployWinget` | `REG_DWORD` | `1` turns winget on. Absent or `0`: off. |
| `DeployWingetAllow` | `REG_MULTI_SZ` | *Optional.* The only allowed winget identifiers, one per line: `Mozilla.Firefox`, or a prefix ending in `*` (`Mozilla.*`). Absent: the whole winget repository is allowed. |
| `DeploySigners` | `REG_MULTI_SZ` | Method B: the **SHA-256 thumbprint** of each certificate whose signature is accepted, one per line (see § 2). |
| `DeployPublishers` | `REG_MULTI_SZ` | Method A: the **signer name** of each approved publisher, one per line, as the installer's *Digital Signatures* tab shows it (e.g. `INDEX EDUCATION SAS`). |
| `DeployMethodAMaxGB` | `REG_DWORD` | *Optional.* Method A: total size, in GiB, that an unsigned manifest may announce (8 by default, from 1 to 1,024). Beyond that, the agent refuses before any download; a larger package must be signed (method B). Keep the server's `PACKAGE_METHOD_A_MAX_GB` at the same value: the server and the console then refuse the deployment themselves, instead of letting it fail on each computer. |
| `DeployCacheMaxGB` | `REG_DWORD` | *Optional.* Total space, in GiB, of the package folders under `C:\ProgramData\Tiai\packages` (16 by default, from 1 to 1,024). When the service starts and before each download, the agent removes the oldest folders beyond this cap, never that of the package in progress, and logs each removal in `agent.log`. An unusable value is reported in the log and the default applies. |

The agent rereads these values for each command: an applied GPO (`gpupdate`)
takes effect at the next deployment, without restarting the service.

> **One GPO per scope, if needed.** Since the values are per computer, you can
> turn winget on only in the computer rooms, or approve a publisher only on the
> student-services office's computers, by linking the GPO to the right OU.

### Method A: finding the publisher's name

Right-click the installer → *Properties* → **Digital Signatures** tab: the
*Name of signer* column gives the name to enter in `DeployPublishers`, for
example `INDEX EDUCATION SAS` for
`Install_PRNclient_FR_2026.2.8_win64.exe`. The same name appears in the
console, next to the uploaded file ("signed by …").

A file without a *Digital Signatures* tab is not signed: method A is closed to
it, you have to go through method B.

### Method B: preparing the signing certificate

You need a **code signing** certificate whose private key you hold, on the
computer you will sign from. The internal CA's one that already signs the
agent will do (DEPLOYMENT.en.md, "Signing the agent"), as will a dedicated
certificate, ideally on a smart card or token.

To read its SHA-256 thumbprint to put in `DeploySigners`:

```powershell
.\Sign-TiaiPackage.ps1 -ShowThumbprint
```

The script looks for the certificate in your store (`CurrentUser\My`, then
`LocalMachine\My`). If it finds several, add
`-CertificateThumbprint <certmgr thumbprint>`.

> **Why SHA-256 and not the thumbprint shown by certmgr?** certmgr shows a
> SHA-1 thumbprint. For a trust anchor, that is too weak: it is known how to
> forge two certificates with the same SHA-1. The script shows the right value.

When the certificate is renewed, add the new thumbprint to `DeploySigners`
**before** signing with it, then remove the old one once the packages have
been re-signed.

---

## 2. Creating a package in the console

**Packages** menu (permission `package:write` to create, `package:read` to
view). **New package** button.

### A winget package

1. Choose **winget**, give a name ("Firefox") and the **exact identifier**,
   as `winget search firefox` shows it: `Mozilla.Firefox`.
2. On the package page, optional: a specific version (empty = the latest),
   and the **name in the inventory**, used to count the equipped computers
   (by default, the package name).

That's all. The package is ready.

### A file package: the Pronote example

1. **Prepare the silent installation.** Pronote installs without asking
   anything by replaying an answer file: run the installer once in recording
   mode on a test computer (Index Éducation's procedure, "silent installation
   of the clients"), and retrieve the `.iss` file it produces.
2. **New package → Files**, name "Client PRONOTE", version
   "2026.2.8".
3. On the package page, **upload** the installer
   `Install_PRNclient_FR_2026.2.8_win64.exe` and the answer file, for
   example `ClientPRONOTE.iss`. The console shows "signed by INDEX EDUCATION
   SAS" next to the installer.
4. Fill in the **definition**:
   - *File to run to install*: the installer;
   - *Installation arguments*: `-s -f1"{dir}\ClientPRONOTE.iss"`.
     `{dir}` stands for the folder where the computer put the files. The
     arguments go **directly** to the installer, never to a `cmd.exe`;
   - *Name in the inventory*: `PRONOTE`;
   - *Accepted exit codes*: `0, 3010, 1641` (3010 and 1641 mean
     "succeeded, restart required").
5. **Save.** When the package is complete, the "Not deployable yet" notice
   disappears.

**A `.msi`** does not run by itself: choose `msiexec` as the *file to run*,
with the arguments `/i "{dir}\application.msi" /qn /norestart`. The package
must then be **signed** (method B): method A only trusts a publisher's
`.exe`, and `msiexec` would accept any MSI.

**Uninstallation** (optional): a file of the package with its arguments,
or `msiexec` with `/x {product-code} /qn /norestart`. With method A, only the
`msiexec /x {product code}` form is accepted, and the agent rebuilds the
arguments itself. Conversely, an **installation** through `msiexec` that
uninstalls is refused by the console, the signing script and the agent:
put that command in the uninstallation. Any argument that starts with `/x` or
`/uninstall` (or `-x`, `-uninstall`, whatever the case, including when stuck
to its value: `/x{product-code}`) or with `REMOVE=` is read as an
uninstallation — `msiexec /i {product-code} REMOVE=ALL` uninstalls just as
much. The rule reads **each word** of an argument, quotes removed: an argument
`/qn /x {product-code}` entered in one piece is refused as well. The downside
of this caution: a file whose name contains a space followed by `-x…`
("`mon appli -x64.msi`") makes the installation be refused — rename it
(`mon-appli-x64.msi`).

### Signing the package (method B)

Recommended whenever possible, even for a publisher's installer: the
signature covers **the command line and each file**, `.iss` included.
Method A, for its part, only vouches for the installer.

With method A, the files that come with the installer can only be
**data** (`.iss`, `.ini`, `.xml`, `.cab`…): the agent refuses an unsigned
package that puts next to the executable a file that Windows could load or
run from that folder (`.dll`, `.ocx`, `.cpl`, `.sys`, `.manifest`, `.local`,
`.config`, another `.exe`, `.msi`, `.mst`, script, and the modules that an
installer's engine loads by name: `.bpl`, `.pyd`, `.xll`, `.node`, `.rll`,
`.wsc`, `.sct`…). Such a package must be signed (method B). Before each run,
the agent also removes from the package folder everything the manifest does
not name.

These method A rules — loadable files refused, folder cleaned,
uninstallation limited to `msiexec /x {product code}` — are enforced **by the
computer's agent**: they only protect a computer once its agent has been
updated to a version that knows them.

| Rule | Agent |
|---|---|
| Refusal of `.dll`, `.ocx`, `.cpl`, `.sys`, `.manifest`, `.local`, `.config`, another `.exe`, `.msi`, `.mst`, scripts; folder cleaned; uninstallation limited to `msiexec /x {product code}` | v1.2.0 or later |
| Refusal of modules loaded by name: `.bpl`, `.pyd`, `.xll`, `.node`, `.rll`, `.wsc`, `.sct` | v1.2.1 or later |
| Size cap of an unsigned package (`DeployMethodAMaxGB`, § 1) | v1.2.1 or later |
| Installation through `msiexec` that uninstalls (`/x`, `/uninstall`, `REMOVE=`, alone or in the middle of an argument) refused (methods A and B); download space bounded (`DeployCacheMaxGB`, § 1) | v1.2.1 or later |

Roll out the updated agent to the fleet before relying on method A.

1. Package page, *Computers’ trust* card: **Download the
   manifest**. It is a readable JSON file, which describes exactly what the
   computers will run.
2. On your own computer, sign:
   ```powershell
   .\Sign-TiaiPackage.ps1 -Manifest .\Client-PRONOTE-2026.2.8.tiai-manifest.json
   ```
   The script shows the files and the commands, asks for confirmation, then
   writes `Client-PRONOTE-2026.2.8.sig.json`.
3. **Upload the signature** on the package page. The console checks it and
   shows "Signed by …" with the certificate's thumbprint.

**Any change** to the command line or the files changes the manifest and
**cancels the signature**: the console reports it, you just need to download
the manifest again and re-sign.

---

## 3. Deploying

You need the **risky commands** permission (`risky_command:execute`) in
addition to `package:read`: installing software changes the computer
durably.

- **On one computer**: the computer's page → **Software** button → choose the
  package, *Install* or *Uninstall*.
- **On a selection**: computer list, tick computers (or filter on a room, then
  tick all) → **Install software**.
- **On a site or the whole fleet**: package page → **Deploy** → *One
  location* or *The whole fleet*.

An account confined to some locations (Groups page) only deploys to its own
computers, even when it chooses "The whole fleet".

The computer receives the command at its next contact (about one minute, if it
is on), downloads the files, checks their hash and the trust, runs the
installation, then reruns the inventory. A computer that is off receives it
when it starts up, as long as the command has not expired.

### Tracking

The package page's **Deployments** card lists each targeted computer, its
status (*Pending*, *Delivered*, *Running*, *Succeeded*, *Failed*, *Expired*)
and the result: the trust method used, "Restart required" where applicable, or
the reason for a refusal. The **Present, according to the inventory, on N
computer(s)** line counts the computers whose inventory shows the software.

Restarts are **never** automatic: the computer's *Restart the computer*
command remains separate.

### Common refusals, and what to do

| Command result | Cause | Remedy |
|---|---|---|
| "deployment not enabled on this computer" | No `Deploy*` value on the computer | The GPO is not linked to its OU, or `gpupdate` has not run |
| "winget not enabled on this computer" | `DeployWinget` absent or set to 0 | GPO |
| "winget identifier … missing from DeployWingetAllow" | Allow list set, identifier missing | Add the identifier to the GPO |
| "winget missing from this computer" | App Installer not installed (LTSC, Windows Server) | Use a file package |
| "signing certificate not approved on this computer" | Thumbprint missing from `DeploySigners` | GPO; watch out for certificate renewal |
| "publisher … not approved on this computer" | Name missing from `DeployPublishers` | GPO, with the exact signer name |
| "signature … refused by Windows" | File tampered with, certificate revoked or expired without a timestamp | Download the installer again from the publisher |
| "… returned code 1618" | Another Windows installation was in progress | Try again later |
| "… returned code 1603" | Failure of the installer itself | Test the silent installation by hand on a computer |

---

## 4. Retiring a package

**Retire** takes a package out of the catalogue: it can no longer be installed,
but it can still be uninstalled and its history is kept. **Return to the
catalogue** puts it back.

## 5. Server side

The files are stored on the `packages` Docker volume, one file per
SHA-256 hash, and served only to the computers that have an open command on
the package. This volume is not in the PostgreSQL dump: back it up along with
the database, or keep the original installers so you can upload them again.
Settings: `PACKAGES_DIR`, `PACKAGE_MAX_BYTES` (2 GiB by default; Caddy's limit
on the upload route is kept slightly above), `PACKAGE_METHOD_A_MAX_GB` (8, to
be kept equal to the computers' `DeployMethodAMaxGB`),
`PACKAGE_MAX_CONCURRENT_DOWNLOADS` (20) — see DEPLOYMENT.en.md, § "Software
deployment".
