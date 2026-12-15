#Requires -Version 5.1
<#
.SYNOPSIS
    Signs the manifest of a Tiai deployment package (method B).

.DESCRIPTION
    The console builds the manifest of a package of files: the name and
    SHA-256 hash of each file, the installation and uninstallation command
    lines. This script signs it on YOUR computer, with a code signing
    certificate whose private key never leaves this
    computer (certificate store, smart card...). The Tiai server only sees
    the signature: even compromised, it cannot forge one.

    Computers run a signed package only if the SHA-256 thumbprint of the
    certificate is in the DeploySigners value (HKLM\SOFTWARE\Tiai), set
    by GPO. The script displays this thumbprint.

    Before signing, the script displays what the manifest makes computers run:
    read it again. Signing means allowing the computers to run it as SYSTEM.

.PARAMETER Manifest
    The .tiai-manifest.json file downloaded from the package page
    ("Download the manifest" button).

.PARAMETER CertificateThumbprint
    Thumbprint (the one certmgr displays, SHA-1) of the certificate to use,
    if there are several in the store. Looked up in CurrentUser\My then
    LocalMachine\My, among the code signing certificates whose private
    key is available.

.PARAMETER Output
    Signature file produced. By default: <manifest>.sig.json, to upload
    on the package page ("Upload the signature").

.PARAMETER Force
    Signs without asking for confirmation (automation).

.PARAMETER ShowThumbprint
    Writes nothing: only displays the SHA-256 thumbprint of the certificate, to
    copy into the GPO (DeploySigners).

.EXAMPLE
    .\Sign-TiaiPackage.ps1 -Manifest .\Client-PRONOTE-2026.2.8.tiai-manifest.json

.EXAMPLE
    .\Sign-TiaiPackage.ps1 -ShowThumbprint
#>
[CmdletBinding(DefaultParameterSetName = 'Sign')]
param(
    [Parameter(Mandatory = $true, ParameterSetName = 'Sign', Position = 0)]
    [string] $Manifest,

    [string] $CertificateThumbprint,

    [Parameter(ParameterSetName = 'Sign')]
    [string] $Output,

    [Parameter(ParameterSetName = 'Sign')]
    [switch] $Force,

    [Parameter(Mandatory = $true, ParameterSetName = 'Show')]
    [switch] $ShowThumbprint
)

$ErrorActionPreference = 'Stop'

function Get-SigningCertificate {
    param([string] $Thumbprint)
    $all = @()
    foreach ($store in 'Cert:\CurrentUser\My', 'Cert:\LocalMachine\My') {
        $all += @(Get-ChildItem -Path $store -CodeSigningCert -ErrorAction SilentlyContinue |
            Where-Object { $_.HasPrivateKey -and $_.NotAfter -gt (Get-Date) })
    }
    if ($Thumbprint) {
        $wanted = ($Thumbprint -replace '[^0-9A-Fa-f]', '').ToUpperInvariant()
        $all = @($all | Where-Object { $_.Thumbprint -eq $wanted })
    }
    if ($all.Count -eq 0) {
        throw "No usable code signing certificate (private key present, not expired)$(if ($Thumbprint) { " with thumbprint $Thumbprint" })."
    }
    if ($all.Count -gt 1) {
        $list = ($all | ForEach-Object { "  $($_.Thumbprint)  $($_.Subject)  (expires $($_.NotAfter.ToString('yyyy-MM-dd')))" }) -join "`n"
        throw "Several possible certificates: specify -CertificateThumbprint.`n$list"
    }
    return $all[0]
}

function Get-Sha256Thumbprint {
    param($Certificate)
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        return ([BitConverter]::ToString($sha.ComputeHash($Certificate.RawData))).Replace('-', '')
    }
    finally {
        $sha.Dispose()
    }
}

$cert = Get-SigningCertificate -Thumbprint $CertificateThumbprint
$sha256 = Get-Sha256Thumbprint -Certificate $cert

