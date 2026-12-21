<#
.SYNOPSIS
Installs, upgrades and removes AeroSystems Studio with its installer, as docs/lab-deployment.md tells IT staff.

.DESCRIPTION
The deploy-installer job of .github/workflows/windows-package.yml runs this on a fresh Windows runner with the
installers and the ZIP that the build uploaded (roadmap 8.8). Run it only on a test computer without Studio: it
removes Studio at the end, and the folder "Lab Apps" that it makes on the system drive. In 64-bit PowerShell 7, as an
administrator:

 1. A silent install puts Studio under Program Files, with one Start menu shortcut for every user and one entry in
    Installed apps for this build. The program folder holds the ZIP's files, byte for byte, and the uninstaller, and
    the build's own package check passes on the installed executable. The check also reports where Studio keeps
    each user's files, which must be where the guide says. Users can change none of Studio's files and folders, and
    none of the folders above them.
 2. A user's settings and crash log are put there, as Studio writes them.
 3. The guide's removal command takes away the folder, the shortcut and the entry, and keeps the user's files.
 4. Users can change a new folder on the system drive, which is why the guide prepares a folder outside Program Files.
    The guide's command prepares "Lab Apps" there, and an older build, installed into a folder in it with /DIR=, is
    upgraded by this build's installer run without /DIR=. The upgrade stays in that folder with one entry for the new
    version, leaves no file of the older build behind and passes the package check, users can change none of it, and
    the user's files stay as they were.
 5. This build's installer, run with /DIR= and another folder in "Lab Apps", moves the entry and the shortcut there
    and leaves the first folder as it was. The check then deletes that folder, as the guide says to do to move Studio
    out of a folder that users could change.
 6. The quiet removal command that Installed apps keeps removes it from there, and keeps the user's files.

.EXAMPLE
pwsh -File tools\windows\deploy_check.ps1 -Setup .\AeroSystems-Studio-0.4.0-windows-x64-setup.exe `
    -OlderSetup .\deployment-check-older-build-setup.exe -Zip .\AeroSystems-Studio-0.4.0-windows-x64.zip `
    -Version 0.4.0.212 -OlderVersion 0.4.0.0
#>
param(
    [Parameter(Mandatory = $true)] [string] $Setup,
    # An installer of an older build, which this one must upgrade
    [Parameter(Mandatory = $true)] [string] $OlderSetup,
    # The portable ZIP of the same build, whose files the installed folder must hold
    [Parameter(Mandatory = $true)] [string] $Zip,
    # The versions that Installed apps shows: Studio's version and the build number, such as 0.4.0.212
    [Parameter(Mandatory = $true)] [string] $Version,
    [Parameter(Mandatory = $true)] [string] $OlderVersion,
    # The commit that the build's "Build information.txt" must name, when given
    [string] $Commit = '',
    [string] $Work = ''
)

$ErrorActionPreference = 'Stop'
if (-not [Environment]::Is64BitProcess) {
    throw 'Run this check in 64-bit PowerShell.'
}
Add-Type -AssemblyName System.IO.Compression.FileSystem
$Setup = (Resolve-Path -LiteralPath $Setup).Path
$OlderSetup = (Resolve-Path -LiteralPath $OlderSetup).Path
$Zip = (Resolve-Path -LiteralPath $Zip).Path
if (-not $Work) {
    $base = if ($env:RUNNER_TEMP) { $env:RUNNER_TEMP } else { [IO.Path]::GetTempPath() }
    $Work = Join-Path $base ("studio-deploy-check-" + [guid]::NewGuid().ToString("N"))
}
New-Item -ItemType Directory -Path $Work -Force | Out-Null
$Work = (Resolve-Path -LiteralPath $Work).Path

