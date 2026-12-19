<#
.SYNOPSIS
Signs Windows files with the owner's code-signing certificate and checks each signature (roadmap 8.8).

.DESCRIPTION
The certificate comes from two environment variables, which .github/workflows/windows-package.yml sets from the
repository secrets of the same names: WINDOWS_SIGNING_PFX_BASE64, the PFX file in Base64, and WINDOWS_SIGNING_PASSWORD,
its password. The workflow calls this script only when both secrets exist, and Inno Setup calls it as the sign tool
"studio" for Setup and its uninstaller (studio.iss). Each file gets a SHA-256 signature with an RFC 3161 time stamp,
from WINDOWS_SIGNING_TIMESTAMP_URL or else DigiCert's or Sectigo's public server, and must then pass
"signtool verify /pa".

The decoded certificate exists only while the script runs, in a new folder that it deletes before it ends, even after
an error. Nothing here prints either secret. Windows PowerShell 5.1 and PowerShell 7 both run it; build_installer.ps1
has Inno Setup start it with the PowerShell that runs the build. Windows PowerShell 5.1 cannot pass a password that
holds a double quote to signtool, so give such a password to PowerShell 7.

.EXAMPLE
powershell -NoProfile -ExecutionPolicy Bypass -File tools\windows\sign.ps1 "dist\AeroSystems Studio\AeroSystems Studio.exe"
#>
param(
    [Parameter(Mandatory = $true, ValueFromRemainingArguments = $true)]
    [string[]] $Path
)

$ErrorActionPreference = 'Stop'
$certificate = $env:WINDOWS_SIGNING_PFX_BASE64
$password = $env:WINDOWS_SIGNING_PASSWORD
if (-not $certificate -or -not $password) {
    throw 'Signing needs both WINDOWS_SIGNING_PFX_BASE64 and WINDOWS_SIGNING_PASSWORD.'
}
$servers = @('http://timestamp.digicert.com', 'http://timestamp.sectigo.com')
if ($env:WINDOWS_SIGNING_TIMESTAMP_URL) {
    $servers = @($env:WINDOWS_SIGNING_TIMESTAMP_URL)
}

# The newest signtool of the Windows SDK, as the GitHub runner images and Visual Studio install it
$signtool = $null
if (${env:ProgramFiles(x86)}) {
    $kits = Join-Path ${env:ProgramFiles(x86)} 'Windows Kits\10\bin'
    $signtool = Get-ChildItem -LiteralPath $kits -Directory -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -as [version] } |
        Sort-Object { [version] $_.Name } -Descending |
        ForEach-Object { Join-Path $_.FullName 'x64\signtool.exe' } |
        Where-Object { Test-Path -LiteralPath $_ } |
        Select-Object -First 1
}
if (-not $signtool) {
    $command = Get-Command signtool.exe -ErrorAction SilentlyContinue
    if ($command) { $signtool = $command.Source }
}
if (-not $signtool) {
    throw 'signtool.exe was not found. Install the Windows SDK.'
}

function Invoke-SignTool {
    # signtool reports a failure on stderr, which Windows PowerShell can turn into an error that stops this script
    # before it tries the next time-stamp server. Only signtool's exit code counts.
    $ErrorActionPreference = 'Continue'
    & $signtool @args | Out-Host
    return $LASTEXITCODE
}

$base = if ($env:RUNNER_TEMP) { $env:RUNNER_TEMP } else { [IO.Path]::GetTempPath() }
$folder = Join-Path $base ('studio-signing-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $folder | Out-Null
try {
    $pfx = Join-Path $folder 'certificate.pfx'
    [IO.File]::WriteAllBytes($pfx, [Convert]::FromBase64String($certificate))
    foreach ($file in $Path) {
        $file = (Resolve-Path -LiteralPath $file).Path
        $signed = $false
        # Each time-stamp server is tried in turn, three times over, as one may not answer for a while
        foreach ($attempt in 1..3) {
            if ($attempt -gt 1) {
                Start-Sleep -Seconds (10 * ($attempt - 1))
            }
            foreach ($server in $servers) {
                $code = Invoke-SignTool sign /fd SHA256 /td SHA256 /tr $server /f $pfx /p $password `
                    /d 'AeroSystems Studio' $file
                if ($code -eq 0) {
                    $signed = $true
                    break
                }
                Write-Host "Signing with the time stamp of $server failed (attempt $attempt)."
            }
            if ($signed) {
                break
            }
        }
        if (-not $signed) {
            throw "Could not sign $file."
        }
        if ((Invoke-SignTool verify /pa /all $file) -ne 0) {
            throw "The signature of $file does not verify."
        }
        Write-Host "Signed and verified $file"
    }
}
finally {
    Remove-Item -LiteralPath $folder -Recurse -Force -ErrorAction SilentlyContinue
    if (Test-Path -LiteralPath $folder) {
        throw "Could not delete the decoded certificate in $folder."
    }
}
