#Requires -Version 5.1
<#
.SYNOPSIS
    Installs or updates the Tiai agent (Windows service). GPO startup script.

.DESCRIPTION
    Designed for Computer Configuration -> Policies -> Windows Settings ->
    Scripts (Startup), hence run by LocalSystem at every startup.

    Idempotent: compares the binary on the share with the installed one (hash),
    copies it only if it differs, reapplies the HKLM\SOFTWARE\Tiai values (a
    GPO change is therefore written at the next boot), then makes sure the
    service is running. A computer already up to date is done in a few tens of ms.

    The agent reads the registry only when its service starts: a value
    written while the service is already running (the normal case at boot, the
    service starting before the script) only takes effect at the next start of
    the service -- except when the script replaces the binary, since it then
    restarts the service after writing the registry.

    This script is not published with the releases: it is copied by hand to
    the share. Put the new version there BEFORE adding to the GPO a
    parameter it introduces: PowerShell rejects an unknown parameter
    before the first line of the script, without writing anything to deploy.log,
    and no computer is then installed or updated.

    No config.yaml is generated: the agent tolerates its absence and configures
    itself from the registry and its defaults. The only mandatory setting
    is ApiBaseURL.

    The per-computer token (DPAPI, token.dat) and the enrolment are handled by
    the agent itself at first start: nothing to do here.

.PARAMETER SourceExe
    UNC path of the reference binary, e.g.
    \\natimai.local\NETLOGON\Tiai\tiai-agent.exe
    The share must be readable by "Domain Computers" (the script runs under
    the machine account, not under the user account).

.PARAMETER ApiBaseUrl
    URL of the Tiai server, written to HKLM\SOFTWARE\Tiai\ApiBaseURL.

.PARAMETER EnrollmentSecret
    Shared enrolment secret. If left empty, the script looks for an
    "enrollment-secret.txt" file next to SourceExe -- preferable, because
    GPO script parameters are stored in scripts.ini (SYSVOL), readable
    by any authenticated user.

.PARAMETER ExpectedHash
    Expected SHA-256 of the binary (the one published in the release's SHA256SUMS.txt).
    When set, the script REFUSES to install a binary from the share that does not
    carry it: without it, write access to the share is enough to have
    anything run as SYSTEM on the whole fleet at the next startup.
    The pin lives in the GPO parameters, which only a domain admin
    changes -- tampering with the binary is therefore no longer enough. To update at
    every new release, together with the binary put on the share.

.PARAMETER Location
    Location of the computer, as free text ("Lycee de Tamanui"), written to
    HKLM\SOFTWARE\Tiai\Location. A GPO linked to a site's OU sets it on
    all its computers. Left empty, the registry value is not touched.
    To remove a location set earlier, pass -ClearLocation.

.PARAMETER ClearLocation
    Writes an empty Location, which removes the location (including one from a
    config.yaml: in the registry, it is the presence of the value that counts).

.PARAMETER ReportSessionUsername
    Reporting of the NAME of the signed-in user ('true' / 'false'). The presence
    of a session is reported in all cases; only the name is affected.
    Left empty, the registry value is not touched and the agent applies its
    default (enabled). Personal data: see the "User session" section
    of the agent README.

.PARAMETER AllowInsecureHttp
    Accepts an http:// ApiBaseUrl ('true' / 'false' here; 1 / 0 in the
    MSI's ALLOWINSECUREHTTP property), written as a DWORD to
    HKLM\SOFTWARE\Tiai\AllowInsecureHTTP. Without it, a recent agent refuses
    an http:// URL: the enrolment secret and then the token would travel in
    clear text. Its service then stays "running" but does not contact
    the server; it writes so to agent.log and rereads its configuration
    every 1 to 15 minutes, and this script reports it in deploy.log (WARN).
    Reserved for the direct HTTP port of a test network.
    Left empty, the registry value is not touched and the agent applies its
    default (refusal); 'false' removes an authorisation set earlier -- an
    agent already running nevertheless carries on over http:// until the next
    start of its service.

.EXAMPLE
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File \\natimai.local\NETLOGON\Tiai\Install-TiaiAgent.ps1 -SourceExe \\natimai.local\NETLOGON\Tiai\tiai-agent.exe -ApiBaseUrl https://tiai.natimai.local

.EXAMPLE
    # GPO linked to a site's OU: each computer reports its location.
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File \\natimai.local\NETLOGON\Tiai\Install-TiaiAgent.ps1 -SourceExe \\natimai.local\NETLOGON\Tiai\tiai-agent.exe -ApiBaseUrl https://tiai.natimai.local -Location "Lycee de Tamanui"

.EXAMPLE
    # Fleet where the user's name must not be reported to the server.
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File \\natimai.local\NETLOGON\Tiai\Install-TiaiAgent.ps1 -SourceExe \\natimai.local\NETLOGON\Tiai\tiai-agent.exe -ApiBaseUrl https://tiai.natimai.local -ReportSessionUsername false
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string] $SourceExe,
    [Parameter(Mandatory = $true)][string] $ApiBaseUrl,
    [string] $ExpectedHash = '',
    [string] $EnrollmentSecret = '',
    [ValidateSet('INFO', 'DEBUG')][string] $LogLevel = 'INFO',
    [int]    $HeartbeatIntervalSeconds = 0,
    [int]    $TelemetryIntervalSeconds = 0,
    # Empty-string sentinel, not a boolean: 0 is a meaningful value
    # ("do not report the name"), so the -gt 0 idiom of the intervals does
    # not apply -- "false" must be told apart from "not specified".
    [ValidateSet('', 'true', 'false')][string] $ReportSessionUsername = '',
    # Same sentinel: 'false' must be able to remove an authorisation set earlier.
    [ValidateSet('', 'true', 'false')][string] $AllowInsecureHttp = '',
    [string] $Location = '',
    [switch] $ClearLocation,
    [string] $InstallDir = "$env:ProgramFiles\Tiai",
    [int]    $ShareTimeoutSeconds = 120
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$ServiceName = 'TiaiAgent'
$DataDir     = Join-Path $env:ProgramData 'Tiai'
$TargetExe   = Join-Path $InstallDir 'tiai-agent.exe'
$RegPath     = 'HKLM:\SOFTWARE\Tiai'
$LogPath     = Join-Path $DataDir 'deploy.log'