if ($PSCmdlet.ParameterSetName -eq 'Show') {
    Write-Host "Certificate: $($cert.Subject)"
    Write-Host "Expires    : $($cert.NotAfter.ToString('yyyy-MM-dd'))"
    Write-Host ''
    Write-Host 'SHA-256 thumbprint to put in DeploySigners (GPO):'
    Write-Host $sha256
    return
}

$path = (Resolve-Path -LiteralPath $Manifest).Path
# The signature covers these exact bytes: read and sign them as they are,
# never a re-serialised copy.
$bytes = [System.IO.File]::ReadAllBytes($path)
$doc = [System.Text.Encoding]::UTF8.GetString($bytes) | ConvertFrom-Json
if ($doc.format -ne 'tiai-package-1') {
    throw "This file is not a Tiai package manifest (format '$($doc.format)')."
}

# What is shown below is what is signed: a control character (ESC, CR, a
# C1 code) in a name or an argument could move the cursor and erase a line,
# and show a command other than the one the computers will run (audit S25).
# Refused outright, before anything is displayed.
#
# With them what Unicode offers for the same trick (audit T38): characters
# that reorder what is displayed, or that show nothing at all. The server
# refuses the same set (_CONTROL, backend/app/api/routes/packages.py), and a
# test of the backend keeps the two equal - but the manifest signed here is
# a file, which may not have come from the server:
#   U+00AD          soft hyphen
#   U+061C          Arabic letter mark
#   U+200B-U+200F   zero-width space, joiners, left-to-right/right-to-left marks
#   U+2028-U+202E   line and paragraph separators, bidirectional embeddings
#   U+2060-U+206F   word joiner, invisible operators, bidirectional isolates
#   U+FEFF          byte order mark / zero-width no-break space
#   U+E0000-U+E007F tag characters: a surrogate pair in a .NET string, U+DB40
#                   then U+DC00-U+DC7F
# Letters written right to left are not refused. Written as \uXXXX escapes of
# the .NET regular expression: this file stays pure ASCII.
$ForbiddenCharacters = '[\x00-\x1F\x7F-\x9F\u00AD\u061C\u200B-\u200F\u2028-\u202E\u2060-\u206F\uFEFF]|\uDB40[\uDC00-\uDC7F]'
function Assert-NoControl {
    param([string]$Label, $Value)
    foreach ($v in @($Value)) {
        if ($null -ne $v -and "$v" -match $ForbiddenCharacters) {
            throw "Control or invisible character in ${Label}: manifest refused, nothing was signed."
        }
    }
}
Assert-NoControl 'the name' $doc.name
Assert-NoControl 'the version' $doc.version
foreach ($f in $doc.files) { Assert-NoControl 'a file name' $f.name }
foreach ($s in @($doc.install, $doc.uninstall)) {
    if ($s) {
        Assert-NoControl 'the file to run' $s.run
        Assert-NoControl 'the arguments' $s.args
    }
}

# An installation that has msiexec remove a product takes off what it was sent
# to install: every computer refuses it (agent deploy.MsiExecRemoves), and so
# does the server (manifest.msiexec_removal). The same rule on the three
# sides, the pattern kept equal to the server's by a backend test:
#   - each argument is split on whitespace: msiexec parses its command line
#     itself, and may read "/qn /x {code}" passed as one argument as two;
#   - each piece is rid of one pair of surrounding double quotes;
#   - it removes when it starts with /x or /uninstall (either prefix, whatever
#     is glued to it: "/x{code}") or with REMOVE= ("/i {code} REMOVE=ALL" is
#     the other documented way to uninstall), in ASCII letters of either case.
# -cmatch and both cases spelled out: -match folds case by the rules of the
# current culture (under tr-TR, "I" is not the capital of "i"), msiexec does
# not.
$MsiExecRemoval = '^[/-]([xX]|[uU][nN][iI][nN][sS][tT][aA][lL][lL])|^[rR][eE][mM][oO][vV][eE]='
if ($doc.install -and $doc.install.run -ceq 'msiexec') {
    foreach ($a in @($doc.install.args)) {
        if ($null -eq $a) { continue }
        # \x1C-\x1F: whitespace for the server and the agent, not for \s.
        foreach ($piece in ("$a" -split '[\s\x1C-\x1F]+')) {
            $p = $piece
            # Compared as characters: String.StartsWith would compare by the
            # culture's rules.
            if ($p.Length -ge 2 -and $p[0] -eq [char]34 -and $p[$p.Length - 1] -eq [char]34) {
                $p = $p.Substring(1, $p.Length - 2)
            }
            if ($p -cmatch $MsiExecRemoval) {
                throw "The installation starts an uninstallation (msiexec /x, /uninstall or REMOVE=, argument ""$a""): manifest refused, nothing was signed. Put this command in the package's uninstallation."
            }
        }
    }
}