$appName = 'AeroSystems Studio'
$exeName = "$appName.exe"
$iss = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'studio.iss') -Raw
if ($iss -notmatch '#define AppId "([0-9A-F-]{36})"') {
    throw 'studio.iss names no AppId.'
}
$appId = $Matches[1]
if ($iss -notmatch '(?m)^AppPublisher=(.+?)\r?$') {
    throw 'studio.iss names no AppPublisher.'
}
$publisher = $Matches[1]
$entry = "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\{$appId}_is1"
$programFiles = if ($env:ProgramW6432) { $env:ProgramW6432 } else { $env:ProgramFiles }
$defaultFolder = Join-Path $programFiles $appName
# A folder outside Program Files, prepared as docs/lab-deployment.md says, and two folders that Setup makes in it
$labFolder = Join-Path $env:SystemDrive 'Lab Apps'
$chosenFolder = Join-Path $labFolder $appName
$movedFolder = Join-Path $labFolder "Moved\$appName"
# The permissions that the guide gives a folder outside Program Files: Administrators and SYSTEM full control and
# Users read and run, for the folder and everything in it, and nothing inherited from the drive
$protection = '/inheritance:r /grant:r "*S-1-5-32-544:(OI)(CI)F" "*S-1-5-18:(OI)(CI)F" "*S-1-5-32-545:(OI)(CI)RX"'
# The accounts that may change Studio, as in Program Files: Administrators, SYSTEM, TrustedInstaller, and the
# administrator who runs this check, whom Windows 10 and 11 make the owner of what they create
$trusted = @('S-1-5-32-544', 'S-1-5-18', 'S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464',
    [Security.Principal.WindowsIdentity]::GetCurrent().User.Value)
# The rights that change a file or a folder: write or append data, which in a folder add a file or a folder, write
# attributes or extended attributes, delete, delete what a folder holds, change the permissions or the owner, and the
# generic rights that include them
$changeRights = 0x2 -bor 0x4 -bor 0x10 -bor 0x100 -bor 0x40 -bor 0x10000 -bor 0x40000 -bor 0x80000 -bor
    0x10000000 -bor 0x40000000
# Windows lets every user add a folder to a drive's root. Nobody else may delete or rename one there, or change the
# root's permissions or owner.
$rootRights = 0x40 -bor 0x40000 -bor 0x80000 -bor 0x10000000
$shortcut = Join-Path $env:ProgramData "Microsoft\Windows\Start Menu\Programs\$appName.lnk"
# Each user's files, as docs/lab-deployment.md names them
$userSettings = Join-Path $env:APPDATA "$appName\settings.ini"
$userCrashLog = Join-Path $env:LOCALAPPDATA "$appName\crash.log"
$silent = @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART')
$kept = @{}

function Invoke-Silent([string] $FilePath, [string[]] $Arguments, [string] $What) {
    Write-Host "$What`: `"$FilePath`" $($Arguments -join ' ')"
    $started = Get-Date
    $process = Start-Process -FilePath $FilePath -ArgumentList $Arguments -PassThru -WindowStyle Hidden
    $null = $process.Handle  # keeps the exit code readable after the process ends
    if (-not $process.WaitForExit(600000)) {
        $process.Kill()
        throw "$What did not finish within 10 minutes."
    }
    if ($process.ExitCode -ne 0) {
        throw "$What returned exit code $($process.ExitCode)."
    }
    Write-Host ("$What finished in {0:N1} s." -f ((Get-Date) - $started).TotalSeconds)
}

function Install-Studio([string] $Installer, [string] $Name, [string[]] $Extra = @()) {
    $log = Join-Path $Work "$Name.log"
    Invoke-Silent $Installer ($silent + @(('/LOG="{0}"' -f $log)) + $Extra) $Name
    if (-not (Test-Path -LiteralPath $log)) {
        throw "Setup wrote no log at $log."
    }
}

function Get-AccountName([string] $Sid) {
    try {
        return ([Security.Principal.SecurityIdentifier] $Sid).Translate([Security.Principal.NTAccount]).Value
    }
    catch {
        return $Sid
    }
}

function Get-Changers([string] $Path, [long] $Rights = $changeRights) {
    # Each account other than $trusted that may change this file or folder, with the rights that let it, and the owner
    # if it is such an account, since an owner may always change the permissions
    $acl = Get-Acl -LiteralPath $Path
    $owner = $acl.GetOwner([Security.Principal.SecurityIdentifier]).Value
    if ($owner -notin $trusted) {
        "owned by $(Get-AccountName $owner)"
    }
    foreach ($rule in $acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier])) {
        # An entry that applies only to what a folder holds is checked there
        $inheritOnly = $rule.PropagationFlags -band [Security.AccessControl.PropagationFlags]::InheritOnly
        if ($rule.AccessControlType -ne 'Allow' -or $inheritOnly -or $rule.IdentityReference.Value -in $trusted) {
            continue
        }
        if ([long] $rule.FileSystemRights -band $Rights) {
            "$(Get-AccountName $rule.IdentityReference.Value) may $($rule.FileSystemRights)"
        }
    }
}

function Test-Protected([string] $Folder) {
    # As in Program Files, users may read and run Studio but change none of its files and folders, and none of the
    # folders above them, since a user who renames one of those can put a folder of their own in its place
    $items = @(Get-Item -LiteralPath $Folder -Force) + @(Get-ChildItem -LiteralPath $Folder -Recurse -Force)
    $found = @(foreach ($item in $items) { Get-Changers $item.FullName | ForEach-Object { "$($item.FullName): $_" } })
    $above = Split-Path -Parent $Folder
    while (Split-Path -Parent $above) {
        $found += @(Get-Changers $above | ForEach-Object { "$above`: $_" })
        $above = Split-Path -Parent $above
    }
    $found += @(Get-Changers $above $rootRights | ForEach-Object { "$above`: $_" })
    if ($found.Count) {
        throw ("Users can change Studio in $Folder`:`n" + (@($found | Select-Object -First 20) -join "`n"))
    }
    Write-Host "Users can change none of the $($items.Count) files and folders in $Folder, nor the folders above it."
}

