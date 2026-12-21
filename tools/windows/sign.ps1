<#
.SYNOPSIS
Signs Windows files with the owner's code-signing certificate and checks each signature (roadmap 8.8).

.DESCRIPTION
The certificate comes from two environment variables, which .github/workflows/windows-package.yml sets from the
protected windows-signing environment's secrets: WINDOWS_SIGNING_PFX_BASE64, the PFX file in Base64, and
WINDOWS_SIGNING_PASSWORD, its password. The workflow requires both when signing is enabled, and Inno Setup calls it as the sign tool
"studio" for Setup and its uninstaller (studio.iss). Each file gets a SHA-256 signature with an RFC 3161 time stamp,
from WINDOWS_SIGNING_TIMESTAMP_URL or else DigiCert's or Sectigo's public server, and must then pass
"signtool verify /pa".

The PFX is imported with a SecureString password into the current user's personal certificate store, with a
non-exportable private key. SignTool receives only the signing certificate's thumbprint. The script refuses to
replace an existing certificate in the store and removes the imported certificates, private keys and temporary
PFX in finally. Windows PowerShell 5.1 and PowerShell 7 both run it; build_installer.ps1 has Inno Setup start it
with the PowerShell that runs the build.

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
# CI signing uses the installed Windows SDK, never a program supplied by the bundle or found on PATH.
if (-not $signtool -and $env:GITHUB_ACTIONS -ne 'true') {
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
$pfx = Join-Path $folder 'certificate.pfx'
$store = 'Cert:\CurrentUser\My'
$toRemove = @()
$securePassword = ConvertTo-SecureString -String $password -AsPlainText -Force
try {
    [IO.File]::WriteAllBytes($pfx, [Convert]::FromBase64String($certificate))
    # Inspect before importing so cleanup can never remove a pre-existing certificate or its key.
    $pfxData = Get-PfxData -FilePath $pfx -Password $securePassword
    $thumbprints = @((@($pfxData.EndEntityCertificates) + @($pfxData.OtherCertificates)) |
        Where-Object { $_ } | Select-Object -ExpandProperty Thumbprint -Unique)
    if (-not $thumbprints.Count) { throw 'The PFX holds no certificates.' }
    foreach ($thumbprint in $thumbprints) {
        if (Test-Path -LiteralPath (Join-Path $store $thumbprint)) {
            throw 'The PFX includes a certificate already in the current user personal store. Use a clean signing runner.'
        }
    }
    $toRemove = $thumbprints
    $imported = @(Import-PfxCertificate -FilePath $pfx -Password $securePassword -CertStoreLocation $store)
    $signers = @($imported | Where-Object { $_.HasPrivateKey })
    if ($signers.Count -ne 1 -or $signers[0].Thumbprint -notin $toRemove) {
        throw 'The PFX must have exactly one signing certificate with a private key.'
    }
    $thumbprint = $signers[0].Thumbprint
    Remove-Item -LiteralPath $pfx -Force
    # SignTool needs the certificate in the store, not the original credentials in its process environment.
    Remove-Item Env:WINDOWS_SIGNING_PFX_BASE64, Env:WINDOWS_SIGNING_PASSWORD
    foreach ($file in $Path) {
        $file = (Resolve-Path -LiteralPath $file).Path
        $signed = $false
        # Each time-stamp server is tried in turn, three times over, as one may not answer for a while
        foreach ($attempt in 1..3) {
            if ($attempt -gt 1) {
                Start-Sleep -Seconds (10 * ($attempt - 1))
            }
            foreach ($server in $servers) {
                $code = Invoke-SignTool sign /fd SHA256 /td SHA256 /tr $server /s My /sha1 $thumbprint `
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
    try {
        # Also remove entries if Import-PfxCertificate failed after creating some of them.
        foreach ($thumbprint in $toRemove) {
            $entry = Join-Path $store $thumbprint
            if (Test-Path -LiteralPath $entry) {
                if ((Get-Item -LiteralPath $entry).HasPrivateKey) {
                    Remove-Item -LiteralPath $entry -DeleteKey
                } else {
                    Remove-Item -LiteralPath $entry
                }
            }
        }
    } finally {
        $securePassword.Dispose()
        # Direct calls run in the workflow's shell, which still needs the two variables for Inno Setup.
        $env:WINDOWS_SIGNING_PFX_BASE64 = $certificate
        $env:WINDOWS_SIGNING_PASSWORD = $password
        if (Test-Path -LiteralPath $pfx) { Remove-Item -LiteralPath $pfx -Force }
        Remove-Item -LiteralPath $folder -Force
        if (Test-Path -LiteralPath $folder) { throw "Could not delete the decoded certificate in $folder." }
    }
}
