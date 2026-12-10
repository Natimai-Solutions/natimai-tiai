#Requires -Version 5.1
<#
.SYNOPSIS
    Builds the Tia'i agent MSI locally (the counterpart of the `msi` job of
    .github/workflows/release.yml).

.DESCRIPTION
    Compiles the Go binary if none is supplied, installs the `wix` tool
    (.NET tool) and its Util extension if they are missing, then produces
    dist/tiai-agent-windows-<arch>.msi - the same name as the release, without the
    version: it is in the binary and in the package.

    Prerequisites: Go (if -AgentExe is absent) and the .NET SDK (for `dotnet tool`).

.PARAMETER Version
    Full version (e.g. 0.3.0 or 0.0.0-dev.abc123). Injected into the binary
    if it is compiled here; only the numeric part is used as the MSI version.

.PARAMETER Arch
    amd64 (default) or arm64.

.PARAMETER AgentExe
    Already compiled tiai-agent.exe binary. If omitted, `go build` is run
    in agent/ for the requested architecture.

.EXAMPLE
    .\build.ps1 -Version 0.3.0
    .\build.ps1 -Version 0.3.0 -Arch arm64 -AgentExe ..\..\dist\tiai-agent-windows-arm64.exe
#>
[CmdletBinding()]
param(
    [string] $Version = '0.0.0-dev.local',
    [ValidateSet('amd64', 'arm64')][string] $Arch = 'amd64',
    [string] $AgentExe = '',
    [string] $OutDir = ''
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
if ([string]::IsNullOrWhiteSpace($OutDir)) { $OutDir = Join-Path $repoRoot 'dist' }
if (-not (Test-Path $OutDir)) { New-Item -ItemType Directory -Path $OutDir -Force | Out-Null }

# Windows Installer only accepts a numeric x.y.z version: any pre-release
# suffix is cut off (0.0.0-dev.abc123 -> 0.0.0). The full version
# lives in the binary (ldflags) and in the file name.
$msiVersion = ($Version -split '-')[0]
if ($msiVersion -notmatch '^\d+\.\d+\.\d+$') {
    throw "Invalid MSI version '$msiVersion' (expected numeric x.y.z, taken from '$Version')."
}

# --- 1. Binary ----------------------------------------------------------------
if ([string]::IsNullOrWhiteSpace($AgentExe)) {
    $AgentExe = Join-Path $OutDir "tiai-agent-windows-$Arch.exe"
    Write-Host "Compiling the agent ($Arch) -> $AgentExe"
    Push-Location (Join-Path $repoRoot 'agent')
    try {
        $env:GOOS = 'windows'; $env:GOARCH = $Arch; $env:CGO_ENABLED = '0'
        go build -trimpath -ldflags "-s -w -X tiai/agent/internal/agent.Version=$Version" -o $AgentExe .
        if ($LASTEXITCODE -ne 0) { throw "go build failed (code $LASTEXITCODE)." }
    }
    finally {
        Pop-Location
        Remove-Item Env:GOOS, Env:GOARCH, Env:CGO_ENABLED -ErrorAction SilentlyContinue
    }
}
if (-not (Test-Path -LiteralPath $AgentExe)) { throw "Binary not found: $AgentExe" }

# --- 2. WiX tool ----------------------------------------------------------------
# Same pinned version as the `msi` job of release.yml: the extension must
# match the CLI exactly (otherwise WIX0144), and the `wix7` eulaId accepted
# below is specific to this major version.
$wixToolVersion = '7.0.0'

if ($null -eq (Get-Command wix -ErrorAction SilentlyContinue)) {
    Write-Host "Installing WiX $wixToolVersion (global dotnet tool)..."
    dotnet tool install --global wix --version $wixToolVersion
    if ($LASTEXITCODE -ne 0) { throw 'Could not install wix.' }
    $env:Path = "$env:Path;$env:USERPROFILE\.dotnet\tools"
}
$wixInstalled = ((wix --version) -split '\+')[0]
if ($wixInstalled -ne $wixToolVersion) {
    Write-Host "WiX $wixInstalled present -> aligning on $wixToolVersion..."
    dotnet tool update --global wix --version $wixToolVersion
    if ($LASTEXITCODE -ne 0) { throw "Could not update wix to $wixToolVersion." }
}

# WiX v7: the "Open Source Maintenance Fee" EULA (https://wixtoolset.org/osmf/)
# must be accepted once per user - otherwise every command
# (extension add, build) fails with WIX7015.
wix eula accept wix7
if ($LASTEXITCODE -ne 0) { throw "Could not accept the WiX EULA (wix7)." }

if (-not ((wix extension list --global) -match ([regex]::Escape("WixToolset.Util.wixext $wixToolVersion")))) {
    wix extension add --global "WixToolset.Util.wixext/$wixToolVersion"
    if ($LASTEXITCODE -ne 0) { throw "Could not add the WixToolset.Util.wixext extension." }
}

# --- 3. MSI ---------------------------------------------------------------------
$wixArch = if ($Arch -eq 'amd64') { 'x64' } else { 'arm64' }
$msiPath = Join-Path $OutDir "tiai-agent-windows-$Arch.msi"

wix build (Join-Path $PSScriptRoot 'Package.wxs') `
    -ext "WixToolset.Util.wixext/$wixToolVersion" `
    -arch $wixArch `
    -d "ProductVersion=$msiVersion" `
    -d "AgentExe=$AgentExe" `
    -o $msiPath
if ($LASTEXITCODE -ne 0) { throw "wix build failed (code $LASTEXITCODE)." }

Write-Host "MSI generated: $msiPath (MSI version $msiVersion, binary $Version)"
