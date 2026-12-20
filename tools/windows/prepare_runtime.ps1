# Copy only release CRT files from the Visual Studio 2022 redistributable directory.
# The extension modules built with delvewheel import a second copy of msvcp140.dll
# under a private filename. Use the same unmodified Microsoft bytes for both.
param([Parameter(Mandatory = $true)][string] $Bundle)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath $Bundle).Path
$vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
$vs = & $vswhere -version '[17.0,18.0)' -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
if (-not $vs) { throw 'Visual Studio 2022 x64 C++ redist directory unavailable.' }
$release = Get-ChildItem -LiteralPath (Join-Path $vs 'VC\Redist\MSVC') -Directory |
    Where-Object { $_.Name -match '^14\.4[0-9]\.\d+$' } |
    Sort-Object { [version]$_.Name } -Descending | Select-Object -First 1
if (-not $release) { throw 'No Visual Studio 2022 14.4x runtime found.' }
$crt = Join-Path $release.FullName 'x64\Microsoft.VC143.CRT'
$names = @('msvcp140.dll', 'msvcp140_1.dll', 'msvcp140_2.dll', 'msvcp140_atomic_wait.dll',
           'msvcp140_codecvt_ids.dll', 'vcruntime140.dll', 'vcruntime140_1.dll')
$files = @(Get-ChildItem -LiteralPath $root -File -Recurse -Filter '*.dll' |
    Where-Object { $_.Name -match '^(msvcp|vcruntime|concrt|vccorlib)' })
if (-not $files) { throw 'No Visual C++ runtime files were collected.' }
$record = foreach ($file in $files) {
    $name = $file.Name -replace '^msvcp140-[a-f0-9]{32}\.dll$', 'msvcp140.dll'
    if ($name -notin $names) { throw "Review unexpected runtime $name" }
    $source = Join-Path $crt $name
    $info = (Get-Item -LiteralPath $source).VersionInfo
    if ($info.IsPreRelease -or $info.IsDebug -or $info.CompanyName -ne 'Microsoft Corporation') {
        throw "Expected a Microsoft release build for $name"
    }
    $hash = (Get-FileHash -LiteralPath $source).Hash
    Copy-Item -LiteralPath $source -Destination $file.FullName -Force
    if ((Get-FileHash -LiteralPath $file.FullName).Hash -ne $hash) { throw "CRT copy failed for $name" }
    [ordered]@{
        file = [IO.Path]::GetRelativePath($root, $file.FullName).Replace('\', '/')
        source = "VC/Redist/MSVC/$($release.Name)/x64/Microsoft.VC143.CRT/$name"
        version = $info.FileVersion
        sha256 = $hash
    }
}
$record | ConvertTo-Json -AsArray | Set-Content -LiteralPath (Join-Path $root 'licenses\Microsoft-runtime.json') -Encoding utf8
Write-Output "Verified $($files.Count) runtime files from Visual Studio 2022 MSVC $($release.Name)."
