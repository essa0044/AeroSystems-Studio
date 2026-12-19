# Run AeroSystems Studio on Windows

1. Open **Actions → Package Studio for Windows** in the public AeroSystems Studio repository and choose a successful run for the commit you want. Sign in to GitHub to download the artifact. [Windows builds on main](https://github.com/essa0044/AeroSystems-Studio/actions/workflows/windows-package.yml?query=branch%3Amain)
2. Download the Windows x64 ZIP from the run summary or **Artifacts**. Its name includes the Studio version and the first 12 characters of the Git commit. The run summary also reports the ZIP's SHA-256 hash.
3. Use **Extract All** and open the extracted folder. Double-click **AeroSystems Studio.exe**. Studio runs offline and includes Python and its dependencies. Keep the executable and the `_internal` folder together.
4. Open **Project → Open project…** to try a JSON file in the extracted **Examples** folder. Use **Project → Save project as…** to keep your own copy. Open **Help → Workspace guide** for the relevant offline instructions in each workspace.
5. Optional: the Home page asks once whether to set up the tutor, which lets a language model on your computer explain the excerpts that **Help → Ask the guides…** quotes. It needs [Ollama](https://ollama.com), which you install yourself. Select **Not now** to use Studio without it, or follow [Set up the tutor](tutor.md#set-up-the-tutor). You can change your answer later in **Help → Set up the tutor…**.

Studio keeps your answer in `%APPDATA%\AeroSystems Studio\settings.ini`. All copies of Studio on your Windows account share this one answer, whatever their version and whether they run from a ZIP, the launcher or a pip install.

The Windows x64 build is an unsigned portable application. Keep each version in its own folder so you can select the version you want to run. The **Build information.txt** file records the exact source commit.

To install Studio for every user of a managed computer, use the installer from the same run. It holds the same files, installs, upgrades and removes silently, and keeps each user's files when it is removed. [Deploy Studio in a managed lab](lab-deployment.md)

The workflow compiles the package and opens the extracted executable on a Windows runner before it uploads the ZIP. GitHub keeps the artifact for 30 days, subject to repository retention settings. For an older commit whose artifact has expired, rebuild it from the corresponding workflow run.

Open **Help → Licences and notices** to see data attribution and dependency sources. The extracted `_internal/licenses` folder contains dependency licence texts. The original wind-tunnel notices accompany the E387 and SA7035 measurements in `_internal/aerostudio/data/uiuc_e387` and `_internal/aerostudio/data/uiuc_sa7035`.

## Run from a source checkout

Install 64-bit Python 3.12 with the Windows Python launcher, then double-click **Launch Studio.cmd** in the checkout. The first run creates `.venv` and uses pip to install the pinned runtime dependencies. If the launcher finds an unusable or incompatible `.venv`, it keeps the directory as `.venv.backup-…` and creates a new environment. The backup preserves its files for inspection.

On Windows systems with legacy path-length limits enabled, use a short checkout path such as `C:\src\AeroSystems-Studio`. If installation fails, read pip's error above the launcher message to distinguish a connection or package-index problem from a permissions or path problem. To diagnose a failure after the window starts, open Command Prompt in the checkout and run `".venv\Scripts\python.exe" -m aerostudio` to keep Python's output visible.
