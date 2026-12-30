"""Verify an extracted Windows distribution through its desktop entry point."""

import sys
import traceback
from pathlib import Path

# The licence texts that LICENSE and docs/third-party-notices.md say the Windows package carries, by their path in
# the bundle (sys._MEIPASS), each with words that only the right text holds. The PySide6 Essentials and shiboken6
# wheels state LGPL-3.0-only, GPL-2.0-only or GPL-3.0-only but carry none of those texts, only Qt's commercial
# notice. library_sources.py copies the three texts from the verified qtbase source archive.
LICENCE_TEXTS = {
    "LICENSE": ("All rights reserved", "reverse engineer it to debug", "-library-sources.zip"),
    "licenses/AeroSystems Studio/LICENSE": (
        "All rights reserved",
        "reverse engineer it to debug",
        "-library-sources.zip",
    ),
    "docs/third-party-notices.md": ("Installed dependencies", "Library sources and replacement"),
    "licenses/Library-notices.txt": (
        "OpenSSL 3",
        "Independent JPEG Group",
        "The FreeType Project",
        "Apache License",
        "HarfBuzz",
    ),
    "licenses/Microsoft-runtime.json": ("Microsoft.VC143.CRT", "sha256", "MSVC/14.4"),
    "licenses/Qt/LGPL-3.0-only.txt": ("GNU LESSER GENERAL PUBLIC LICENSE Version 3, 29 June 2007",),
    "licenses/Qt/GPL-3.0-only.txt": ("GNU GENERAL PUBLIC LICENSE Version 3, 29 June 2007",),
    "licenses/Qt/GPL-2.0-only.txt": ("GNU GENERAL PUBLIC LICENSE Version 2, June 1991",),
    "jsbsim/LICENSE.txt": ("GNU LESSER GENERAL PUBLIC LICENSE Version 2.1, February 1999",),
    "jsbsim/GeographicLib-LICENSE.txt": ("Permission is hereby granted", "Charles Karney"),
    "jsbsim/libexpat-LICENSE.txt": ("Permission is hereby granted", "Expat maintainers"),
    # The terms of the GPL aircraft models in jsbsim/aircraft
    "aerostudio/data/sandbox/licences/GPL-2.0.txt": (
        "GNU GENERAL PUBLIC LICENSE Version 2, June 1991",
    ),
    "licenses/numpy/licenses/LICENSE.txt": ("NumPy Developers",),
    "licenses/CPython/LICENSE.txt": ("PYTHON SOFTWARE FOUNDATION LICENSE VERSION 2",),
    "licenses/pyinstaller/licenses/COPYING.txt": ("The PyInstaller licensing terms",),
    "licenses/setuptools/licenses/LICENSE": (
        "Permission is hereby granted, free of charge",
        "to deal in the Software without restriction",
    ),
    "licenses/setuptools/_vendor/packaging-24.2.dist-info/LICENSE.BSD": (
        "Donald Stufft and individual contributors",
    ),
}


def licence_problems(bundle):
    """Each licence text that LICENSE and the notices page promise but the package at bundle lacks, or holds in
    another form, as a sentence. The bundled data's terms must be the registered files, byte for byte."""
    from aerostudio import datasets

    bundle = Path(bundle)
    problems = []
    for name, phrases in LICENCE_TEXTS.items():
        try:
            text = (bundle / name).read_text(encoding="utf-8", errors="replace")
        except OSError:
            problems.append(f"{name} is missing.")
            continue
        text = " ".join(text.split())  # headings are spread over lines and indented
        problems += [f"{name} does not say {phrase!r}." for phrase in phrases if phrase not in text]
    studio = [bundle / "LICENSE", bundle / "licenses" / "AeroSystems Studio" / "LICENSE"]
    if all(path.is_file() for path in studio) and studio[0].read_bytes() != studio[1].read_bytes():
        problems.append("licenses/AeroSystems Studio/LICENSE differs from LICENSE.")
    numpy = bundle / "licenses" / "numpy"
    own = numpy / "licenses" / "LICENSE.txt"
    if numpy.is_dir() and not any(path.is_file() and path != own for path in numpy.rglob("*")):
        problems.append("licenses/numpy holds no licence of a component that NumPy bundles.")
    terms = [
        {**item, "files": [file for file in item["files"] if _shipped_terms(file)]}
        for item in datasets.registry()
    ]
    for wrong in datasets.verify([item for item in terms if item["files"]], root=bundle):
        problems.append(
            f"{wrong.location} ({wrong.entry}) is missing."
            if wrong.found == "missing"
            else f"{wrong.location} ({wrong.entry}) is not the registered file: SHA-256 {wrong.found}."
        )
    return problems


