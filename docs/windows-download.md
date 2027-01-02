# Run AeroSystems Studio on Windows

Read the [terms](../LICENSE), including those for the Microsoft runtime, before downloading. Download or install only if you agree. Use Windows 10 or 11 x64. The optional **-library-sources.zip** contains the matching [library code and build files](third-party-notices.md#library-sources-and-replacement). Choose the **-windows-x64.zip** to run Studio.

For [0.5.0](https://github.com/essa0044/AeroSystems-Studio/releases/tag/v0.5.0), choose **build 373**. The [portable ZIP](https://github.com/essa0044/AeroSystems-Studio/releases/download/v0.5.0/AeroSystems-Studio-0.5.0-6822e171a965-windows-x64.zip), [checksum list](https://github.com/essa0044/AeroSystems-Studio/releases/download/v0.5.0/AeroSystems-Studio-0.5.0-6822e171a965-SHA256SUMS.txt), installer and library sources all contain `6822e171a965` in their names. Both Windows packages are unsigned. The ZIP includes the Sandbox.

For 0.4.1 with **Method 3**, select **build 314**. The ZIP, installer, checksum list and library source filenames all contain `9f23220f93e8`. The original build 310 files contain `4aad0a3798bf`. Build 314 can open earlier experiments. Use build 314 or a compatible newer build for Method 3 experiments.

1. Open [GitHub Releases](https://github.com/essa0044/AeroSystems-Studio/releases) and choose the version you want. The [licence](../LICENSE) permits evaluation, teaching and learning with the published Windows packages.
2. Under **Assets**, download the Windows x64 ZIP and the `-SHA256SUMS.txt` file from the same release. The version and first 12 characters of the commit appear in both names. In PowerShell, run `Get-FileHash -Algorithm SHA256 -LiteralPath 'path-to-downloaded.zip'`. Compare the result with the ZIP entry in the checksum list. Stop if they differ.
3. Use **Extract All** and open the extracted folder. Double-click **AeroSystems Studio.exe**. Studio runs offline and includes Python and its dependencies. Keep the executable and the `_internal` folder together.
4. Open **Project → Open project…** to try a JSON file in the extracted **Examples** folder. Use **Project → Save project as…** to keep your own copy. Open **Help → Workspace guide** for the relevant offline instructions in each workspace.
5. Optional: the Home page asks once whether to set up the tutor, which lets a language model on your computer explain the excerpts that **Help → Ask the guides…** quotes. It needs [Ollama](https://ollama.com), which you install yourself. Select **Not now** to use Studio without it, or follow [Set up the tutor](tutor.md#set-up-the-tutor). You can change your answer later in **Help → Set up the tutor…**.

Studio keeps your answer in `%APPDATA%\AeroSystems Studio\settings.ini`. All copies of Studio on your Windows account share this one answer, whatever their version and whether they run from a ZIP, the launcher or a pip install.

The Windows x64 build is an unsigned portable application. Keep each version in its own folder so you can select the version you want to run. The **Build information.txt** file records the exact source commit.

Installation on an institution’s shared or managed computers requires a separate written agreement. The installer from the same release includes the ZIP’s files. [Deploy Studio in a managed lab](lab-deployment.md)

Windows may warn about the unsigned executable with **Windows protected your PC**. Confirm the source and file hash before proceeding. Then select **More info**, check that the app is `AeroSystems Studio.exe` from an unknown publisher, and select **Run anyway**. A matching checksum confirms the downloaded bytes match the listed file. It does not authenticate a publisher.

Open **Help → Licences and notices** to see data attribution and dependency sources. The extracted `_internal/licenses` folder contains dependency licence texts. The original wind-tunnel notices accompany the E387 and SA7035 measurements in `_internal/aerostudio/data/uiuc_e387` and `_internal/aerostudio/data/uiuc_sa7035`.

## Run from a source checkout

Install 64-bit Python 3.12 with the Windows Python launcher, then double-click **Launch Studio.cmd** in the checkout. The first run creates `.venv` and uses pip to install the pinned runtime dependencies. If the launcher finds an unusable or incompatible `.venv`, it keeps the directory as `.venv.backup-…` and creates a new environment. The backup preserves its files for inspection.

On Windows systems with legacy path-length limits enabled, use a short checkout path such as `C:\src\AeroSystems-Studio`. If installation fails, read pip's error above the launcher message to distinguish a connection or package-index problem from a permissions or path problem. To diagnose a failure after the window starts, open Command Prompt in the checkout and run `".venv\Scripts\python.exe" -m aerostudio` to keep Python's output visible.
