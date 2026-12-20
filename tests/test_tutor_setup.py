"""Set up the tutor (the owner's decision of 18 December 2026): Studio's settings file, the Home page's question, the
check of Ollama on this computer and the dialog that reports it.

Every test has a settings file of its own. The dialog's tests ask a stand-in Ollama on a port of its own on 127.0.0.1,
so a real Ollama on this computer is never asked.
"""

import gc
import http.server
import importlib.util
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings, QThreadPool, QTimer
from PySide6.QtGui import QTextDocument
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QPushButton

from aerostudio import settings, tutor
from aerostudio.tutor_setup import TutorSetup
from aerostudio.window import Studio

ROOT = Path(__file__).resolve().parents[1]
# Where the window has the model pulled: Ollama's guide for Windows names Command Prompt and PowerShell. The command
# has a line of its own, so that it is read and copied whole.
TERMINAL = "Command Prompt or PowerShell" if sys.platform == "win32" else "a terminal"
PULL_STEP = f"In {TERMINAL}, pull the model that Studio recommends:\nollama pull qwen3:1.7b\n"


class StandInOllama:
    """Stands in for Ollama on this computer, on a port of its own on 127.0.0.1, while a test runs.

    It answers GET /api/tags with its models, and anything else with 404, as Ollama does. It records the method and
    path of every request. While `held` is clear, it waits before it answers. `reply`, when set, is the status and the
    body of every answer.
    """

    def __init__(self, test, models=(), reply=None):
        self.models, self.reply, self.requests = list(models), reply, []
        self.held = threading.Event()
        self.held.set()
        stand_in = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def answer(self):
                stand_in.requests.append((self.command, self.path))
                stand_in.held.wait(10)
                if stand_in.reply is not None:
                    status, body = stand_in.reply
                elif self.command == "GET" and self.path == "/api/tags":
                    models = [
                        item if isinstance(item, dict) else {"name": item, "model": item}
                        for item in stand_in.models
                    ]
                    status, body = 200, json.dumps({"models": models}).encode()
                else:
                    status, body = 404, b"404 page not found"
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = answer

            def log_message(self, *_):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, args=(0.05,), daemon=True).start()
        test.addCleanup(self.close)
        test.enterContext(mock.patch.object(tutor, "OLLAMA", self.address))

    @property
    def address(self):
        return f"http://127.0.0.1:{self.server.server_port}"

    def close(self):
        self.held.set()
        self.server.shutdown()
        self.server.server_close()