function Write-Log {
    param([string] $Message, [string] $Level = 'INFO')
    $line = '{0} [{1}] {2}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $Level, $Message
    Write-Host $line
    try { Add-Content -Path $LogPath -Value $line -Encoding utf8 } catch { }
}

function Invoke-Agent {
    # Calls the binary and turns a failure into an exception (native commands do not throw).
    param([string[]] $AgentArgs)
    $output = & $TargetExe @AgentArgs 2>&1
    if ($LASTEXITCODE -ne 0) {
        throw ("tiai-agent {0} failed (code {1}): {2}" -f ($AgentArgs -join ' '), $LASTEXITCODE, ($output -join ' '))
    }
    return $output
}

try {
    if (-not (Test-Path $DataDir)) { New-Item -ItemType Directory -Path $DataDir -Force | Out-Null }

    # --- 1. Wait for the share --------------------------------------------------
    # A startup script may start before the network is ready. The GPO
    # "Always wait for the network at computer startup and logon" remains the real
    # fix; this loop covers the rest (laptops, slow Wi-Fi).
    $deadline = (Get-Date).AddSeconds($ShareTimeoutSeconds)
    while (-not (Test-Path -LiteralPath $SourceExe)) {
        if ((Get-Date) -ge $deadline) {
            throw "Source not found after $ShareTimeoutSeconds s: $SourceExe"
        }
        Start-Sleep -Seconds 5
    }

    # --- 2. Does the binary need (re)copying? -----------------------------------
    $sourceHash = (Get-FileHash -LiteralPath $SourceExe -Algorithm SHA256).Hash

    # Pin: the binary on the share must carry the hash announced by the GPO.
    # The share is the weak link (anyone who writes to it deploys SYSTEM code on
    # the whole fleet); the pin moves the trust to the GPO parameters, which
    # only a domain admin changes. A failure leaves the computer on its
    # current binary: yesterday's agent is better than an unknown binary.
    if (-not [string]::IsNullOrWhiteSpace($ExpectedHash)) {
        if ($sourceHash -ne $ExpectedHash.Trim().ToUpperInvariant()) {
            throw ("The binary on the share does not carry the expected hash " +
                "(expected $($ExpectedHash.Trim()), found $sourceHash) -- installation refused.")
        }
    }

    $needsCopy  = $true
    if (Test-Path -LiteralPath $TargetExe) {
        $needsCopy = ((Get-FileHash -LiteralPath $TargetExe -Algorithm SHA256).Hash -ne $sourceHash)
    }

    $service = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue

    # Installation path moved (InstallDir changed): uninstall so as
    # not to leave the SCM pointing at the old exe.
    if ($null -ne $service) {
        $svcPath = (Get-CimInstance -ClassName Win32_Service -Filter "Name='$ServiceName'").PathName
        if ($svcPath -notlike "*$TargetExe*") {
            Write-Log "Service registered on another path ($svcPath) -> reinstalling." 'WARN'
            if ($service.Status -ne 'Stopped') { Stop-Service -Name $ServiceName -Force }
            if ($svcPath -match '^\s*"([^"]+)"') { $oldExe = $Matches[1] }
            else { $oldExe = ($svcPath -split '\s+')[0] }
            if (Test-Path -LiteralPath $oldExe) { & $oldExe uninstall | Out-Null }
            if ($null -ne (Get-Service -Name $ServiceName -ErrorAction SilentlyContinue)) {
                & sc.exe delete $ServiceName | Out-Null
            }
            # The deletion may stay "pending" while a handle is open.
            $wait = (Get-Date).AddSeconds(30)
            while ($null -ne (Get-Service -Name $ServiceName -ErrorAction SilentlyContinue) -and (Get-Date) -lt $wait) {
                Start-Sleep -Seconds 2
            }
            $service = $null
        }
    }

    if ($needsCopy) {
        if ($null -ne $service -and $service.Status -ne 'Stopped') {
            Write-Log 'New binary: stopping the service before replacing it.'
            Stop-Service -Name $ServiceName -Force
        }
        if (-not (Test-Path $InstallDir)) { New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null }

        # The SCM reports "Stopped" as soon as the service declares it, not when
        # the process has exited: the lock on the image can survive
        # a few tens of ms, and Windows then refuses the overwrite.
        for ($try = 1; $try -le 5; $try++) {
            try {
                Copy-Item -LiteralPath $SourceExe -Destination $TargetExe -Force
                break
            }
            catch {
                if ($try -ge 5) { throw }
                Write-Log "Copy refused (attempt $try/5): $($_.Exception.Message)" 'WARN'
                Start-Sleep -Milliseconds 500
            }
        }
        Write-Log "Binary deployed ($($sourceHash.Substring(0,12))...) to $TargetExe."
    }

    # --- 3. Registry settings (take precedence over the YAML) -------------------
    if (-not (Test-Path $RegPath)) { New-Item -Path $RegPath -Force | Out-Null }
    Set-ItemProperty -Path $RegPath -Name 'ApiBaseURL' -Value $ApiBaseUrl -Type String
    Set-ItemProperty -Path $RegPath -Name 'LogLevel'   -Value $LogLevel   -Type String

    if ([string]::IsNullOrWhiteSpace($EnrollmentSecret)) {
        $secretFile = Join-Path (Split-Path -Parent $SourceExe) 'enrollment-secret.txt'
        if (Test-Path -LiteralPath $secretFile) {
            $EnrollmentSecret = (Get-Content -LiteralPath $secretFile -Raw).Trim()
        }
    }
    if (-not [string]::IsNullOrWhiteSpace($EnrollmentSecret)) {
        Set-ItemProperty -Path $RegPath -Name 'EnrollmentSecret' -Value $EnrollmentSecret -Type String
    }
    if ($HeartbeatIntervalSeconds -gt 0) {
        Set-ItemProperty -Path $RegPath -Name 'HeartbeatIntervalSeconds' -Value $HeartbeatIntervalSeconds -Type DWord
    }
    if ($TelemetryIntervalSeconds -gt 0) {
        Set-ItemProperty -Path $RegPath -Name 'TelemetryIntervalSeconds' -Value $TelemetryIntervalSeconds -Type DWord
    }
    if (-not [string]::IsNullOrWhiteSpace($ReportSessionUsername)) {
        $reportName = if ($ReportSessionUsername -eq 'true') { 1 } else { 0 }
        Set-ItemProperty -Path $RegPath -Name 'ReportSessionUsername' -Value $reportName -Type DWord
    }
    if (-not [string]::IsNullOrWhiteSpace($AllowInsecureHttp)) {
        $allowHttp = if ($AllowInsecureHttp -eq 'true') { 1 } else { 0 }
        Set-ItemProperty -Path $RegPath -Name 'AllowInsecureHTTP' -Value $allowHttp -Type DWord
    }
    # An http:// ApiBaseUrl without authorisation: the service will run, but
    # the agent (published after v1.1.0) will not contact the server. It
    # repeats so in agent.log; said here too, deploy.log being the log people
    # read after a deployment. Not fatal: the rest of the script (service, ACL)
    # still applies, and the agent resumes on its own as soon as the value arrives.
    # The test is on the registry value, not on the parameter: it may
    # have been set by an earlier run or by a GPO preference,
    # and the agent reads it as "different from 0". A missing value makes
    # the read fail, hence the try.
    if ($ApiBaseUrl.Trim() -like 'http://*') {
        $httpAllowed = $false
        try {
            $httpAllowed = ((Get-ItemProperty -Path $RegPath -Name 'AllowInsecureHTTP' -ErrorAction Stop).AllowInsecureHTTP -ne 0)
        }
        catch { $httpAllowed = $false }
        if (-not $httpAllowed) {
            Write-Log "ApiBaseUrl uses http:// and AllowInsecureHTTP is not set (1) in the registry: the service will run, but an agent published after v1.1.0 will not contact the server (see agent.log). Switch to https://, or add -AllowInsecureHttp true (test network only)." 'WARN'
        }
    }
    # The location: value present = it counts, empty = removed. Hence
    # the explicit switch to clear it, rather than writing an empty string
    # every time the parameter is not supplied.
    if (-not [string]::IsNullOrWhiteSpace($Location)) {
        Set-ItemProperty -Path $RegPath -Name 'Location' -Value $Location.Trim() -Type String
    }
    elseif ($ClearLocation) {
        Set-ItemProperty -Path $RegPath -Name 'Location' -Value '' -Type String
    }

    # No config.yaml to generate: the agent tolerates its absence and configures
    # itself entirely from the values above + its defaults.

    # --- 3a. Lock down access ---------------------------------------------------
    # HKLM\SOFTWARE is readable by any authenticated user by default: the
    # enrolment secret would be readable there from any session. Same
    # problem for ProgramData\Tiai (token.dat, logs). DACL reduced to
    # SYSTEM + Administrators, in SDDL with the well-known SIDs (SY/BA) --
    # never group names, which are localised differently from one Windows to another.
    # Applied only if needed: the test is on the allowed principals
    # (not on the SDDL string, which Windows reorders when read back), so nothing
    # is logged at the startup of a computer that is already hardened.
    function Test-TiaiAclTight {
        param($Acl)
        if (-not $Acl.AreAccessRulesProtected) { return $false }
        $allowed = @('S-1-5-18', 'S-1-5-32-544')  # SYSTEM, BUILTIN\Administrators
        foreach ($ace in $Acl.GetAccessRules($true, $true, [System.Security.Principal.SecurityIdentifier])) {
            if ($allowed -notcontains $ace.IdentityReference.Value) { return $false }
        }
        return $true
    }
    try {
        if (-not (Test-TiaiAclTight (Get-Acl -Path $RegPath))) {
            $newAcl = New-Object System.Security.AccessControl.RegistrySecurity
            $newAcl.SetSecurityDescriptorSddlForm('D:P(A;CI;KA;;;SY)(A;CI;KA;;;BA)')
            Set-Acl -Path $RegPath -AclObject $newAcl
            Write-Log 'ACL of HKLM\SOFTWARE\Tiai restricted to SYSTEM + Administrators.'
        }
        if (-not (Test-TiaiAclTight (Get-Acl -Path $DataDir))) {
            $newAcl = New-Object System.Security.AccessControl.DirectorySecurity
            $newAcl.SetSecurityDescriptorSddlForm('D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)')
            Set-Acl -Path $DataDir -AclObject $newAcl
            Write-Log "ACL of $DataDir restricted to SYSTEM + Administrators."
        }
    }
    catch {
        # A failed hardening must not deprive the fleet of its agent;
        # the ERROR line makes it visible in deploy.log.
        Write-Log "Could not harden the ACLs: $($_.Exception.Message)" 'ERROR'
    }

    # --- 4. Service --------------------------------------------------------------
    if ($null -eq (Get-Service -Name $ServiceName -ErrorAction SilentlyContinue)) {
        Invoke-Agent @('install') | Out-Null
        Write-Log "Service $ServiceName installed."
    }
    else {
        # Reapplies automatic start and restart on failure to a service
        # already installed: computers set up by an earlier version still
        # carry "restart, restart, NOTHING", and the SCM repeats the last action.
        # Three failures on the same day therefore left the service stopped there
        # until a human restarted it by hand, with the startup type
        # still shown as Automatic. As WARN and not fatal: an earlier
        # binary does not know the subcommand yet.
        try { Invoke-Agent @('repair') | Out-Null }
        catch { Write-Log "Service settings not reapplied: $($_.Exception.Message)" 'WARN' }
    }
    Set-Service -Name $ServiceName -StartupType Automatic

    $service = Get-Service -Name $ServiceName
    if ($service.Status -ne 'Running') {
        Start-Service -Name $ServiceName
        Write-Log "Service $ServiceName started."
    } elseif (-not $needsCopy) {
        Write-Log 'Already up to date and running, nothing to do.'
    }

    exit 0
}
catch {
    Write-Log $_.Exception.Message 'ERROR'
    exit 1
}
finally {
    # Safety net, and it covers the scenario that cost the most: the
    # script stops the service to replace its binary, then a later
    # step fails (registry, ACL, permissions), the catch logs and exits --
    # and the computer spends the day without an agent, service stopped, with nothing
    # on screen to report it. Whatever happened above, we start it again.
    try {
        $svc = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue
        if ($null -ne $svc -and $svc.Status -ne 'Running') {
            Start-Service -Name $ServiceName
            Write-Log "Service $ServiceName restarted (safety net)."
        }
    }
    catch {
        Write-Log "Could not restart ${ServiceName}: $($_.Exception.Message)" 'ERROR'
    }
}
