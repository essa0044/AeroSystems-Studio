"""pyproject.toml agrees with requirements.txt and with the package (roadmap 1.7), and the Windows installer's
workflow, scripts and lab deployment guide agree with each other and with Studio (8.8)."""

import importlib
import importlib.util
import os
import posixpath
import re
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from aerostudio import crashes, resources, settings, tutor
from aerostudio.guides import GUIDES, READABLE

ROOT = Path(__file__).resolve().parent.parent
PROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
PIN = re.compile(r"(?P<name>[A-Za-z0-9_.-]+)==(?P<version>[\d.]+)")
BOUND = re.compile(r"(?P<name>[A-Za-z0-9_.-]+)>=(?P<version>[\d.]+)")
LINK = re.compile(r"\]\(([^)#\s]+)")  # the target of a Markdown link, without its #fragment
WINDOWS = ROOT / "tools" / "windows"
WORKFLOW = ROOT / ".github" / "workflows" / "windows-package.yml"
LAB = ROOT / "docs" / "lab-deployment.md"
SIGNING = (
    "WINDOWS_SIGNING_PFX_BASE64",
    "WINDOWS_SIGNING_PASSWORD",
)  # the owner's protected environment secrets
SILENT = "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART"


def normal(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def numbers(version):
    return tuple(int(part) for part in version.split("."))


def pins():
    lines = (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
    return {
        normal(m["name"]): m["version"]
        for m in map(PIN.fullmatch, (x.strip() for x in lines if x.strip()))
        if m
    }


def bounds():
    return {
        normal(m["name"]): m["version"]
        for m in (BOUND.fullmatch(d) for d in PROJECT["project"]["dependencies"])
    }


def shipped():
    """The repository files that the wheel carries, by pyproject.toml's packages, package-dir, package-data and
    license-files, as setuptools reads them."""
    setuptools = PROJECT["tool"]["setuptools"]
    files = {ROOT / name for name in PROJECT["project"]["license-files"]}
    for package in setuptools["packages"]:
        folder = ROOT / setuptools.get("package-dir", {}).get(package, package.replace(".", "/"))
        files.update(folder.glob("*.py"))
        for pattern in setuptools["package-data"].get(package, ()):
            files.update(path for path in folder.glob(pattern) if path.is_file())
    return {path.relative_to(ROOT).as_posix() for path in files}


def workflow_jobs():
    """The Windows workflow's jobs, each as its text by id. CI has no YAML library, so the jobs are read from their
    indentation: two spaces before a job's id and at least four inside it."""
    jobs = WORKFLOW.read_text(encoding="utf-8").split("\njobs:\n", 1)[1]
    return dict(re.findall(r"^  ([\w-]+):\n((?:(?: {4}.*)?\n)*)", jobs, re.M))


def job_steps(job):
    """A job's steps, each as its text, in order."""
    return re.split(r"^ {6}- ", job.split("\n    steps:\n", 1)[1], flags=re.M)[1:]


def step(job, name):
    """The text of a job's step with this name."""
    (found,) = [text for text in job_steps(job) if text.startswith(f"name: {name}\n")]
    return found


def package_smoke():
    """tools/windows/package_smoke.py, which only the frozen build runs."""
    spec = importlib.util.spec_from_file_location("package_smoke", WINDOWS / "package_smoke.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def guide_links():
    """The repository path of every local link in the guides and in the documents they link to."""
    pages, seen, targets = [f"docs/{file}" for file in GUIDES.values()], set(), set()
    while pages:
        page = pages.pop()
        if page in seen:
            continue
        seen.add(page)
        for link in LINK.findall((ROOT / page).read_text(encoding="utf-8")):
            if "://" not in link and not link.startswith("mailto:"):
                target = posixpath.normpath(posixpath.join(posixpath.dirname(page), link))
                targets.add(target)
                if target.endswith(".md") and (ROOT / target).is_file():
                    pages.append(target)
    return targets


class PackagingTests(unittest.TestCase):
    def test_dependencies_name_the_same_packages_as_requirements(self):
        self.assertTrue(pins())
        self.assertEqual(set(bounds()), set(pins()))
        self.assertEqual(
            len(bounds()), len(PROJECT["project"]["dependencies"])
        )  # each is a plain lower bound

    def test_each_pin_satisfies_its_lower_bound(self):
        for name, pin in pins().items():
            with self.subTest(name):
                self.assertGreaterEqual(numbers(pin), numbers(bounds()[name]))

    def test_name_python_version_and_licence(self):
        project = PROJECT["project"]
        self.assertEqual(
            (project["name"], project["requires-python"]), ("aerosystems-studio", ">=3.12")
        )
        self.assertEqual(project["dynamic"], ["version"])
        self.assertEqual(
            PROJECT["tool"]["setuptools"]["dynamic"]["version"], {"attr": "aerostudio.__version__"}
        )
        self.assertRegex(importlib.import_module("aerostudio").__version__, r"^\d+\.\d+\.\d+$")
        self.assertEqual(project["license-files"], ["LICENSE"])
        self.assertTrue((ROOT / "LICENSE").is_file())
        self.assertNotIn(
            "classifiers", project
        )  # no OSI licence classifier for an all-rights-reserved licence
        self.assertNotIn("ruff", PROJECT.get("tool", {}))  # ruff.toml stays in charge

    def test_the_gui_entry_point_resolves(self):
        target = PROJECT["project"]["gui-scripts"]["aerosystems-studio"]
        module, function = target.split(":")
        self.assertEqual(target, "aerostudio.__main__:main")
        self.assertTrue(callable(getattr(importlib.import_module(module), function)))

    def test_package_data_globs_match_files(self):
        package = ROOT / "aerostudio"
        for pattern in PROJECT["tool"]["setuptools"]["package-data"]["aerostudio"]:
            with self.subTest(pattern):
                self.assertTrue([p for p in package.glob(pattern) if p.is_file()])
        self.assertTrue((package / "data" / "equipment.json").is_file())
        self.assertTrue((package / "assets" / "check.svg").is_file())

    def test_the_wheel_ships_the_guides_and_examples_where_resources_looks(self):
        # pip installs packages only, so docs/ and examples/ travel as aerostudio._docs and aerostudio._examples
        # and LICENSE in the wheel's .dist-info/licenses (review finding SHELL-08)
        setuptools = PROJECT["tool"]["setuptools"]
        folders = setuptools["package-dir"]
        self.assertEqual(
            folders,
            {f"aerostudio.{package}": folder for folder, package in resources.PACKAGED.items()},
        )
        self.assertLessEqual(set(folders), set(setuptools["packages"]))
        wheel = shipped()
        self.assertLessEqual({f"docs/{file}" for file in GUIDES.values()}, wheel)
        self.assertLessEqual(
            {
                "examples/battery-temperature-bench.json",
                "examples/measured/bench-discharge.csv",
                "aerostudio/model.py",
                "aerostudio/data/equipment.json",
                "LICENSE",
            },
            wheel,
        )
        self.assertLessEqual({*tutor.GUIDES, tutor.MANIFEST}, wheel)
        self.assertEqual([name for name in wheel if name.startswith("tests/")], [])
        self.assertEqual(PROJECT["project"]["license-files"], ["LICENSE"])

    def test_every_file_a_guide_links_to_is_in_the_wheel_unless_it_is_a_test_file(self):
        # A guide's link to a file that the wheel leaves out shows "not installed"; only the tests may be left out
        links, wheel = guide_links(), shipped()
        self.assertIn("LICENSE", links)
        self.assertEqual(sorted(name for name in links if not (ROOT / name).exists()), [])
        # The files that the guide viewer shows, by the rule in Guides.display()
        shown = {
            name
            for name in links
            if (ROOT / name).is_file()
            and (Path(name).name == "LICENSE" or Path(name).suffix.lower() in READABLE)
        }
        self.assertEqual(
            sorted(name for name in shown - wheel if not name.startswith("tests/")), []
        )


class WindowsInstallerTests(unittest.TestCase):
    """Roadmap 8.8. Only CI's Windows runners build, install and remove the installer, so these keep its workflow,
    its scripts and docs/lab-deployment.md in step with each other and with Studio."""

    def test_signing_reads_only_the_owners_two_secrets_and_only_as_environment_variables(self):
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertEqual(set(re.findall(r"secrets\.(\w+)", text)), set(SIGNING))
        # Never expanded into a script, where a log or a quote in the value could expose it
        for line in text.splitlines():
            if "secrets." in line:
                self.assertRegex(line, r"^ +(WINDOWS_SIGNING_\w+): \$\{\{ secrets\.\1 \}\}$")
        for job, text in workflow_jobs().items():
            if job != "signing":
                self.assertNotIn("secrets.", text)
        # Nothing writes a secret's value to the log
        shown = re.compile(r"Write-|^\s*['\"]|>> \$env:GITHUB_STEP_SUMMARY")
        for script in (*(WINDOWS / name for name in ("sign.ps1", "build_installer.ps1")), WORKFLOW):
            for line in script.read_text(encoding="utf-8").splitlines():
                if shown.search(line):
                    self.assertNotRegex(line, r"\$env:WINDOWS_SIGNING_|\$password|\$certificate\b")

    def test_signing_is_an_opt_in_main_job_on_a_clean_protected_runner(self):
        jobs = workflow_jobs()
        signing, freeze, portable = (jobs[name] for name in ("signing", "freeze", "portable"))
        self.assertIn(
            "if: github.ref == 'refs/heads/main' && vars.WINDOWS_SIGNING_ENABLED == 'true'", signing
        )
        self.assertIn("environment: windows-signing", signing)
        self.assertIn("needs: freeze", signing)
        self.assertIn("runs-on: windows-2022", signing)
        for command in ("setup-python", "pip install", "PyInstaller", "python -", "Start-Process"):
            self.assertNotIn(command, signing)
            self.assertNotIn(command, portable)
        self.assertIn("python -m pip install", freeze)
        self.assertIn("python -m PyInstaller", freeze)
        names = [text.splitlines()[0] for text in job_steps(signing)]
        verify = names.index("name: Verify the frozen input before accessing signing secrets")
        sign = names.index(
            "name: Sign the executable and build the signed installer from the same files"
        )
        self.assertLess(verify, sign)
        self.assertIn("persist-credentials: false", signing)
        self.assertIn("artifact-ids: ${{ needs.freeze.outputs.frozen-artifact-id }}", signing)
        check = job_steps(signing)[verify]
        self.assertIn("needs.freeze.outputs.frozen-sha256", check)
        self.assertIn("Get-FileHash", check)
        self.assertIn('"Commit $env:GITHUB_SHA" -notin $info', check)
        self.assertNotIn("secrets.", check)
        self.assertIn("needs: [freeze, signing]", portable)
        self.assertIn("needs.signing.result == 'success'", portable)
        self.assertIn(
            "needs.signing.result == 'skipped' && (github.ref != 'refs/heads/main' || vars.WINDOWS_SIGNING_ENABLED != 'true')",
            portable,
        )
        # The three final checks depend on the successfully assembled package even when protected signing skips.
        for name in ("verify-download", "deploy-installer", "signing-rehearsal"):
            self.assertIn(
                "if: ${{ !cancelled() && needs.portable.result == 'success' }}", jobs[name]
            )

    def test_opt_in_requires_both_secrets_and_normal_builds_are_unsigned(self):
        signing = workflow_jobs()["signing"]
        sign = step(
            signing, "Sign the executable and build the signed installer from the same files"
        )
        self.assertIn(
            "if (-not $env:WINDOWS_SIGNING_PFX_BASE64 -or -not $env:WINDOWS_SIGNING_PASSWORD)",
            sign,
        )
        self.assertIn("throw 'Protected signing was enabled", sign)
        portable = step(workflow_jobs()["portable"], "Build the installer from the same files")
        self.assertIn("Signing skipped: protected signing is not enabled", portable)
        self.assertNotIn("WINDOWS_SIGNING_", portable)
        build = (WINDOWS / "build_installer.ps1").read_text(encoding="utf-8")
        self.assertIn("Signing skipped", build)
        for script in (build, (WINDOWS / "sign.ps1").read_text(encoding="utf-8")):
            self.assertIn(
                "needs both WINDOWS_SIGNING_PFX_BASE64 and WINDOWS_SIGNING_PASSWORD", script
            )
        # Inno Setup signs Setup and its uninstaller only when build_installer.ps1 defines Sign
        iss = (WINDOWS / "studio.iss").read_text(encoding="utf-8")
        self.assertIn("#ifdef Sign\nSignTool=studio\nSignedUninstaller=yes\n#endif", iss)
        self.assertIn("'/DSign=1'", build)

    def test_signtool_receives_only_the_certificate_thumbprint_and_keys_are_removed(self):
        sign = (WINDOWS / "sign.ps1").read_text(encoding="utf-8")
        self.assertIn("ConvertTo-SecureString -String $password -AsPlainText -Force", sign)
        self.assertIn("Get-PfxData -FilePath $pfx -Password $securePassword", sign)
        self.assertIn("Import-PfxCertificate -FilePath $pfx -Password $securePassword", sign)
        self.assertNotIn("-Exportable", sign)
        self.assertLess(
            sign.index("already in the current user personal store"), sign.index("$imported = @")
        )
        self.assertIn("/s My /sha1 $thumbprint", sign)
        self.assertNotRegex(sign, r"(?i)Invoke-SignTool sign[^\n]*\s/[fp]\s")
        self.assertIn("Remove-Item -LiteralPath $entry -DeleteKey", sign)
        self.assertIn("Remove-Item -LiteralPath $pfx", sign)
        self.assertLess(
            sign.index("Remove-Item Env:WINDOWS_SIGNING_PFX_BASE64"),
            sign.index("Invoke-SignTool sign /fd"),
        )
        self.assertIn("$env:GITHUB_ACTIONS -ne 'true'", sign)
        build = (WINDOWS / "build_installer.ps1").read_text(encoding="utf-8")
        self.assertIn("if (-not $compiler -and -not $protectedSigning)", build)
        rehearsal = workflow_jobs()["signing-rehearsal"]
        self.assertIn("with a double quote", rehearsal)
        self.assertIn("Signing left a certificate in the personal store", rehearsal)
        self.assertIn("sign.ps1 left a decoded certificate behind", rehearsal)
        guide = LAB.read_text(encoding="utf-8")
        for name in (*SIGNING, "windows-signing", "WINDOWS_SIGNING_ENABLED"):
            self.assertIn(f"`{name}`", guide)
        self.assertIn("environment secrets", guide)
        self.assertIn("deployment branches to `main` only", guide)

    def test_the_installer_holds_the_zips_files_and_is_uploaded_with_its_sha256(self):
        portable = workflow_jobs()["portable"]
        steps = job_steps(portable)
        names = [text.splitlines()[0] for text in steps]
        archive = names.index("name: Assemble versioned ZIP")
        installer = names.index("name: Build the installer from the same files")
        self.assertLess(archive, installer)
        self.assertIn("Copy-Item -LiteralPath $zips[0].FullName -Destination $zip", steps[archive])
        self.assertIn("[IO.Compression.ZipFile]::ExtractToDirectory($zip, $dist)", steps[archive])
        self.assertIn("STUDIO_DIST: ${{ steps.archive.outputs.dist }}", steps[installer])
        self.assertIn("-Source $env:STUDIO_DIST", steps[installer])
        self.assertIn(
            "STUDIO_SETUP_SHA256: ${{ needs.signing.outputs.installer-sha256 }}", steps[installer]
        )
        self.assertIn(
            "Copy-Item -LiteralPath $setups[0].FullName -Destination $setup", steps[installer]
        )
        signed = step(
            workflow_jobs()["signing"],
            "Sign the executable and build the signed installer from the same files",
        )
        self.assertLess(
            signed.index("./tools/windows/sign.ps1"),
            signed.index("CreateFromDirectory($dist, $zip"),
        )
        self.assertIn("build_installer.ps1 -Source $dist", signed)
        self.assertIn("'signed-payload.zip'", signed)
        self.assertIn("-Name 'signed-setup'", signed)
        frozen = step(workflow_jobs()["freeze"], "Assemble unsigned frozen ZIP")
        self.assertIn("'frozen-input.zip'", frozen)
        self.assertIn("sha256=$((Get-FileHash -LiteralPath $zip", frozen)
        digest = step(portable, "Link the verified package")
        self.assertIn("installer-sha256=$setupSha256", digest)
        self.assertIn("-SHA256SUMS.txt", digest)
        self.assertIn(
            "path: ${{ steps.digest.outputs.sums }}", step(portable, "Upload the checksums")
        )
        for output in ("installer-artifact-id", "installer-sha256", "older-installer-artifact-id"):
            self.assertRegex(portable, rf"\n      {output}: \$\{{\{{ steps\.[\w-]+\.outputs\.")

    def test_a_fresh_runner_installs_upgrades_an_older_build_and_removes_studio(self):
        deploy = workflow_jobs()["deploy-installer"]
        self.assertIn("    needs: portable\n", deploy)
        self.assertIn("    runs-on: windows-2025\n", deploy)
        self.assertNotIn("setup-python", deploy)  # Studio brings its own Python
        for output in ("installer-artifact-id", "older-installer-artifact-id", "artifact-id"):
            self.assertIn(f"artifact-ids: ${{{{ needs.portable.outputs.{output} }}}}", deploy)
        for digest in ("installer-sha256", "sha256", "older-sha256"):
            self.assertIn(f": ${{{{ needs.portable.outputs.{digest} }}}}\n", deploy)
        check = step(deploy, "Install, upgrade and remove Studio silently")
        for parameter in ("Setup", "OlderSetup", "Zip", "Version", "OlderVersion", "Commit"):
            self.assertRegex(
                check, rf"(?s)\./tools/windows/deploy_check\.ps1 .*-{parameter} \$env:"
            )
        older = step(workflow_jobs()["portable"], "Build an older installer for the upgrade check")
        self.assertIn("-Build 0", older)
        self.assertNotIn("secrets.", older)
        script = (WINDOWS / "deploy_check.ps1").read_text(encoding="utf-8")
        for name in ("Install-Studio", "Test-SameFiles", "Test-Package", "Remove-Studio"):
            self.assertIn(f"function {name}(", script)

    def test_the_check_uses_the_guides_commands_and_the_installers_id(self):
        guide = LAB.read_text(encoding="utf-8")
        iss = (WINDOWS / "studio.iss").read_text(encoding="utf-8")
        script = (WINDOWS / "deploy_check.ps1").read_text(encoding="utf-8")
        (app_id,) = re.findall(r'^#define AppId "([0-9A-F-]{36})"$', iss, re.M)
        self.assertIn("AppId={{{#AppId}}", iss)
        self.assertIn(rf"Uninstall\{{{app_id}}}_is1", guide)  # the detection rule
        self.assertIn("'#define AppId \"([0-9A-F-]{36})\"'", script)  # read from studio.iss
        self.assertEqual(guide.count(SILENT), 2)  # to install and to remove
        self.assertIn("$silent = @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART')", script)

    def test_a_folder_outside_program_files_is_prepared_and_checked_as_the_guide_says(self):
        guide = LAB.read_text(encoding="utf-8")
        script = (WINDOWS / "deploy_check.ps1").read_text(encoding="utf-8")
        (protection,) = re.findall(r"^\$protection = '(.+)'$", script, re.M)
        # Administrators and SYSTEM may change everything and Users read and run, and nothing comes from the drive
        self.assertEqual(
            protection,
            '/inheritance:r /grant:r "*S-1-5-32-544:(OI)(CI)F" "*S-1-5-18:(OI)(CI)F" '
            '"*S-1-5-32-545:(OI)(CI)RX"',
        )
        # The check runs the guide's command through cmd.exe, where mkdir stops it if the folder exists
        self.assertIn(f'\nmkdir "D:\\Apps" && icacls "D:\\Apps" {protection}\n', guide)
        self.assertIn(
            """$command = 'mkdir "{0}" && icacls "{0}" {1}' -f $Folder, $protection""", script
        )
        self.assertIn('/DIR="D:\\Apps\\AeroSystems Studio"', guide)
        self.assertNotIn('Add `/DIR="', guide)  # no folder without the permissions
        main = script.split("\ntry {\n", 1)[1]
        self.assertLess(
            main.index("New-ProtectedFolder $labFolder"), main.index("'install-older-build'")
        )
        self.assertLess(
            main.index("Test-NewFolderOnDrive"), main.index("New-ProtectedFolder $labFolder")
        )
        for folder in ("$defaultFolder", "$chosenFolder", "$movedFolder"):
            self.assertIn(f"\n    Test-Protected {folder}\n", main)
        self.assertIn("$chosenFolder = Join-Path $labFolder $appName", script)
        self.assertIn('$movedFolder = Join-Path $labFolder "Moved\\$appName"', script)
        # Logs go where only administrators can create a file, not where a user can create one of the same name
        logs = re.findall(r'/LOG="([^"]+)"', guide)
        self.assertEqual(len(logs), 2)
        for log in logs:
            self.assertRegex(log, r"^C:\\Windows\\Logs\\aerosystems-studio-(install|remove)\.log$")

    def test_removal_keeps_each_users_files_where_the_guide_says(self):
        guide = LAB.read_text(encoding="utf-8")
        script = (WINDOWS / "deploy_check.ps1").read_text(encoding="utf-8")
        self.assertEqual(
            (settings.ORGANIZATION, settings.APPLICATION), ("AeroSystems Studio", "settings")
        )
        self.assertEqual(crashes._log_directory().name, "AeroSystems Studio")
        for folder, name in (("APPDATA", "settings.ini"), ("LOCALAPPDATA", "crash.log")):
            self.assertIn(f"`%{folder}%\\AeroSystems Studio\\{name}`", guide)
            self.assertIn(f'Join-Path $env:{folder} "$appName\\{name}"', script)
        # The installed Studio reports its own two files to deploy_check.ps1, which compares them with these
        with mock.patch.dict(os.environ):
            os.environ.pop(
                settings.VARIABLE, None
            )  # the user's own settings file; reading it creates nothing
            lines = package_smoke()._user_files().splitlines()
        reported = dict(
            re.fullmatch(r"(Settings file|Crash log): (.+)", line).groups() for line in lines
        )
        self.assertEqual(
            Path(reported["Settings file"]).parts[-2:], ("AeroSystems Studio", "settings.ini")
        )
        self.assertEqual(
            Path(reported["Crash log"]).parts[-2:], ("AeroSystems Studio", "crash.log")
        )
        self.assertIn("'^(Settings file|Crash log): (.+)$'", script)
        # Refuse an existing user's files before invoking either installer.
        guard = script.index("$chosenFolder, $userSettings, $userCrashLog, $shortcut")
        self.assertLess(guard, script.index("Install-Studio $Setup 'install'"))
        self.assertNotIn("Remove-Item -LiteralPath $zipFolder", script)
        # Setup writes only in its program folder and the Start menu, and removal takes only what it put there
        iss = (WINDOWS / "studio.iss").read_text(encoding="utf-8")
        self.assertNotRegex(
            iss, r"(?i)\{(userappdata|localappdata|commonappdata|userdocs|userdesktop|%)"
        )
        self.assertNotRegex(iss, r"(?im)^\[(UninstallDelete|UninstallRun|Registry|Tasks)\]")

    def test_the_guide_names_every_request_and_every_place_studio_writes(self):
        guide = LAB.read_text(encoding="utf-8")
        self.assertIn(f"`{tutor.OLLAMA}/api/tags`", guide)
        # Qt's file dialogs keep the folders last used, under Qt's own key for every Qt program
        self.assertIn(
            r"`HKEY_CURRENT_USER\Software\QtProject\OrganizationDefaults\FileDialog`", guide
        )

    def test_the_download_pages_send_it_staff_to_lab_deployment(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        section = readme.split("\n## Download or run from source\n", 1)[1].split("\n## ", 1)[0]
        self.assertIn("](docs/lab-deployment.md)", section)
        download = (ROOT / "docs" / "windows-download.md").read_text(encoding="utf-8")
        self.assertIn("](lab-deployment.md)", download)


if __name__ == "__main__":
    unittest.main()