function Test-NewFolderOnDrive {
    # Why the guide prepares a folder outside Program Files: users can change a new folder on the system drive
    $probe = Join-Path $env:SystemDrive ('studio-permission-probe-' + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $probe | Out-Null
    try {
        $found = @(Get-Changers $probe)
    }
    finally {
        Remove-Item -LiteralPath $probe -Force
    }
    if (-not $found.Count) {
        throw "Users cannot change a new folder on $env:SystemDrive here, as docs/lab-deployment.md says they can."
    }
    Write-Host "A new folder on $env:SystemDrive, without the guide's permissions: $($found -join '; ')"
}

function New-ProtectedFolder([string] $Folder) {
    # The guide's command for a folder outside Program Files, as a Command Prompt runs it. mkdir stops it if the folder
    # exists.
    $command = 'mkdir "{0}" && icacls "{0}" {1}' -f $Folder, $protection
    Write-Host "Prepare $Folder`: $command"
    $cmd = Join-Path $env:SystemRoot 'System32\cmd.exe'
    $process = [Diagnostics.Process]::Start([Diagnostics.ProcessStartInfo]::new($cmd, "/d /c `"$command`""))
    $process.WaitForExit()
    if ($process.ExitCode -ne 0) {
        throw "The guide's command could not prepare $Folder (exit code $($process.ExitCode))."
    }
}

function Get-Entries {
    # Every Installed apps entry named AeroSystems Studio, in the 64-bit and 32-bit views
    $roots = @(
        'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall',
        'HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall'
    )
    foreach ($root in $roots) {
        Get-ChildItem -LiteralPath $root -ErrorAction SilentlyContinue |
            Where-Object { $_.GetValue('DisplayName') -eq $appName }
    }
}

function Test-Entry([string] $Folder, [string] $Expected) {
    # One Installed apps entry, for this version in this folder, with a quiet removal command, and the shortcut
    $exe = Join-Path $Folder $exeName
    if (-not (Test-Path -LiteralPath $exe)) {
        throw "Studio is not at $exe."
    }
    $entries = @(Get-Entries)
    if ($entries.Count -ne 1) {
        throw "Installed apps lists $($entries.Count) entries for $appName instead of one."
    }
    $values = Get-ItemProperty -LiteralPath $entry
    if ($values.DisplayVersion -ne $Expected) {
        throw "Installed apps shows version $($values.DisplayVersion), not $Expected."
    }
    if ($values.Publisher -ne $publisher) {
        throw "Installed apps names the publisher $($values.Publisher), not $publisher."
    }
    if ($values.InstallLocation.TrimEnd('\') -ne $Folder) {
        throw "Installed apps places Studio in $($values.InstallLocation), not $Folder."
    }
    if (-not $values.QuietUninstallString) {
        throw 'Installed apps has no quiet removal command.'
    }
    $target = (New-Object -ComObject WScript.Shell).CreateShortcut($shortcut).TargetPath
    if ($target -ne $exe) {
        throw "The Start menu shortcut $shortcut opens '$target', not $exe."
    }
    Write-Host "Installed apps lists $appName $($values.DisplayVersion) in $Folder, with its shortcut."
}

function Get-Files([string] $Folder) {
    # Each file under a folder, by its path inside the folder, with its SHA-256
    $files = @{}
    $prefix = $Folder.TrimEnd('\').Length + 1
    foreach ($file in Get-ChildItem -LiteralPath $Folder -Recurse -File -Force) {
        $files[$file.FullName.Substring($prefix)] = (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash
    }
    return $files
}

function Test-SameFiles([string] $Folder) {
    # The program folder holds the ZIP's files, byte for byte, Setup's uninstaller and nothing else
    $installed = Get-Files $Folder
    foreach ($name in 'unins000.exe', 'unins000.dat') {
        if (-not $installed.ContainsKey($name)) {
            throw "Setup put no $name in $Folder."
        }
        $installed.Remove($name)
    }
    $missing = @($zipFiles.Keys | Where-Object { -not $installed.ContainsKey($_) } | Sort-Object)
    $extra = @($installed.Keys | Where-Object { -not $zipFiles.ContainsKey($_) } | Sort-Object)
    $changed = @($zipFiles.Keys | Where-Object { $installed.ContainsKey($_) -and $installed[$_] -ne $zipFiles[$_] } |
        Sort-Object)
    if ($missing.Count -or $extra.Count -or $changed.Count) {
        throw ("$Folder does not hold the ZIP's files.`nMissing: {0}`nNot in the ZIP: {1}`nDifferent: {2}" -f
            (@($missing | Select-Object -First 20) -join ', '), (@($extra | Select-Object -First 20) -join ', '),
            (@($changed | Select-Object -First 20) -join ', '))
    }
    Write-Host "$Folder holds the ZIP's $($zipFiles.Count) files, byte for byte, and the uninstaller."
}

function Test-Package([string] $Folder, [string] $Name) {
    # The build's own package check (tools/windows/package_smoke.py), away from any Python or Qt of this computer
    $run = Join-Path $Work "$Name working directory"
    New-Item -ItemType Directory -Path $run -Force | Out-Null
    $report = Join-Path $run 'smoke.txt'
    $names = 'PATH', 'PYTHONPATH', 'PYTHONHOME', 'QT_PLUGIN_PATH', 'QT_QPA_PLATFORM_PLUGIN_PATH', 'QT_QPA_PLATFORM',
        'AEROSTUDIO_SETTINGS'
    $saved = @{}
    foreach ($variable in $names) {
        $saved[$variable] = [Environment]::GetEnvironmentVariable($variable)
    }
    try {
        foreach ($variable in $names) {
            Remove-Item "Env:$variable" -ErrorAction SilentlyContinue
        }
        $env:PATH = "$env:SystemRoot\System32;$env:SystemRoot"
        $process = Start-Process -FilePath (Join-Path $Folder $exeName) -WorkingDirectory $run -PassThru `
            -WindowStyle Hidden -ArgumentList @('--package-smoke', ('"{0}"' -f $report))
        $null = $process.Handle
        if (-not $process.WaitForExit(120000)) {
            $process.Kill()
            throw "The installed Studio timed out ($Name)."
        }
    }
    finally {
        foreach ($variable in $names) {
            [Environment]::SetEnvironmentVariable($variable, $saved[$variable])
        }
    }
    if (-not (Test-Path -LiteralPath $report)) {
        throw "The installed Studio returned $($process.ExitCode) without a report ($Name)."
    }
    $lines = @(Get-Content -LiteralPath $report)
    $lines | Write-Host
    if ($process.ExitCode -ne 0) {
        throw "The installed Studio failed its package check ($($process.ExitCode))."
    }
    $reported = @{}
    foreach ($line in $lines) {
        if ($line -match '^(Settings file|Crash log): (.+)$') {
            $reported[$Matches[1]] = $Matches[2]
        }
    }
    if ($reported['Settings file'] -ne $userSettings) {
        throw "Studio keeps a user's settings in '$($reported['Settings file'])', not in $userSettings."
    }
    if ($reported['Crash log'] -ne $userCrashLog) {
        throw "Studio keeps a user's crash log in '$($reported['Crash log'])', not in $userCrashLog."
    }
}

function Test-Build([string] $Folder, [string] $Name) {
    # This build in the folder: the ZIP's files, the build and the commit, and the package check
    Test-SameFiles $Folder
    $information = Get-Content -LiteralPath (Join-Path $Folder 'Build information.txt')
    if ("Build $($Version.Split('.')[-1])" -notin $information) {
        throw "Build information.txt does not name build $($Version.Split('.')[-1])."
    }
    if ($Commit -and "Commit $Commit" -notin $information) {
        throw 'The installed Studio was built from a different commit.'
    }
    Test-Package $Folder $Name
    $signature = Get-AuthenticodeSignature -LiteralPath (Join-Path $Folder $exeName)
    Write-Host "The installed Studio passed its package check (executable signature: $($signature.Status))."
}

function Test-UserFiles {
    foreach ($file in $kept.Keys) {
        if (-not (Test-Path -LiteralPath $file)) {
            throw "Studio's installer deleted $file."
        }
        if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $kept[$file]) {
            throw "Studio's installer changed $file."
        }
    }
    Write-Host "$userSettings and $userCrashLog are as the user left them."
}

function Remove-Studio([string] $Folder, [string] $Name, [switch] $Quiet) {
    # With -Quiet, the command that Installed apps keeps for removal without questions, as it is; otherwise the
    # removal program with the switches of docs/lab-deployment.md
    $log = Join-Path $Work "$Name.log"
    $values = Get-ItemProperty -LiteralPath $entry
    $command = if ($Quiet) { $values.QuietUninstallString } else { $values.UninstallString }
    if ($command -notmatch '^"([^"]+)"\s*(.*)$') {
        throw "Installed apps has no removal program: $command"
    }
    $program = $Matches[1]
    $switches = if ($Quiet) { @($Matches[2] -split '\s+' | Where-Object { $_ }) } else { $silent }
    if ((Split-Path -Parent $program) -ne $Folder) {
        throw "The removal program $program is not in $Folder."
    }
    Invoke-Silent $program ($switches + @(('/LOG="{0}"' -f $log))) $Name
    # The exit code comes back before the uninstaller has deleted itself and the emptied folder
    $returned = Get-Date
    while ((Test-Path -LiteralPath $Folder) -and (Get-Date) -lt $returned.AddSeconds(60)) {
        Start-Sleep -Milliseconds 250
    }
    if (Test-Path -LiteralPath $Folder) {
        $left = Get-ChildItem -LiteralPath $Folder -Recurse -Force | Select-Object -First 20 -ExpandProperty FullName
        throw "$Folder is still there a minute after removal, holding:`n$($left -join "`n")"
    }
    Write-Host ("The folder had gone {0:N1} s after the uninstaller returned." -f ((Get-Date) - $returned).TotalSeconds)
    if (Test-Path -LiteralPath $entry) {
        throw 'Installed apps still lists Studio after removal.'
    }
    if (@(Get-Entries).Count -ne 0) {
        throw 'Another Installed apps entry for Studio remains after removal.'
    }
    if (Test-Path -LiteralPath $shortcut) {
        throw "The Start menu shortcut $shortcut remains after removal."
    }
    # For support: how the uninstaller's log ends
    Start-Sleep -Seconds 2
    try {
        Write-Host "The end of $Name.log:"
        Get-Content -LiteralPath $log -Tail 5 | ForEach-Object { Write-Host "  $_" }
    }
    catch {
        Write-Host "  (not readable yet: $($_.Exception.Message))"
    }
}

try {
    Write-Host "Installer: $Setup"
    Write-Host "Older build's installer: $OlderSetup"
    if ((Test-Path -LiteralPath $entry) -or @(Get-Entries).Count) {
        throw 'Studio is already installed here. Run this check on a computer without Studio.'
    }
    # A portable copy can already have settings even without an installed copy.
    foreach ($folder in $defaultFolder, $labFolder, $chosenFolder, $userSettings, $userCrashLog, $shortcut) {
        if (Test-Path -LiteralPath $folder) {
            throw "$folder exists. Run this check on a computer without Studio."
        }
    }

    Write-Host '::group::The ZIP of the same build'
    $zipFolder = Join-Path $Work 'zip'
    if (Test-Path -LiteralPath $zipFolder) {
        throw "$zipFolder already exists. Choose a new work folder."
    }
    [IO.Compression.ZipFile]::ExtractToDirectory($Zip, $zipFolder)
    $zipFiles = Get-Files $zipFolder
    Write-Host "$Zip holds $($zipFiles.Count) files."
    Write-Host '::endgroup::'

    Write-Host '::group::1. Install silently under Program Files'
    Install-Studio $Setup 'install'
    Test-Entry $defaultFolder $Version
    Test-Build $defaultFolder 'installed'
    Test-Protected $defaultFolder
    Write-Host '::endgroup::'

    Write-Host "::group::2. A user's own files"
    New-Item -ItemType Directory -Path (Split-Path -Parent $userSettings), (Split-Path -Parent $userCrashLog) -Force |
        Out-Null
    # The answer that Not now on the Home page keeps, and a record as the crash handler writes it
    Set-Content -LiteralPath $userSettings -Value '[tutor]', 'state=declined' -Encoding ascii
    Set-Content -LiteralPath $userCrashLog -Encoding utf8 -Value @(
        '', "$((Get-Date).ToUniversalTime().ToString('s'))+00:00 | AeroSystems Studio | deployment check",
        'A record that removing Studio must keep.'
    )
    foreach ($file in $userSettings, $userCrashLog) {
        $kept[$file] = (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash
    }
    Write-Host "Wrote $userSettings and $userCrashLog."
    Write-Host '::endgroup::'

    Write-Host "::group::3. Remove with the guide's command"
    Remove-Studio $defaultFolder 'remove'
    Test-UserFiles
    Write-Host '::endgroup::'

    Write-Host '::group::4. Upgrade an older build in a folder outside Program Files, prepared as the guide says'
    Test-NewFolderOnDrive
    New-ProtectedFolder $labFolder
    Install-Studio $OlderSetup 'install-older-build' @(('/DIR="{0}"' -f $chosenFolder))
    Test-Entry $chosenFolder $OlderVersion
    Install-Studio $Setup 'upgrade'
    if (Test-Path -LiteralPath $defaultFolder) {
        throw "The upgrade went to $defaultFolder instead of the installed copy's folder."
    }
    Test-Entry $chosenFolder $Version
    Test-Build $chosenFolder 'upgraded'
    Test-Protected $chosenFolder
    Test-UserFiles
    Write-Host '::endgroup::'

    Write-Host '::group::5. Move it to another folder with /DIR=, and delete the first'
    Install-Studio $Setup 'move' @(('/DIR="{0}"' -f $movedFolder))
    Test-Entry $movedFolder $Version
    Test-Build $movedFolder 'moved'
    Test-Protected $movedFolder
    # Setup leaves the first folder as it was, and the guide says to delete it rather than run its uninstaller
    Test-SameFiles $chosenFolder
    Remove-Item -LiteralPath $chosenFolder -Recurse -Force
    Test-UserFiles
    Write-Host '::endgroup::'

    Write-Host '::group::6. Remove with the quiet removal command of Installed apps'
    Remove-Studio $movedFolder 'remove-quietly' -Quiet
    Test-UserFiles
    $left = @(Get-ChildItem -LiteralPath $labFolder -Recurse -File -Force | ForEach-Object FullName)
    if ($left.Count) {
        throw "Files remain in $labFolder after removal:`n$($left -join "`n")"
    }
    Remove-Item -LiteralPath $labFolder -Recurse -Force
    Write-Host '::endgroup::'
}
catch {
    Write-Host '::endgroup::'
    foreach ($log in Get-ChildItem -LiteralPath $Work -Filter '*.log' -ErrorAction SilentlyContinue) {
        Write-Host "::group::$($log.Name)"
        Get-Content -LiteralPath $log.FullName -ErrorAction SilentlyContinue | Write-Host
        Write-Host '::endgroup::'
    }
    throw
}

$message = "Installed Studio $Version silently with the ZIP's files, removed it, upgraded build $OlderVersion to it " +
    "in a prepared folder outside Program Files, moved it to another folder and removed it again. Users could change " +
    "none of Studio's files and folders, and each user's settings and crash log were kept."
Write-Host $message
if ($env:GITHUB_STEP_SUMMARY) {
    $message >> $env:GITHUB_STEP_SUMMARY
}
