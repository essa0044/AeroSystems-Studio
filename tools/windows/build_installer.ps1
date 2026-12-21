<#
.SYNOPSIS
Builds the Windows installer from a frozen "AeroSystems Studio" folder with Inno Setup (roadmap 8.8).

.DESCRIPTION
Finds the command-line compiler of Inno Setup 6.3 or later, ISCC.exe, and prints its version. Then it compiles
studio.iss with Studio's version and the build number. It installs nothing: on a computer without Inno Setup, install
it from https://jrsoftware.org/isdl.php first.

When WINDOWS_SIGNING_PFX_BASE64 and WINDOWS_SIGNING_PASSWORD are both set, sign.ps1 signs Setup and its uninstaller
as Inno Setup writes them. When neither is set, the installer stays unsigned and the script says so. One without the
other is an error. The last line of output is the installer's path.

.EXAMPLE
pwsh -File tools\windows\build_installer.ps1 -Source "dist\AeroSystems Studio" -Version 0.4.0 -Build 0 -OutputDir dist
#>
param(
    [Parameter(Mandatory = $true)] [string] $Source,
    [Parameter(Mandatory = $true)] [string] $Version,
    [Parameter(Mandatory = $true)] [int] $Build,
    [Parameter(Mandatory = $true)] [string] $OutputDir,
    [string] $Name = ''
)

$ErrorActionPreference = 'Stop'
if ($Version -notmatch '^\d+\.\d+\.\d+$') {
    throw "The installer needs Studio's version as MAJOR.MINOR.PATCH, not $Version."
}
if ($Build -lt 0 -or $Build -gt 65535) {
    throw "A Windows version number holds a build number from 0 to 65535, not $Build."
}
if (-not $Name) {
    $Name = "AeroSystems-Studio-$Version-windows-x64-setup"
}
$Source = (Resolve-Path -LiteralPath $Source).Path
if (-not (Test-Path -LiteralPath (Join-Path $Source 'AeroSystems Studio.exe'))) {
    throw "$Source holds no AeroSystems Studio.exe: freeze tools\windows\studio.spec first."
}
New-Item -ItemType Directory -Path $OutputDir -Force | Out-Null
$OutputDir = (Resolve-Path -LiteralPath $OutputDir).Path

$haveCertificate = [bool] $env:WINDOWS_SIGNING_PFX_BASE64
$havePassword = [bool] $env:WINDOWS_SIGNING_PASSWORD
$protectedSigning = $env:GITHUB_ACTIONS -eq 'true' -and ($haveCertificate -or $havePassword)
# The newest installed Inno Setup. CI signing uses only the machine installation; local and unsigned builds
# can also find a user's own installation or a compiler on PATH.
$locations = @("${env:ProgramFiles(x86)}\Inno Setup*\ISCC.exe", "$env:ProgramFiles\Inno Setup*\ISCC.exe")
if (-not $protectedSigning) { $locations += "$env:LOCALAPPDATA\Programs\Inno Setup*\ISCC.exe" }
$compiler = Get-ChildItem -ErrorAction SilentlyContinue -Path $locations |
    Sort-Object { $_.VersionInfo.ProductVersion -as [version] } -Descending |
    Select-Object -First 1 -ExpandProperty FullName
if (-not $compiler -and -not $protectedSigning) {
    $command = Get-Command ISCC.exe -ErrorAction SilentlyContinue
    if ($command) {
        $compiler = $command.Source
    }
}
if (-not $compiler) {
    throw 'Inno Setup 6.3 or later is not installed here. Install it from https://jrsoftware.org/isdl.php.'
}
Write-Host "Inno Setup $((Get-Item -LiteralPath $compiler).VersionInfo.ProductVersion) at $compiler"

$arguments = @(
    "/DAppVersion=$Version",
    "/DBuildNumber=$Build",
    "/DSourceDir=$Source",
    "/DOutputDir=$OutputDir",
    "/DOutputBaseName=$Name"
)
if ($haveCertificate -and $havePassword) {
    # The sign tool "studio" of studio.iss: sign.ps1, in the PowerShell that runs this script. Inno Setup replaces $q
    # with a quote and $f with the quoted file to sign, and passes on the environment with the certificate.
    $shell = (Get-Process -Id $PID).Path
    $signer = Join-Path $PSScriptRoot 'sign.ps1'
    $arguments += '/DSign=1'
    $arguments += ('/Sstudio=$q{0}$q -NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File $q{1}$q $f' -f
        $shell, $signer)
    Write-Host 'Setup and its uninstaller are signed with the certificate in WINDOWS_SIGNING_PFX_BASE64.'
}
elseif ($haveCertificate -or $havePassword) {
    throw 'Signing needs both WINDOWS_SIGNING_PFX_BASE64 and WINDOWS_SIGNING_PASSWORD, or neither.'
}
else {
    Write-Host 'Signing skipped: WINDOWS_SIGNING_PFX_BASE64 and WINDOWS_SIGNING_PASSWORD are not set, so the installer and its uninstaller are unsigned.'
}

& $compiler @arguments (Join-Path $PSScriptRoot 'studio.iss') | Out-Host
if ($LASTEXITCODE -ne 0) {
    throw "Inno Setup could not compile the installer ($LASTEXITCODE)."
}
$setup = Join-Path $OutputDir "$Name.exe"
if (-not (Test-Path -LiteralPath $setup)) {
    throw "Inno Setup wrote no $setup."
}
Write-Output $setup
