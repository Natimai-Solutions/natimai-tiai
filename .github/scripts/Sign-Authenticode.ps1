<#
.SYNOPSIS
    Signs Windows files (Authenticode) in the release pipeline.

.DESCRIPTION
    Called by .github/workflows/release.yml on the Windows runner, twice:
    on the .exe files before the MSI embeds them (the installed service is then
    signed too), then on the .msi files themselves.

    The certificate comes from the repository secrets:
      SIGNING_CERT_PFX_BASE64  code signing certificate + private key,
                               PFX export encoded in base64;
      SIGNING_CERT_PASSWORD    password of the PFX (empty if it has none).
    and the timestamp server, optional, from a repository variable:
      SIGNING_TIMESTAMP_URL    RFC 3161 server (default: DigiCert).

    Timestamping is not a refinement: without it, a signature stops being
    valid on the day the certificate expires, and so does every binary already
    deployed with it. With it, it stays valid forever - it proves that the file
    was signed while the certificate was valid.

    With no certificate configured, the script does nothing (code 0) and says so: the
    binaries go out unsigned, as before, and the GPO script's `-ExpectedHash`
    remains the integrity check. To make it an error, the repository
    variable REQUIRE_SIGNING=true makes an unsigned tagged release fail.

.PARAMETER Path
    Files to sign.

.EXAMPLE
    ./.github/scripts/Sign-Authenticode.ps1 -Path dist/tiai-agent-windows-amd64.exe
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string[]] $Path
)

$ErrorActionPreference = 'Stop'

if (-not $env:SIGNING_CERT_PFX_BASE64) {
    if ($env:REQUIRE_SIGNING -eq 'true' -and $env:GITHUB_REF_TYPE -eq 'tag') {
        Write-Output '::error title=Signing required::REQUIRE_SIGNING=true but the SIGNING_CERT_PFX_BASE64 secret is missing.'
        exit 1
    }
    Write-Output '::warning title=Unsigned binaries::SIGNING_CERT_PFX_BASE64 secret missing: files published without an Authenticode signature.'
    exit 0
}

# signtool ships with the Windows SDK of the runner image; take the
# most recent installed version rather than a fixed path that would break at the
# next update of the image.
$signtool = Get-ChildItem "${env:ProgramFiles(x86)}\Windows Kits\10\bin\*\x64\signtool.exe" -ErrorAction SilentlyContinue |
    Where-Object { $_.Directory.Parent.Name -match '^\d+(\.\d+)+$' } |
    Sort-Object { [version]$_.Directory.Parent.Name } -Descending |
    Select-Object -First 1
if (-not $signtool) {
    throw 'signtool.exe not found: Windows SDK missing from this runner image.'
}
Write-Output "signtool : $($signtool.FullName)"

$timestampUrl = if ($env:SIGNING_TIMESTAMP_URL) { $env:SIGNING_TIMESTAMP_URL } else { 'http://timestamp.digicert.com' }
$pfx = Join-Path $env:RUNNER_TEMP 'tiai-signing.pfx'

try {
    [IO.File]::WriteAllBytes($pfx, [Convert]::FromBase64String($env:SIGNING_CERT_PFX_BASE64))
    # Loading the PFX here, before signtool, gives a readable error on a
    # wrong password or an export without a private key - and the expected
    # thumbprint for the final check.
    $cert = New-Object System.Security.Cryptography.X509Certificates.X509Certificate2(
        $pfx, $env:SIGNING_CERT_PASSWORD)
    if (-not $cert.HasPrivateKey) {
        throw 'The PFX does not contain a private key: export the certificate again with its key.'
    }
    Write-Output "Certificate: $($cert.Subject) (thumbprint $($cert.Thumbprint), expires $($cert.NotAfter.ToString('yyyy-MM-dd')))"

    $passwordArgs = if ($env:SIGNING_CERT_PASSWORD) { @('/p', $env:SIGNING_CERT_PASSWORD) } else { @() }

    foreach ($file in $Path) {
        if (-not (Test-Path $file)) { throw "File to sign not found: $file" }

        # Public timestamp servers have transient failures: three spaced-out
        # attempts before declaring the release failed.
        $signed = $false
        for ($attempt = 1; $attempt -le 3 -and -not $signed; $attempt++) {
            & $signtool.FullName sign /f $pfx @passwordArgs /fd SHA256 `
                /tr $timestampUrl /td SHA256 `
                /d "Tia'i - fleet management agent" `
                /du 'https://github.com/Natimai-Solutions/natimai-tiai' `
                $file
            if ($LASTEXITCODE -eq 0) {
                $signed = $true
            } elseif ($attempt -lt 3) {
                Write-Output "Signing of $file failed (attempt $attempt/3), retrying in 15 s..."
                Start-Sleep -Seconds 15
            }
        }
        if (-not $signed) { throw "Could not sign: $file" }

        # No `signtool verify /pa`: with a certificate from the internal CA, the
        # root is not trusted on the runner and the chain check
        # would fail wrongly. We check what depends on us: the file does carry
        # a signature from THIS certificate, and a timestamp.
        $sig = Get-AuthenticodeSignature -FilePath $file
        if (-not $sig.SignerCertificate -or $sig.SignerCertificate.Thumbprint -ne $cert.Thumbprint) {
            throw "Signature missing or from another certificate on $file (status: $($sig.Status))."
        }
        if (-not $sig.TimeStamperCertificate) {
            throw "Signature without a timestamp on $file."
        }
        Write-Output "Signed: $file (local status: $($sig.Status))"
    }
}
finally {
    Remove-Item $pfx -Force -ErrorAction SilentlyContinue
}
