import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory


SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "build_final.py"


class BuildFinalTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name) / "thesis"
        self.root.mkdir()
        self.manifest = self.root.parent / "manifest.json"
        self.output = self.root / "exports" / "final.md"

    def write(self, path, content):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)

    def run_build(self, paths):
        self.manifest.write_text(json.dumps(paths), encoding="utf-8")
        return subprocess.run(
            [sys.executable, "-X", "utf8", str(SCRIPT), str(self.root), str(self.manifest)],
            capture_output=True,
            encoding="utf-8",
        )

    def test_builds_in_manifest_order_and_is_repeatable(self):
        self.write("chapters/z.md", "# Введение\r\n".encode())
        self.write("chapters/a.md", "# Заключение".encode())
        self.write("chapters/chapter.md", b"derived")
        self.write("chapters/a_summary.md", b"summary")
        self.write("literature/bibliography.md", "# Библиография\n".encode())
        paths = ["chapters/z.md", "chapters/a.md", "literature/bibliography.md"]
        expected = "# Введение\n\n# Заключение\n\n# Библиография\n".encode()
        for _ in range(2):
            result = self.run_build(paths)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(self.output.read_bytes(), expected)

    def test_body_export_excludes_marked_entries(self):
        self.write("chapters/intro.md", "# Введение\n\nТекст [1].".encode())
        self.write("literature/bibliography.md", "# Список литературы\n\n1. Источник.".encode())
        result = self.run_build(["chapters/intro.md", {"path": "literature/bibliography.md", "body": False}])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Источник", self.output.read_text(encoding="utf-8"))
        body = (self.root / "exports" / "final_body.md").read_text(encoding="utf-8")
        self.assertEqual(body, "# Введение\n\nТекст [1].\n")

    def test_body_export_falls_back_to_bibliography_heading(self):
        self.write("all.md", "Текст.\n\n# Список литературы\n\n1. Источник.".encode())
        result = self.run_build(["all.md"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.root / "exports" / "final_body.md").read_text(encoding="utf-8"), "Текст.\n")

    def test_internal_identifiers_block_the_export(self):
        self.write("exports/final.md", b"previous")
        self.write("intro.md", "Вопрос RQ01 решает задачу T01 [S001] и `T02` в коде.".encode())
        result = self.run_build(["intro.md"])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("RQ01", result.stderr)
        self.assertNotIn("T02", result.stderr)
        self.assertEqual(self.output.read_bytes(), b"previous")
        self.manifest.write_text(json.dumps(["intro.md"]), encoding="utf-8")
        allowed = subprocess.run(
            [sys.executable, "-X", "utf8", str(SCRIPT), str(self.root), str(self.manifest), "--allow-internal-ids"],
            capture_output=True, encoding="utf-8")
        self.assertEqual(allowed.returncode, 0, allowed.stderr)

    def test_invalid_input_preserves_previous_export(self):
        self.write("section.md", b"section")
        self.write("bad.md", b"\xff")
        self.write("exports/final.md", b"previous")
        for paths, error in (
            ([], "non-empty"),
            (["section.md", "./section.md"], "Duplicate"),
            (["../outside.md"], "outside"),
            (["section.md", "missing.md"], "missing.md"),
            (["bad.md"], "UTF-8"),
            (["exports/final.md"], "cannot be a source"),
            (["exports/final_body.md"], "cannot be a source"),
            ([{"path": "section.md", "body": "no"}], "Expected"),
        ):
            with self.subTest(paths=paths):
                result = self.run_build(paths)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(error, result.stderr)
                self.assertEqual(self.output.read_bytes(), b"previous")
