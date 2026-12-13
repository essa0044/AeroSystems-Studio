# Run AeroSystems Studio on Windows

1. Sign in to GitHub with an account that has access to the private AeroSystems Studio repository. Open **Actions → Package Studio for Windows** and choose a successful run for the shared branch or commit you want. [Windows builds on the shared branch](https://github.com/essa0044/AeroSystems-Studio/actions/workflows/windows-package.yml?query=branch%3Aclaude%2Froadmap-phase-1)
2. Download the Windows x64 ZIP from the run summary or **Artifacts**. Its name includes the Studio version and the first 12 characters of the Git commit. The run summary also reports the ZIP's SHA-256 hash.
3. Use **Extract All** and open the extracted folder. Double-click **AeroSystems Studio.exe**. Studio runs offline and includes Python and its dependencies. Keep the executable and the `_internal` folder together.
4. Open **Project → Open project…** to try a JSON file in the extracted **Examples** folder. Use **Project → Save project as…** to keep your own copy. Open **Help → Workspace guide** for the relevant offline instructions in each workspace.

The Windows x64 build is an unsigned portable application. Keep each version in its own folder so you can select the version you want to run. The **Build information.txt** file records the exact source commit.

The workflow compiles the package and opens the extracted executable on a Windows runner before it uploads the ZIP. GitHub keeps the artifact for 30 days, subject to repository retention settings. For an older commit whose artifact has expired, rebuild it from the corresponding workflow run.

Open **Help → Licences and notices** to see data attribution and dependency sources. The extracted `_internal/licenses` folder contains dependency licence texts, and the original wind-tunnel notices accompany the measurements in `_internal/aerostudio/data/uiuc_e387`.