def _shipped_terms(file):
    """A registered terms file of data that the package carries (the test fixtures under tests/data stay out)."""
    return file["role"] == "terms" and file.get("path", "").startswith("aerostudio/data/")


def aircraft_problems(bundle, keys):
    """Each aircraft in keys that JSBSim cannot load from the bundled files, as a sentence."""
    import jsbsim

    problems = []
    for key in keys:
        fdm = jsbsim.FGFDMExec(str(Path(bundle) / "jsbsim"))
        fdm.set_debug_level(0)
        try:
            reason = "" if fdm.load_model(key) else "JSBSim refused it."
        except Exception as error:
            reason = str(error).strip()
        if reason:
            problems.append(f"The aircraft {key} does not load from the package: {reason}")
    return problems


def _check(window, bundle, report):
    from importlib.metadata import version
    from math import isclose

    import jsbsim
    from PySide6.QtCore import QDir, QFile, QUrl
    from PySide6.QtWidgets import QApplication

    from aerostudio import __version__
    from aerostudio.aero_lab import WingCase, solve, tunnel_runs
    from aerostudio.catalogue import CATALOG
    from aerostudio.flight import FlightCase, run_flight
    from aerostudio.guides import ROOT
    from aerostudio.home_panel import LABS
    from aerostudio.jsbsim_files import packaged
    from aerostudio.measured_battery import load_run, recipe
    from aerostudio.measured_battery_panel import write_report
    from aerostudio.model import load_project, mass_properties

    assert QApplication.platformName() == "windows"
    assert ROOT == bundle
    problems = licence_problems(bundle)
    assert not problems, "Licence texts that the notices promise:\n" + "\n".join(problems)
    assert not list(bundle.rglob("ucrtbase.dll"))
    assert not list(bundle.rglob("api-ms-win-*.dll"))
    assert not list(bundle.rglob("opengl32sw.dll"))
    assert (bundle.parent / "Licence.txt").read_bytes() == (bundle / "LICENSE").read_bytes()
    for package in ("PySide6", "shiboken6", "jsbsim"):
        assert (bundle / package / "__init__.py").is_file(), package
    assert Path(jsbsim.__file__).resolve().is_relative_to(bundle)
    assert window.path == bundle / "examples" / "two-bus-survey.json"
    assert window.project.name == "Two-bus survey aircraft"
    assert window.current_workspace.key == "home"
    assert __version__ in window.windowTitle()
    for key in ("measured-battery", "feeder", "aerodynamics", "cessna"):
        window.show_workspace(key)
        assert window.current_workspace.key == key, key
        assert window.pages.currentWidget().isVisible(), key

    for key, document in (
        ("home", "first-experiments.md"),
        ("configuration", "mass-properties.md"),
        ("feeder", "dc-feeder.md"),
        ("aerodynamics", "aerodynamics-data.md"),
    ):
        window.show_workspace(key)
        guide = window.page_guide()
        assert guide.current == bundle / "docs" / "workspaces.md", key
        assert guide.reader.toPlainText().startswith(window.current_workspace.label), key
        guide.follow(QUrl(document))  # the section's link to the detail
        assert guide.current == bundle / "docs" / document, key
        assert guide.reader.toPlainText().strip(), document
        guide.close()
    guide.follow(QUrl("../aerostudio/data/uiuc_e387/E387C.DRG"))
    assert guide.current.name == "E387C.DRG"
    assert "E387C.DRG" in guide.reader.toPlainText()
    for topic, prefix in (("University labs", "lab"), ("Teaching notes", "teaching")):
        for key in LABS:
            guide.open_topic(topic)
            name = f"{prefix}-{key}.md"
            guide.follow(QUrl(name))
            assert guide.current == bundle / "docs" / name, name
            assert guide.reader.toPlainText().strip(), name
    _check_tutor(window)
    assert QFile.exists("aerostudio:check.svg"), QDir.searchPaths("aerostudio")
    assert CATALOG and len(tunnel_runs()) == 5
    assert isclose(solve(WingCase()).lift_n, 42.15, abs_tol=0.1)
    load_project(bundle / "examples" / "battery-temperature-bench.json")
    window.open_project(bundle / "examples" / "cg-loading-bench.json")
    balance = mass_properties(window.project)
    assert window.current_workspace.key == "configuration" and balance.status == "aft-limit"
    assert isclose(balance.pitch_inertia_kg_m2, 2235.6)

    aircraft = bundle / "jsbsim" / "aircraft"
    keys = packaged(bundle / "aerostudio" / "data" / "sandbox" / "fleet.json")
    assert {path.name for path in aircraft.iterdir() if path.is_dir()} == set(keys)
    problems = aircraft_problems(bundle, keys)
    assert not problems, "\n".join(problems)
    for case in (
        FlightCase(duration_s=15),
        FlightCase(aircraft="J3Cub", altitude_ft=3000, airspeed_kcas=65, duration_s=15),
    ):
        result = run_flight(case)
        assert len(result.samples) == 16, case.aircraft
        assert result.samples[-1].time_s == 15 and result.samples[-1].engine_rpm > 0, case.aircraft
        assert result.engine_version == version("jsbsim")

    # Render the same measured-data report available from the desktop workspace.
    saved_run = report.with_suffix(".json")
    saved_run.write_text(recipe(window.measured_battery.result), encoding="utf-8")
    reopened = load_run(saved_run)
    assert isclose(reopened.cutoff_error_s, 236.0, abs_tol=0.1)
    pdf = report.with_suffix(".pdf")
    write_report(pdf, reopened)
    assert pdf.read_bytes().startswith(b"%PDF-")