def closed_address():
    """An address on this computer where nothing listens."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return f"http://127.0.0.1:{probe.getsockname()[1]}"


def plain(widget):
    """The text of a label as a reader sees it."""
    document = QTextDocument()
    document.setHtml(widget.text())
    return document.toPlainText()


def wait(app, condition, seconds=10):
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.005)
    return condition()


class SettingsTests(unittest.TestCase):
    def setUp(self):
        self.file = self.enterContext(settings.temporary())

    def raw(self):
        return QSettings(str(self.file), QSettings.Format.IniFormat)

    def test_the_variable_names_the_file_and_the_answers_are_kept_there(self):
        self.assertEqual(os.environ[settings.VARIABLE], str(self.file))
        self.assertEqual(Path(settings.store().fileName()), self.file)
        self.assertEqual(settings.tutor(), (settings.UNANSWERED, ""))
        self.assertFalse(self.file.exists())  # reading writes nothing
        settings.set_tutor(settings.OLLAMA, " qwen3:1.7b ")
        self.assertEqual(settings.tutor(), (settings.OLLAMA, "qwen3:1.7b"))
        self.assertEqual([path.name for path in self.file.parent.iterdir()], [self.file.name])
        self.assertEqual(sorted(self.raw().allKeys()), ["tutor/model", "tutor/state"])
        settings.set_tutor(settings.DECLINED)
        self.assertEqual(settings.tutor(), (settings.DECLINED, ""))
        self.assertEqual(self.raw().allKeys(), ["tutor/state"])
        for answer in ((settings.OLLAMA, ""), (settings.UNANSWERED, ""), ("anthropic", "m")):
            with self.subTest(answer), self.assertRaises(ValueError):
                settings.set_tutor(*answer)
        self.assertEqual(settings.tutor(), (settings.DECLINED, ""))

    def test_a_temporary_file_is_new_and_the_variable_comes_back(self):
        with settings.temporary() as inner:
            self.assertNotEqual(inner, self.file)
            self.assertEqual(settings.tutor(), (settings.UNANSWERED, ""))
            settings.set_tutor(settings.DECLINED)
            self.assertTrue(inner.exists())
        self.assertFalse(inner.parent.exists())
        self.assertEqual(os.environ[settings.VARIABLE], str(self.file))
        self.assertEqual(settings.tutor(), (settings.UNANSWERED, ""))
        with mock.patch.dict(os.environ):
            del os.environ[settings.VARIABLE]
            with settings.temporary():
                pass
            self.assertNotIn(settings.VARIABLE, os.environ)

    def test_without_the_variable_the_file_is_the_users_own(self):
        # QSettings.setPath() moves the user's folder for this test, so that the real one is never read
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        ini, user = QSettings.Format.IniFormat, QSettings.Scope.UserScope
        probe = QSettings(ini, user, "aerostudio-probe", "probe").fileName()
        QSettings.setPath(ini, user, str(folder))
        self.addCleanup(QSettings.setPath, ini, user, str(Path(probe).parent.parent))
        with mock.patch.dict(os.environ):
            del os.environ[settings.VARIABLE]
            expected = folder / "AeroSystems Studio" / "settings.ini"
            self.assertEqual(Path(settings.store().fileName()), expected)
            settings.set_tutor(settings.OLLAMA, "qwen3:1.7b")
            self.assertEqual(settings.tutor(), (settings.OLLAMA, "qwen3:1.7b"))
        self.assertTrue(expected.is_file())
        self.assertEqual(settings.tutor(), (settings.UNANSWERED, ""))

    def test_an_answer_that_this_copy_cannot_use_counts_as_declined(self):
        for state, model in (
            ("ollama", None),
            ("ollama", "  "),
            ("ollama", "qwen3\n1.7b"),
            ("ollama", "q" * 201),
            ("anthropic", "some-model"),
            ("yes", None),
            (3, None),
        ):
            with self.subTest(state=state, model=model):
                raw = self.raw()
                raw.clear()
                raw.setValue("tutor/state", state)
                if model is not None:
                    raw.setValue("tutor/model", model)
                raw.sync()
                del raw
                self.assertEqual(settings.tutor(), (settings.DECLINED, ""))
        # A value with a comma that is not in quotes is read as a list
        self.file.write_text("[tutor]\nstate=ollama\nmodel=qwen3,1.7b\n", encoding="utf-8")
        self.assertEqual(settings.tutor(), (settings.DECLINED, ""))

    def test_a_file_that_cannot_be_written_is_a_plain_error(self):
        blocker = self.file.parent / "a file"
        blocker.write_text("", encoding="utf-8")  # where the file's folder would have to be
        unwritable = blocker / "settings.ini"
        with mock.patch.dict(os.environ, {settings.VARIABLE: str(unwritable)}):
            with self.assertRaises(OSError) as caught:
                settings.set_tutor(settings.DECLINED)
            self.assertIn("could not save", str(caught.exception))
            self.assertIn(str(unwritable), str(caught.exception))
            self.assertEqual(settings.tutor(), (settings.UNANSWERED, ""))

    def suite_runner(self):
        """tests/run_desktop_suite.py as a module, whose runs keep their settings files in this test's folder."""
        spec = importlib.util.spec_from_file_location(
            "run_desktop_suite_for_test", ROOT / "tests" / "run_desktop_suite.py"
        )
        runner = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(runner)
        runner.OwnSettings.folder = self.file.parent
        runner.OwnSettings.variable = settings.VARIABLE
        return runner

    def test_the_suite_gives_each_test_a_settings_file_of_its_own(self):
        runner, seen = self.suite_runner(), []

        def record(name):
            seen.append((name, Path(os.environ[settings.VARIABLE])))

        class First(unittest.TestCase):
            def test_it(self):
                record("first test")
                settings.set_tutor(
                    settings.DECLINED
                )  # an answer that nothing after this test may read

        class Next(unittest.TestCase):
            @classmethod
            def setUpClass(cls):
                record("set-up of the next class")
                cls.answer = settings.tutor()

            def test_it(self):
                record("next test")

        tests = unittest.TestSuite(
            unittest.defaultTestLoader.loadTestsFromTestCase(case) for case in (First, Next)
        )
        with mock.patch.dict(os.environ):
            result = runner.OwnSettings(io.StringIO(), True, 0)
            tests.run(result)
        self.assertTrue(result.wasSuccessful(), result.errors + result.failures)
        self.assertEqual(
            [name for name, _ in seen], ["first test", "set-up of the next class", "next test"]
        )
        self.assertEqual(len({path for _, path in seen}), 3)
        for _, path in seen:
            self.assertEqual(path.parent, self.file.parent)
        self.assertEqual(Next.answer, (settings.UNANSWERED, ""))

    def test_the_suite_collects_garbage_on_the_main_thread_only(self):
        # Python collects in whichever thread makes the next object. A worker that frees a closed dialog's Python
        # objects while the main thread deletes the dialog can crash Qt.
        runner, threads, made, before = self.suite_runner(), [], [], gc.isenabled()

        class Busy(unittest.TestCase):
            def test_a_worker_makes_many_objects(self):
                # They stay in use, so a collection is due when this test ends, whatever ran before it
                worker = threading.Thread(
                    target=lambda: made.extend([] for _ in range(10 * gc.get_threshold()[0]))
                )
                worker.start()
                worker.join()

        def collecting(phase, info):
            threads.append(threading.current_thread())

        class Watched(runner.OwnSettings):  # notes the collections while the runner decides on them
            def startTestRun(self):
                super().startTestRun()
                gc.callbacks.append(collecting)

            def stopTestRun(self):
                gc.callbacks.remove(collecting)
                super().stopTestRun()

        with mock.patch.dict(os.environ):
            result = unittest.TextTestRunner(io.StringIO(), resultclass=Watched).run(
                unittest.defaultTestLoader.loadTestsFromTestCase(Busy)
            )
        self.assertTrue(result.wasSuccessful(), result.errors + result.failures)
        self.assertEqual(set(threads), {threading.main_thread()})
        self.assertEqual(gc.isenabled(), before)

    def test_a_test_module_that_runs_alone_has_a_settings_file_of_its_own(self):
        # python -m unittest tests.test_model imports the package tests first, and no runner gives files out
        script = f"import os, tests; print(os.environ[{settings.VARIABLE!r}])"

        def named(environment):
            done = subprocess.run(
                [sys.executable, "-c", script],
                cwd=ROOT,
                env=environment,
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertEqual(done.returncode, 0, done.stderr)
            return Path(done.stdout.strip())

        others = {name: value for name, value in os.environ.items() if name != settings.VARIABLE}
        for environment in (others, {**others, settings.VARIABLE: " "}):
            with self.subTest(variable=environment.get(settings.VARIABLE)):
                path = named(environment)
                self.assertEqual(path.name, "settings.ini")
                self.assertTrue(path.parent.name.startswith("aerostudio-settings-"), path)
                self.assertFalse(path.parent.exists())  # removed when the run ends
        # A file that the variable already names is kept, as the suite's runner names one
        self.assertEqual(named({**others, settings.VARIABLE: str(self.file)}), self.file)


class OllamaCheckTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(settings.temporary())

    def test_the_models_that_can_explain_are_listed(self):
        server = StandInOllama(
            self,
            [
                "qwen3:8b",
                {"name": "qwen3:1.7b", "capabilities": ["completion", "tools", "thinking"]},
                {"name": "qwen3-embedding:0.6b", "capabilities": ["tools", "embedding"]},
                {
                    "name": "gpt-oss:120b-cloud",
                    "remote_model": "gpt-oss:120b",
                    "remote_host": "https://ollama.com:443",
                },
                "qwen3:8b",  # listed twice
                7,
                {"name": ""},
                {"name": "bad\nname"},
                {"model": "without-a-name"},
            ],
        )
        found = tutor.ollama_models()
        self.assertEqual(found.models, ("qwen3:8b", "qwen3:1.7b"))
        self.assertEqual(found.left_out, ("qwen3-embedding:0.6b", "gpt-oss:120b-cloud"))
        self.assertEqual(server.requests, [("GET", "/api/tags")])

    def test_ollama_without_a_model(self):
        server = StandInOllama(self, [])
        self.assertEqual(tutor.ollama_models(), tutor.Ollama((), ()))
        self.assertEqual(server.requests, [("GET", "/api/tags")])

    def test_nothing_or_something_else_at_the_address_is_a_plain_error(self):
        address = closed_address()
        with mock.patch.object(tutor, "OLLAMA", address):
            with self.assertRaises(tutor.TutorError) as caught:
                tutor.ollama_models()
        self.assertEqual(str(caught.exception), f"Nothing answers at {address}.")
        self.assertNotIsInstance(caught.exception, tutor.NotOllama)
        server = StandInOllama(self, reply=(404, b"404 page not found"))
        for reply in (
            (404, b"404 page not found"),
            (500, b"{}"),
            (200, b"<html>Another program</html>"),
            (200, b'{"models": "none"}'),
            (200, b'{"tags": []}'),
            (200, b"[]"),
        ):
            server.reply = reply
            # A TutorError of its own, so that Set up the tutor can say that another program may hold the address
            with self.subTest(reply), self.assertRaises(tutor.NotOllama) as caught:
                tutor.ollama_models()
            self.assertIsInstance(caught.exception, tutor.TutorError)
            self.assertIn("but not as Ollama does", str(caught.exception))
            self.assertNotIn("Another program", str(caught.exception))
        # A smaller limit, as replies of some 64 kB over a socket on this computer lose their end on some machines
        server.reply = (200, b" " * 2049)
        with (
            mock.patch.object(tutor, "REPLY_LIMIT", 2048),
            self.assertRaisesRegex(tutor.TutorError, "larger than 2 kB"),
        ):
            tutor.ollama_models()
        self.assertEqual({method for method, _ in server.requests}, {"GET"})

    def test_only_this_computer_is_asked_and_never_through_a_proxy(self):
        StandInOllama(self, ["qwen3:1.7b"])
        with mock.patch.dict(os.environ, {"http_proxy": "http://proxy.example:80", "no_proxy": ""}):
            self.assertEqual(tutor.ollama_models().models, ("qwen3:1.7b",))
        with mock.patch("socket.create_connection") as connect:
            for address in ("http://192.0.2.1:11434", "https://ollama.example", "file:///C:/x"):
                with self.subTest(address), self.assertRaises(tutor.TutorError):
                    tutor.ollama_models(address)
            connect.assert_not_called()

    def test_a_slow_or_cancelled_check_is_abandoned(self):
        server = StandInOllama(self, ["qwen3:1.7b"])
        server.held.clear()
        with mock.patch.object(tutor, "CHECK_SECONDS", 0.3):
            with self.assertRaisesRegex(tutor.TutorError, "did not answer within 0.3 s"):
                tutor.ollama_models()
        cancelled = threading.Event()
        threading.Timer(0.2, cancelled.set).start()
        start = time.monotonic()
        with self.assertRaisesRegex(tutor.TutorError, "cancelled"):
            tutor.ollama_models(cancelled=cancelled)
        self.assertLess(time.monotonic() - start, 2)


class SetupDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.file = self.enterContext(settings.temporary())

    def open(self):
        dialog = TutorSetup()
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.close)
        dialog.show()
        self.app.processEvents()
        return dialog

    def checked(self, dialog):
        """The dialog, once its check has ended."""
        self.assertTrue(wait(self.app, lambda: dialog.job is None))
        return dialog

    def test_without_ollama_it_says_how_to_get_it(self):
        address = closed_address()
        with mock.patch.object(tutor, "OLLAMA", address):
            dialog = self.checked(self.open())
        text = plain(dialog.outcome)
        self.assertTrue(
            text.startswith(
                f"Studio cannot reach Ollama on this computer. Nothing answers at {address}.\n"
                "Install Ollama from ollama.com.\nStart Ollama.\n"
            ),
            text,
        )
        for words in (
            "Studio cannot reach Ollama on this computer.",
            "Install Ollama from ollama.com",
            "Start Ollama",
            PULL_STEP,  # where to type it, and who recommends the model
            "Check again",
        ):
            self.assertIn(words, text)
        self.assertNotIn("the guide", text)  # the window links to no guide
        self.assertNotIn("Another program", text)
        self.assertIn('href="https://ollama.com"', dialog.outcome.text())
        # In Studio, a model is also an aircraft's or a battery's: the introduction says which kind
        words = " ".join(plain(item) for item in dialog.findChildren(QLabel))
        self.assertIn(
            "The tutor lets a language model on this computer explain the excerpts", words
        )
        self.assertFalse(dialog.use_button.isEnabled())
        self.assertTrue(dialog.choice.isHidden())
        self.assertTrue(dialog.check_button.isEnabled())
        self.assertTrue(dialog.decline_button.isEnabled())
        self.assertEqual(dialog.windowTitle(), "Set up the tutor")
        self.assertFalse(self.file.exists())  # looking remembers nothing

    def test_another_program_at_ollamas_address_is_named(self):
        # Installing and starting Ollama cannot help while another program holds its address
        server = StandInOllama(self, reply=(404, b"404 page not found"))
        dialog = self.checked(self.open())
        text = plain(dialog.outcome)
        self.assertIn("Studio cannot reach Ollama on this computer.", text)
        self.assertIn(f"Something answers at {server.address}, but not as Ollama does.", text)
        self.assertIn(
            "Another program may be using the address that Ollama needs. Close that program, start "
            "Ollama and then select Check again.",
            text,
        )
        self.assertNotIn("Install Ollama", text)
        self.assertFalse(dialog.use_button.isEnabled())
        self.assertTrue(dialog.check_button.isEnabled())
        # Once Ollama answers there, Check again finds its model
        server.reply = None
        server.models[:] = ["qwen3:1.7b"]
        dialog.check_button.click()
        self.checked(dialog)
        self.assertTrue(dialog.use_button.isEnabled())
        self.assertEqual(server.requests, [("GET", "/api/tags")] * 2)

    def test_ollama_without_a_model_says_how_to_pull_one(self):
        embedding = {"name": "qwen3-embedding:0.6b", "capabilities": ["embedding"]}
        server = StandInOllama(self, [embedding])
        dialog = self.checked(self.open())
        text = plain(dialog.outcome)
        self.assertIn("Ollama is running, but it has no model that can explain", text)
        self.assertIn(PULL_STEP, text)
        self.assertNotIn("the guide", text)
        self.assertIn(
            "Studio leaves out 1 model that writes no text or that Ollama runs on another computer.",
            text,
        )
        self.assertFalse(dialog.use_button.isEnabled())
        self.assertTrue(dialog.choice.isHidden())
        # Check again finds the model once it has been pulled
        cloud = {"name": "gpt-oss:20b-cloud", "remote_host": "https://ollama.com:443"}
        server.models += ["qwen3:1.7b", cloud]
        dialog.check_button.click()
        self.checked(dialog)
        self.assertTrue(dialog.use_button.isEnabled())
        self.assertIn(
            "Studio leaves out 2 models that write no text or that Ollama runs on another computer.",
            plain(dialog.outcome),
        )
        self.assertEqual(server.requests, [("GET", "/api/tags")] * 2)

    def test_with_models_the_chosen_one_is_remembered(self):
        server = StandInOllama(self, ["qwen3:8b", "qwen3:1.7b", "<b>llama3.2:3b</b>"])
        dialog = self.checked(self.open())
        self.assertIn("Ollama is running with 3 models that can explain", plain(dialog.outcome))
        self.assertIn("Studio recommends qwen3:1.7b.", plain(dialog.outcome))
        self.assertTrue(dialog.choice.isVisible())
        names = [dialog.models.itemData(index) for index in range(dialog.models.count())]
        self.assertEqual(names, ["qwen3:8b", "qwen3:1.7b", "<b>llama3.2:3b</b>"])
        self.assertEqual(dialog.models.currentData(), "qwen3:1.7b")  # the guide's model first
        self.assertEqual(dialog.models.currentText(), "qwen3:1.7b (recommended)")
        self.assertEqual(dialog.models.accessibleName(), "Model")
        self.assertTrue(dialog.use_button.isEnabled())
        dialog.models.setCurrentIndex(2)
        dialog.use_button.click()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(settings.tutor(), (settings.OLLAMA, "<b>llama3.2:3b</b>"))
        # Opened again, it names the answer and starts from that model; Don't use the tutor turns it off
        dialog = self.checked(self.open())
        self.assertEqual(
            dialog.answer_note.text(), "Now: the tutor uses <b>llama3.2:3b</b> in Ollama."
        )
        self.assertEqual(dialog.models.currentData(), "<b>llama3.2:3b</b>")
        dialog.decline_button.click()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(settings.tutor(), (settings.DECLINED, ""))
        self.assertEqual(self.checked(self.open()).answer_note.text(), "Now: the tutor is off.")
        self.assertEqual({method for method, _ in server.requests}, {"GET"})

    def test_a_model_whose_name_the_settings_cannot_keep_is_not_offered(self):
        server = StandInOllama(self, ["q" * 201, "qwen3:8b"])
        dialog = self.checked(self.open())
        self.assertEqual(
            [dialog.models.itemData(index) for index in range(dialog.models.count())], ["qwen3:8b"]
        )
        text = plain(dialog.outcome)
        self.assertIn("Ollama is running with 1 model that can explain", text)
        self.assertIn("Studio leaves out 1 model whose name has more than 200 characters.", text)
        self.assertNotIn("writes no text", text)
        server.models[:] = ["q" * 201, "r" * 300]
        dialog.check_button.click()
        self.checked(dialog)
        text = plain(dialog.outcome)
        self.assertIn("Ollama is running, but it has no model that can explain", text)
        self.assertIn("Studio leaves out 2 models whose names have more than 200 characters.", text)
        self.assertFalse(dialog.use_button.isEnabled())

    def test_a_check_that_waits_for_a_thread_is_taken_off_the_queue_when_the_window_closes(self):
        pool, released = QThreadPool.globalInstance(), threading.Event()
        self.addCleanup(pool.setMaxThreadCount, pool.maxThreadCount())
        self.addCleanup(pool.waitForDone, 5000)
        self.addCleanup(released.set)
        pool.setMaxThreadCount(1)
        pool.start(lambda: released.wait(10))  # other work that fills the pool
        with mock.patch.object(
            tutor, "ollama_models", side_effect=AssertionError("looked")
        ) as look:
            dialog = self.open()
            job = dialog.job
            start = time.monotonic()
            dialog.close()
            self.assertLess(time.monotonic() - start, 0.5)  # the window does not wait for it
            released.set()
            self.assertTrue(pool.waitForDone(5000))
            look.assert_not_called()
        self.assertFalse(job.ended.is_set())  # it never ran

    def test_the_window_stays_usable_while_it_looks_and_closing_ends_the_check(self):
        server = StandInOllama(self, ["qwen3:1.7b"])
        server.held.clear()
        start = time.monotonic()
        dialog = self.open()
        self.assertLess(time.monotonic() - start, 1)  # it does not wait for Ollama
        self.assertTrue(wait(self.app, lambda: server.requests))
        self.assertIn("Looking for Ollama at", plain(dialog.outcome))
        self.assertFalse(dialog.use_button.isEnabled())
        self.assertFalse(dialog.check_button.isEnabled())
        job = dialog.job
        dialog.close()
        self.assertTrue(job.cancelled.is_set())
        self.assertTrue(job.ended.is_set())  # its worker has ended
        server.held.set()
        self.assertTrue(QThreadPool.globalInstance().waitForDone(5000))
        self.app.processEvents()
        # A late answer changes nothing
        self.assertIn("Looking for Ollama at", plain(dialog.outcome))
        self.assertFalse(self.file.exists())

    def test_an_answer_can_be_given_while_it_looks(self):
        server = StandInOllama(self, ["qwen3:1.7b"])
        server.held.clear()
        dialog = self.open()
        self.assertTrue(wait(self.app, lambda: server.requests))
        job = dialog.job
        dialog.decline_button.click()
        self.assertTrue(job.ended.is_set())
        self.assertEqual(settings.tutor(), (settings.DECLINED, ""))
        self.assertFalse(dialog.isVisible())

    def test_an_unexpected_error_in_the_check_is_reported(self):
        with (
            mock.patch.object(tutor, "ollama_models", side_effect=RuntimeError("broken")),
            self.assertLogs("aerostudio.tutor_setup", "ERROR"),
        ):
            dialog = self.checked(self.open())
        text = plain(dialog.outcome)
        self.assertIn("An unexpected error occurred.", text)
        self.assertIn("ollama pull qwen3:1.7b", text)
        self.assertTrue(dialog.check_button.isEnabled())

    def test_the_window_grows_until_all_that_it_says_shows(self):
        # It opens while it looks, with one short line, and then says more
        with mock.patch.object(tutor, "OLLAMA", closed_address()):
            dialog = self.checked(self.open())
        self.app.processEvents()
        texts = [item for item in dialog.findChildren(QLabel) if item.wordWrap()]
        self.assertEqual(len(texts), 2)  # the introduction and the outcome
        for text in texts:
            with self.subTest(text.text()[:40]):
                self.assertGreaterEqual(text.height(), text.heightForWidth(text.width()))
        # No generic monospace font, which Qt may match to a symbol font (review finding SHELL-13)
        self.assertNotIn("<code>", dialog.outcome.text())
        self.assertIn("<b>ollama pull qwen3:1.7b</b>", dialog.outcome.text())


class HomeQuestionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.file = self.enterContext(settings.temporary())

    def studio(self):
        window = Studio()
        self.addCleanup(self.close, window)
        window.show_workspace("home")
        window.show()
        self.app.processEvents()
        return window

    @staticmethod
    def close(window):
        with mock.patch.object(window, "confirm_changes", return_value=True):
            window.close()
        window.deleteLater()

    @staticmethod
    def click(window, text):
        card = window.home.tutor_card
        next(item for item in card.findChildren(QPushButton) if item.text() == text).click()

    def test_the_home_page_asks_until_not_now_and_remembers_the_answer(self):
        with mock.patch.object(tutor, "ollama_models", side_effect=AssertionError("checked")):
            window = self.studio()  # looks for no Ollama at start-up
        card = window.home.tutor_card
        self.assertTrue(card.isVisible())
        # A card on the page, not a question in the way
        self.assertIsNone(QApplication.activeModalWidget())
        words = " ".join(item.text() for item in card.findChildren(QLabel))
        self.assertIn("Set up the tutor?", words)
        # In Studio, a model is also an aircraft's or a battery's: the question says which kind
        self.assertIn(
            "The tutor lets a language model on this computer explain the excerpts", words
        )
        self.assertIn("It needs Ollama", words)
        self.assertIn("Help → Set up the tutor…", words)
        buttons = [item.text() for item in card.findChildren(QPushButton)]
        self.assertEqual(buttons, ["Set up the tutor…", "Not now"])
        self.assertFalse(self.file.exists())  # asking writes nothing
        self.click(window, "Not now")
        self.assertTrue(card.isHidden())
        self.assertEqual(settings.tutor(), (settings.DECLINED, ""))
        # A new window remembers the answer
        self.assertTrue(self.studio().home.tutor_card.isHidden())

    def test_finishing_the_setup_answers_the_question(self):
        StandInOllama(self, ["qwen3:8b", "qwen3:1.7b"])
        window = self.studio()
        seen = []

        def answer():
            dialog = QApplication.activeModalWidget()
            seen.append((type(dialog), dialog.parent()))
            self.assertTrue(wait(self.app, lambda: dialog.job is None))
            dialog.models.setCurrentIndex(dialog.models.findData("qwen3:8b"))
            dialog.use_button.click()

        QTimer.singleShot(0, answer)
        self.click(window, "Set up the tutor…")
        self.assertEqual(seen, [(TutorSetup, window)])
        self.assertTrue(window.home.tutor_card.isHidden())
        self.assertEqual(settings.tutor(), (settings.OLLAMA, "qwen3:8b"))
        self.assertTrue(self.studio().home.tutor_card.isHidden())

    def test_closing_the_setup_without_an_answer_keeps_the_question(self):
        StandInOllama(self, [])
        window = self.studio()

        def close():
            dialog = QApplication.activeModalWidget()
            self.assertTrue(wait(self.app, lambda: dialog.job is None))
            dialog.reject()

        QTimer.singleShot(0, close)
        self.click(window, "Set up the tutor…")
        self.assertTrue(window.home.tutor_card.isVisible())
        self.assertEqual(settings.tutor(), (settings.UNANSWERED, ""))
        self.assertFalse(self.file.exists())

    def test_an_answer_that_cannot_be_saved_still_hides_the_question_for_now(self):
        window = self.studio()
        warned = []
        with (
            mock.patch.object(settings, "set_tutor", side_effect=OSError("No room.")),
            mock.patch("aerostudio.home_panel.warn", lambda *args: warned.append(args[1:])),
        ):
            self.click(window, "Not now")
        self.assertTrue(window.home.tutor_card.isHidden())
        ((title, text),) = warned
        self.assertEqual(title, "Set up the tutor")
        self.assertIn("No room.", text)
        self.assertIn("ask again", text)
        self.assertTrue(self.studio().home.tutor_card.isVisible())


if __name__ == "__main__":
    unittest.main()
