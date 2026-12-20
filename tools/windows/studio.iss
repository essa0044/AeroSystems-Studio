; Inno Setup script: AeroSystems Studio for every user of a managed Windows x64 computer (roadmap 8.8).
;
; .github/workflows/windows-package.yml compiles it through build_installer.ps1 from the folder that studio.spec
; freezes, after the portable ZIP's own files are added to that folder, so the installer and the ZIP hold the same
; files; deploy_check.ps1 compares them byte for byte. It needs Inno Setup 6.3 or later. By hand, from the
; repository root after a freeze:
;
;   iscc /DAppVersion=0.4.0 /DBuildNumber=0 "/DSourceDir=dist\AeroSystems Studio" tools\windows\studio.iss
;
; AppVersion is aerostudio.__version__ and BuildNumber the workflow's run number. /DSign=1 signs Setup and its
; uninstaller with sign.ps1, which build_installer.ps1 names as the sign tool "studio" only when the owner's
; certificate is set. docs/lab-deployment.md gives IT staff the commands that deploy_check.ps1 tests.

#ifndef AppVersion
  #error Pass Studio's version, aerostudio.__version__, as /DAppVersion=MAJOR.MINOR.PATCH
#endif
#ifndef BuildNumber
  #error Pass the build number as /DBuildNumber=N
#endif
#ifndef SourceDir
  #error Pass the frozen "AeroSystems Studio" folder as /DSourceDir=PATH
#endif
#ifndef OutputDir
  #define OutputDir "."
#endif
#ifndef OutputBaseName
  #define OutputBaseName "AeroSystems-Studio-" + AppVersion + "-windows-x64-setup"
#endif

#define AppName "AeroSystems Studio"
; The executable and the folder that studio.spec's EXE and COLLECT make
#define AppExe "AeroSystems Studio.exe"
; Windows knows an installed Studio by this id. Never change it: an installer with the same id upgrades that copy in
; place, and one with another id would install a second copy beside it.
#define AppId "1545FD91-1357-49B7-87DF-5CA887E6CC3F"

[Setup]
AppId={{{#AppId}}
AppName={#AppName}
AppVersion={#AppVersion}.{#BuildNumber}
AppVerName={#AppName} {#AppVersion} (build {#BuildNumber})
AppPublisher=Essa Ahmad
AppCopyright=Copyright (c) 2026 Essa Ahmad. All rights reserved.
AppPublisherURL=https://github.com/essa0044/AeroSystems-Studio
AppSupportURL=https://github.com/essa0044/AeroSystems-Studio/blob/main/docs/lab-deployment.md
VersionInfoVersion={#AppVersion}.{#BuildNumber}
VersionInfoDescription={#AppName} Setup
; Installed once for every user of the computer, under Program Files, which needs an administrator
PrivilegesRequired=admin
; x64 Windows only: Studio has not been tried on Windows on Arm, which x64compatible would also allow
ArchitecturesAllowed=x64os
ArchitecturesInstallIn64BitMode=x64os
; Qt 6 needs 64-bit Windows 10 version 1809 or later, or Windows 11
MinVersion=10.0.17763
DefaultDirName={autopf}\{#AppName}
; An upgrade goes to the folder of the installed copy unless /DIR= names another
UsePreviousAppDir=yes
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
#if BuildNumber != "0"
LicenseFile={#SourceDir}\Licence.txt
#endif
UninstallDisplayName={#AppName}
UninstallDisplayIcon={app}\{#AppExe}
; Setup closes a running Studio before it replaces its files, in a silent install without asking, and does not start
; it again
CloseApplications=yes
RestartApplications=no
; Without /LOG=, Setup and Uninstall still keep a log in the installing account's TEMP folder
SetupLogging=yes
UninstallLogging=yes
OutputDir={#OutputDir}
OutputBaseFilename={#OutputBaseName}
Compression=lzma2/max
SolidCompression=yes
LZMANumBlockThreads=2
WizardStyle=modern
#ifdef Sign
SignTool=studio
SignedUninstaller=yes
#endif

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[InstallDelete]
; An upgrade replaces the whole frozen bundle, so no library of an older build stays beside the new one. Only a
; folder that holds Studio's executable is touched, never one that another program keeps in a folder given with /DIR=.
; The rest of the folder is overwritten file by file, so a file that a user saved there, in Examples for instance,
; stays. Removal takes only the files that Setup installed: nothing here names a user's own folders, so each user's
; settings and crash log stay (docs/lab-deployment.md).
Type: filesandordirs; Name: "{app}\_internal"; Check: StudioIsHere

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"; Comment: "Civilian aircraft systems experiments"

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[Code]
function StudioIsHere: Boolean;
begin
  Result := FileExists(ExpandConstant('{app}\{#AppExe}'));
end;
