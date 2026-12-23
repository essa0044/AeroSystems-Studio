# Deploy Studio in a managed lab

Before deploying, obtain the institutional agreement and review the [terms for the Microsoft runtime](../LICENSE). Silent deployment skips the installer page. Ensure authorised distributors and end users agree to the terms before deployment.

This guide is for IT staff who install AeroSystems Studio on managed Windows computers. The installer puts Studio in Program Files for every user of the computer. It installs, upgrades and removes without questions, and Studio then runs offline. The workflow that builds each installer also checks it on a fresh Windows Server 2025 runner with the commands below: it installs Studio, removes it, upgrades an older build and removes Studio again, and runs the build's own check of the installed program each time. Use a run in which every required job passed. Protected signing is optional while the releases are unsigned. A trial in a managed lab is still to come, so read [Before institutional use](#before-institutional-use) first.

## Get the installer

1. Confirm your institution has a written agreement covering managed deployment. Open [GitHub Releases](https://github.com/essa0044/AeroSystems-Studio/releases) and choose the approved version.
2. Under **Assets**, download `AeroSystems-Studio-<version>-<commit>-windows-x64-setup.exe` and the matching `-SHA256SUMS.txt` file. The commit field is the first 12 characters of the Git commit. Downloads are unsigned unless signing was enabled for that build.
3. Check the file before you deploy it, in PowerShell:

   ```powershell
   Get-FileHash .\AeroSystems-Studio-0.4.0-<commit>-windows-x64-setup.exe -Algorithm SHA256
   ```

The installer needs x64 Windows 10 version 1809 or later, or x64 Windows 11, and administrator rights. It refuses Windows on Arm, where Studio has not been tried. Studio itself needs no administrator rights, because it writes only in each user's own folders. The portable ZIP of the same run holds the same files, byte for byte, if you prefer to copy a folder. [Portable download](windows-download.md)

## Install

```text
AeroSystems-Studio-0.4.0-<commit>-windows-x64-setup.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /LOG="C:\Windows\Logs\aerosystems-studio-install.log"
```

- Studio goes to `C:\Program Files\AeroSystems Studio`. To choose another folder, prepare it first and add `/DIR=`, as [Install outside Program Files](#install-outside-program-files) shows.
- The log goes to `C:\Windows\Logs`, where only administrators can create a file. In `C:\Windows\Temp`, any user can create a file of that name first, and then read the log or stop Setup, which does not start when it cannot write its log.
- Every user gets a Start menu shortcut, **AeroSystems Studio**. Setup adds no desktop icon, file type, service, scheduled task, driver or firewall rule, and needs no restart.
- Exit code 0 means that Studio is installed. Other codes are [Inno Setup's](https://jrsoftware.org/ishelp/index.php?topic=setupexitcodes).
- Without `/LOG=`, Setup keeps its log in the installing account's `%TEMP%` folder, as `Setup Log <date> #<n>.txt`.
- Installed apps (Programs and Features) lists **AeroSystems Studio** with publisher Essa Ahmad and a version such as `0.4.0.212`: Studio 0.4.0, build 212. The build number is the workflow run's number, and `Build information.txt` in the program folder names the build and the commit.

For a deployment tool's detection rule, use the registry key `HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\{1545FD91-1357-49B7-87DF-5CA887E6CC3F}_is1` and its `DisplayVersion` value. Its `QuietUninstallString` value is a removal command that asks nothing and shows a progress window.

## Install outside Program Files

Program Files lets every user run Studio and only administrators change it. Setup does not change the permissions of another folder, so it keeps those that it inherits from the drive, and Windows lets every signed-in user add and change files in a new folder on a drive. A user could then make Studio run a program of theirs for the next person who starts it, or replace the uninstaller, which the administrator or deployment tool that removes Studio then runs.

So first make a new folder directly on the drive with the permissions of Program Files. In a Command Prompt run as administrator:

```text
mkdir "D:\Apps" && icacls "D:\Apps" /inheritance:r /grant:r "*S-1-5-32-544:(OI)(CI)F" "*S-1-5-18:(OI)(CI)F" "*S-1-5-32-545:(OI)(CI)RX"
```

This gives Administrators and SYSTEM full control and Users read and run, for the folder and everything that it will hold, and drops the permissions that the folder inherits from the drive. The groups are given by their security identifiers, which are the same in every language of Windows. When the folder exists already, `mkdir` stops the command before `icacls` changes anything: choose a new name. Then install with `/DIR="D:\Apps\AeroSystems Studio"`, which inherits these permissions.

A folder inside another one is only as safe as the folders above it: a user who can rename one of them can put a folder of their own in its place. `C:\Program Files` and a folder prepared as above are safe. App Control for Business and AppLocker rules that allow Studio by path also rely on this.

Each build's check first confirms that users can change a new folder on the system drive. It then prepares a folder with this command and installs, upgrades and moves Studio in it. In each folder that Setup installs, it checks that users can change none of Studio's files and folders, nor the folders above them.

## Upgrade

Run the newer installer with the same command, without `/DIR=`. Every Studio installer has the same AppId, `{1545FD91-1357-49B7-87DF-5CA887E6CC3F}`, so it installs into the folder of the installed copy, even one that was chosen with `/DIR=`, and Installed apps keeps one entry with the new version. Setup first deletes the `_internal` folder, which holds Python, Qt and Studio's code and data, so no file of the older build stays. It then replaces the other files one by one, and a file that somebody saved in the program folder stays. If you give `/DIR=` with another folder, Setup installs the new build there and leaves the older files where they were.

Studio in a folder that users can change may hold a file that a user put there, which an upgrade keeps. Install the new build into a prepared folder with `/DIR=` instead: Installed apps and the Start menu shortcut then point there. Then delete the old folder. Do not run the uninstaller in the old folder, which a user may have replaced.

If Studio is running, Setup closes it before it replaces the files, without asking in a silent install, and unsaved work in that window is lost. Upgrade when nobody is using Studio.

Each build's check installs an older build into a prepared folder with `/DIR=`, upgrades it with the new installer, and checks that the folder then holds exactly the new build's files. It then installs the new build with `/DIR=` into another folder inside the prepared one, and checks that Installed apps and the shortcut moved there and that the first folder still holds its files.

## Remove

```text
"C:\Program Files\AeroSystems Studio\unins000.exe" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /LOG="C:\Windows\Logs\aerosystems-studio-remove.log"
```

Use the folder that Studio was installed in. Removal deletes the files that Setup installed, the Start menu shortcut and the Installed apps entry, and then the program folder once it is empty. It keeps each user's settings and crash log, and every file that users saved. The exit code comes back before the uninstaller has deleted itself and the emptied folder, so a script that checks that the folder has gone should wait for it. The build's check waits up to a minute.

Remove Studio when nobody is using it: a running Studio keeps its files, and with them the folder.

## Offline operation

Studio needs no network connection, account, licence server or activation, and it does not look for updates. Python, Qt, JSBSim, the guides, the example projects and the measured data are all in the program folder. Studio opens no network port, so it needs no firewall rule.

Studio makes a network request only when a user asks for one:

- **Help → Set up the tutor…** sends one GET request to Ollama on the same computer, at `http://127.0.0.1:11434/api/tags`. The optional tutor needs [Ollama](https://ollama.com), which the installer does not include. [Set up the tutor](tutor.md#set-up-the-tutor)
- Once the tutor is set up, **Help → Ask the guides…** can send the question, the excerpts that it quotes from Studio's guides, the model's name and a fixed instruction to a model. By default this is Ollama on the same computer. A request to the same computer never goes through a proxy. A user can also choose a server outside the computer, such as Anthropic's API at `https://api.anthropic.com`. Such a server needs an `https://` address and the user's permission for each question, and a key, if it needs one, comes from an environment variable that the user names. Those requests go through the proxy that the `HTTPS_PROXY` variable or the manual proxy setting of Windows names; Studio does not read a proxy auto-configuration script. Studio sends no project data. [What Studio sends](tutor.md#ask-a-model-to-explain-the-excerpts)
- A web link in a guide, or **NASA source** under **Sources and method** in Measured battery, opens the default browser.

Studio sends no telemetry, usage statistics, crash reports or update checks. PyBaMM is not part of the Windows build. When Studio runs from source with the optional PyBaMM models, it turns off PyBaMM's usage data before PyBaMM loads.

## What Studio writes, and where

| What | Where | When |
| --- | --- | --- |
| Settings: the answer to the tutor question and the tutor's model | `%APPDATA%\AeroSystems Studio\settings.ini` | When the user answers the Home page's question or uses **Set up the tutor…** |
| The aircraft that the user builds in the Sandbox | `%APPDATA%\AeroSystems Studio\aircraft`, one small JSON file for each | When the user selects **Fly it** under **Build your own…** |
| Crash log | `%LOCALAPPDATA%\AeroSystems Studio\crash.log`, and `crash.log.1` once the log passes 256 KiB | Only after an unexpected error |
| The folders last used in the **Open** and **Save** dialogs | `HKEY_CURRENT_USER\Software\QtProject\OrganizationDefaults\FileDialog`, which Qt, Studio's user interface library, shares between all Qt programs | When a file dialog closes |
| Projects, exports and reports | Wherever the user saves them | When the user saves |
| Temporary files | The user's `%TEMP%` folder, or beside a file while it is saved | During an export, a grading run, a save, or while the Sandbox flies an aircraft that the user built. Studio deletes them afterwards |

While it runs, Studio writes nothing in its program folder, in `HKEY_LOCAL_MACHINE` or in another user's profile. Windows' own file dialog also keeps its usual list of recent folders, as it does for every program. The settings file roams with a roaming profile; the crash log stays on the computer. The example projects in the program folder are read-only for standard users, so they save their own copies with **Project → Save project as…**. Each build's check compares the settings file and the crash log with what the installed Studio reports, and checks that removal and upgrade keep both files.

Removing Studio leaves each user's files. To delete a user's Studio data as well, delete `%APPDATA%\AeroSystems Studio` and `%LOCALAPPDATA%\AeroSystems Studio` in their profile. Leave the `QtProject` key, which other Qt programs share.

To answer the tutor question for every user, so that the Home page does not ask it, put this `settings.ini` in each user's `%APPDATA%\AeroSystems Studio` folder, for example with Group Policy Preferences:

```ini
[tutor]
state=declined
```

A user can still set up the tutor later in **Help → Set up the tutor…**.

## Logs for support

Ask the user who saw an error for `%LOCALAPPDATA%\AeroSystems Studio\crash.log`, and `crash.log.1` if it exists. The error dialog shows where the log was saved. Each record gives the time in UTC, Studio's version, the Python version, the Windows version and processor architecture, and the Python traceback. A traceback can hold file paths, which may include a Windows user name, so read the log before you send it on.

For an installation problem, send the Setup or removal log and `Build information.txt` from the program folder.

## Before institutional use

- **Licence.** Studio's [LICENSE](../LICENSE) lets people run the published packages to evaluate Studio, or to teach or learn with it. Installing Studio on an institution's shared or managed computers, such as a teaching lab, needs a separate written agreement with the copyright holder. The owner's commercial licence and the review of the third-party licences that the Windows build redistributes are still pending. [Licences and notices](third-party-notices.md)
- **Signing.** The default build leaves Studio's executable, the installer and its uninstaller unsigned. SmartScreen then names no publisher, and an application control policy (AppLocker or App Control for Business) must allow Studio by hash, or by path in a folder that users cannot change. Protected signing signs those three files; the libraries in `_internal` keep their makers' signatures, or none. Check a signed build in PowerShell with `Get-AuthenticodeSignature`.
- **Managed lab trial.** The build's check runs on a fresh runner as an administrator. Deployment through your own tools, standard user accounts and a lab image have not been tried yet.

## Configure protected signing (repository owner)

The unsigned build needs no signing settings. The workflow rehearses signing with its own throwaway certificate on a fresh runner, including Studio, Setup and its uninstaller.

Before enabling release signing, configure the GitHub repository as follows.

1. In **Settings → Environments**, create an environment named `windows-signing`. Restrict its deployment branches to `main` only, with no tag access. Add required reviewers and prevent self-review if your plan supports those options and an independent reviewer is available. Review the commit and workflow before approving a signing run. [GitHub environment protection](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments)
2. Add the certificate and password as **environment secrets** in `windows-signing`, named `WINDOWS_SIGNING_PFX_BASE64` (the PFX file encoded as Base64) and `WINDOWS_SIGNING_PASSWORD`. Keep the credentials out of repository-wide or organisation-wide secrets.
3. After the environment is protected, set the repository Actions variable `WINDOWS_SIGNING_ENABLED` to `true`. A run on `main` then needs both secrets and a successful signing job before publishing Studio's ZIP and Setup. Until then, ordinary builds publish unsigned downloads. A run on a different branch remains unsigned.

The freeze job installs Python packages and tests the unsigned executable before uploading its frozen ZIP. A separate signing job checks that input's checksum and commit, then signs on a clean Windows runner using the installed Windows SDK and Inno Setup. The credentials are confined to that job and the SignTool command receives a certificate thumbprint from the temporary certificate import. No Studio executable is launched there. A separate publishing job checks the returned ZIP and installer against their recorded checksums. The existing fresh-runner tests exercise the exact published ZIP and installer, including upgrade and removal.

The signing rehearsal does not access the owner's environment. Leave `WINDOWS_SIGNING_ENABLED` unset until the real certificate can be supplied and its protected environment configured.