def _check_tutor(window):
    """The tutor quotes the build's own guides and, once set up, shows a model's text that passes its check."""
    import json
    import socket
    import threading
    import time
    import urllib.request

    from PySide6.QtWidgets import QApplication

    from aerostudio import settings, tutor
    from aerostudio.tutor_panel import AskGuides

    question = "What does RMSE mean?"
    response = tutor.ask(question)
    assert response.excerpts and not response.left_out, response.left_out
    best = response.excerpts[0]
    assert window.home.tutor_card.isVisibleTo(window.home), (
        "the Home page does not ask about the tutor"
    )
    ask = AskGuides(window)
    assert not ask.use_model.isEnabled(), "a model can be asked before the tutor is set up"
    ask.close()
    # As Set up the tutor does, in the settings file that run() made for this check
    settings.set_tutor(settings.OLLAMA, "stand-in")

    server = socket.create_server(("127.0.0.1", 0))  # stands in for a model server on this computer

    def answer():
        connection, _ = server.accept()
        with connection, connection.makefile("rb") as request:
            size = 0
            while line := request.readline().strip():
                name, _, value = line.partition(b":")
                size = int(value) if name.lower() == b"content-length" else size
            request.read(size)
            message = {"content": f"RMSE is the root mean square error [{best.id}]."}
            body = json.dumps({"choices": [{"message": message, "finish_reason": "stop"}]}).encode()
            head = f"HTTP/1.1 200 OK\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n"
            connection.sendall(head.encode() + body)

    threading.Thread(target=answer, daemon=True).start()
    ask = AskGuides(window)
    assert ask.use_model.isChecked() and ask.model.text() == "stand-in", ask.model.text()
    ask.question.setText(question)
    ask.address.setText(f"http://127.0.0.1:{server.getsockname()[1]}/v1")
    ask.ask_button.click()
    assert best.heading in ask.answer.toPlainText(), ask.status.text()
    deadline = time.monotonic() + 20
    while not ask.status.isHidden() and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.01)
    assert tutor.EXPLANATION_LABEL in ask.answer.toPlainText(), ask.answer.toPlainText()[:300]
    ask.close()
    server.close()
    urllib.request.HTTPSHandler()  # an online service needs the build's TLS libraries


def _user_files():
    """Where this copy of Studio keeps the user's own files, which docs/lab-deployment.md names and which removing
    Studio keeps. The installer's check (tools/windows/deploy_check.ps1) compares them with the guide."""
    from aerostudio import crashes, settings

    return (
        f"Settings file: {Path(settings.store().fileName())}\n"
        f"Crash log: {crashes._log_directory() / 'crash.log'}\n"
    )


def run():
    report = Path(sys.argv[2]).resolve()
    try:
        from PySide6.QtCore import QTimer

        from aerostudio import settings
        from aerostudio.__main__ import main

        assert getattr(sys, "frozen", False), "Run the packaged .exe"
        bundle = Path(sys._MEIPASS).resolve()
        sys.argv[1:] = [str(bundle / "examples" / "two-bus-survey.json"), "--workspace", "home"]
        user_files = _user_files()  # before the check's own settings file replaces the user's

        def on_ready(app, window):
            def verify():
                try:
                    _check(window, bundle, report)
                except Exception:
                    report.write_text(traceback.format_exc(), encoding="utf-8")
                    app.exit(1)
                else:
                    report.write_text(
                        "Windows package smoke passed\n" + user_files, encoding="utf-8"
                    )
                    app.exit(0)

            QTimer.singleShot(0, verify)

        with settings.temporary():  # a new settings file, never the user's own
            return main(on_ready=on_ready)
    except Exception:
        report.write_text(traceback.format_exc(), encoding="utf-8")
        return 1
