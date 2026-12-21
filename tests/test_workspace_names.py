"""SHELL-19: workspace names shown in tooltips come from the WORKSPACES registry, and guides use Studio's words."""

import ast
import os
import re
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QTextDocument
from PySide6.QtWidgets import QApplication

from aerostudio import model
from aerostudio.architecture import _Node
from aerostudio.workspaces import DEFAULT_WORKSPACE, WORKSPACES_BY_KEY


class WorkspaceNameTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_architecture_node_tooltip_names_a_real_workspace(self):
        part = model.default_project().components[0]
        node = _Node(part)
        self.addCleanup(node.deleteLater)
        document = QTextDocument()
        document.setHtml(node.toolTip())
        tooltip = document.toPlainText()
        target = tooltip.splitlines()[-1]
        self.assertTrue(target.startswith("Open in "), target)
        name = target.removeprefix("Open in ")
        labels = {w.label for w in WORKSPACES_BY_KEY.values()}
        self.assertIn(name, labels)
        self.assertEqual(name, WORKSPACES_BY_KEY[DEFAULT_WORKSPACE].label)
        self.assertNotIn("Designer", tooltip)

    def test_readme_workspace_table_uses_workspace_labels(self):
        text = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
        table = text.split("| Workspace | Behavior and assumptions |", 1)[1]
        names = []
        for line in table.splitlines()[2:]:
            if not line.startswith("|"):
                break
            names.append(re.match(r"\|\s*([^|]+?)\s*\|", line).group(1))
        self.assertGreaterEqual(len(names), 6)
        labels = {w.label for w in WORKSPACES_BY_KEY.values()}
        self.assertEqual([n for n in names if n not in labels], [])


class WorksheetNameTests(unittest.TestCase):
    """What a worksheet sets in bold is on the screen in the same words. The owner could not find a name from a lab."""

    ROOT = Path(__file__).resolve().parents[1]
    NOT_NAMES = re.compile(
        r"[×÷−=]|^\d|^Re \d|^P1$"
    )  # sums, readings and symbols, also set in bold
    ELSEWHERE = {"Error, fitted on A (W)", "Yes"}  # a heading made of parts, and Qt's own button

    def test_the_names_in_bold_are_in_the_program(self):
        strings = set()
        for path in (self.ROOT / "aerostudio").glob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    # a column's title can stand on two lines
                    strings.add(node.value.replace("&&", "&").replace("\n", " "))
        program = "\n".join(strings)
        docs = self.ROOT / "docs"
        sheets = [
            docs / "first-experiments.md",
            docs / "university-labs.md",
            *docs.glob("lab-0*.md"),
        ]
        self.assertEqual(len(sheets), 7)
        for sheet in sheets:
            text = sheet.read_text(encoding="utf-8")
            names = {
                name.strip()
                for bold in re.findall(r"\*\*(.+?)\*\*", text)
                for name in bold.split("→")
            }
            missing = {
                name
                for name in names - self.ELSEWHERE
                if name not in program and not self.NOT_NAMES.search(name)
            }
            with self.subTest(sheet.name):
                self.assertEqual(missing, set())


if __name__ == "__main__":
    unittest.main()