function Format-Step {
    param($Step)
    if (-not $Step) { return '(none)' }
    $parts = @($Step.args | ForEach-Object { if ($_ -match '\s|^$') { '"' + $_ + '"' } else { $_ } })
    return "$($Step.run) $($parts -join ' ')".Trim()
}

Write-Host ''
Write-Host "Package         : $($doc.name) $($doc.version)"
Write-Host "Identifier      : $($doc.package_id)"
Write-Host 'Files           :'
foreach ($f in $doc.files) {
    Write-Host ("  {0}  ({1:N0} bytes)  SHA-256 {2}" -f $f.name, $f.size, $f.sha256)
}
Write-Host "Installation    : $(Format-Step $doc.install)"
Write-Host "Uninstallation  : $(Format-Step $doc.uninstall)"
Write-Host "Success codes   : $($doc.success_codes -join ', ')"
Write-Host "Certificate     : $($cert.Subject)"
Write-Host ''

if (-not $Force) {
    $answer = Read-Host 'Sign this package? Computers that approve this certificate will run these commands as SYSTEM. (y/N)'
    if ($answer -notmatch '^(o|oui|y|yes)$') {
        Write-Host 'Aborted: nothing was signed.'
        exit 1
    }
}

$hash = [System.Security.Cryptography.HashAlgorithmName]::SHA256
$rsa = [System.Security.Cryptography.X509Certificates.RSACertificateExtensions]::GetRSAPrivateKey($cert)
if ($rsa) {
    $signature = $rsa.SignData($bytes, $hash, [System.Security.Cryptography.RSASignaturePadding]::Pkcs1)
    $algorithm = 'rsa-pkcs1-sha256'
}
else {
    $ecdsa = [System.Security.Cryptography.X509Certificates.ECDsaCertificateExtensions]::GetECDsaPrivateKey($cert)
    if (-not $ecdsa) {
        throw 'Certificate key is neither RSA nor ECDSA: not supported.'
    }
    # .NET returns r||s (IEEE P1363); the server and the agent accept it.
    $signature = $ecdsa.SignData($bytes, $hash)
    $algorithm = 'ecdsa-sha256'
}

if (-not $Output) {
    # Client-PRONOTE-2026.2.8.tiai-manifest.json -> Client-PRONOTE-2026.2.8.sig.json
    $Output = ($path -replace '(\.tiai-manifest)?\.json$', '') + '.sig.json'
}

$document = [ordered]@{
    format      = 'tiai-signature-1'
    algorithm   = $algorithm
    signature   = [Convert]::ToBase64String($signature)
    certificate = [Convert]::ToBase64String($cert.RawData)
} | ConvertTo-Json
[System.IO.File]::WriteAllText($Output, $document, (New-Object System.Text.UTF8Encoding $false))

Write-Host "Signature written: $Output"
Write-Host 'Upload it on the package page, "Upload the signature" button.'
Write-Host ''
Write-Host 'SHA-256 thumbprint of the certificate (DeploySigners value of the GPO):'
Write-Host $sha256
