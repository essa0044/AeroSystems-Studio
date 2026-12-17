"""SHELL-19: workspace names shown in tooltips come from the WORKSPACES registry."""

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


if __name__ == "__main__":
    unittest.main()
