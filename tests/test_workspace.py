from pathlib import Path
import tempfile
import unittest
from bugfixer.workspace import prepare_copy, valid_source, WorkspaceError
from bugfixer.autonomous import apply_edits
from bugfixer.runner import validate_test_id


class WorkspaceTests(unittest.TestCase):
    def test_non_test_edit_and_diff(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "math.py"
            path.write_text("def add(a, b):\n    return a - b\n")
            patch, rel = apply_edits(Path(tmp), {"file": "math.py", "old": "return a - b", "new": "return a + b"})
            self.assertIn("+    return a + b", patch)
            self.assertEqual(rel, ["math.py"])
            self.assertIn("return a + b", path.read_text())

    def test_duplicate_or_missing_original_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "math.py"
            path.write_text("x=1\nx=1\n")
            with self.assertRaises(WorkspaceError):
                apply_edits(Path(tmp), {"file": "math.py", "old": "x=1", "new": "x=2"})

    def test_test_file_and_traversal_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test_math.py"
            path.write_text("x=1")
            with self.assertRaises(WorkspaceError):
                valid_source(Path(tmp), "test_math.py")
            with self.assertRaises(WorkspaceError):
                valid_source(Path(tmp), "../elsewhere.py")

    def test_bad_test_id_rejected(self):
        for value in ["../../etc/passwd", "-k malicious", "tests/test_x.py;rm -rf .", "/etc/passwd"]:
            with self.assertRaises(ValueError):
                validate_test_id(value)

    def test_source_remains_unchanged(self):
        with tempfile.TemporaryDirectory() as repo:
            source = Path(repo) / "math.py"
            source.write_text("x=1")
            temp, copied = prepare_copy(Path(repo))
            try:
                (copied / "math.py").write_text("x=2")
                self.assertEqual(source.read_text(), "x=1")
            finally:
                import shutil
                shutil.rmtree(temp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
