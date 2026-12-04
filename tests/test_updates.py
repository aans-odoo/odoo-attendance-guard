"""Version comparison and the installer run behind the "Update now" button."""
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from attendance_guard import updates


class Versions(unittest.TestCase):
    def test_is_newer(self):
        self.assertTrue(updates.is_newer("1.1.0", "1.0.0"))
        self.assertTrue(updates.is_newer("1.10", "1.9"))   # numeric, not text, comparison
        self.assertTrue(updates.is_newer("2", "1.9.9"))
        self.assertFalse(updates.is_newer("1.0.0", "1.0.0"))
        self.assertFalse(updates.is_newer("1.0", "1.0.0"))
        self.assertFalse(updates.is_newer("0.9", "1.0.0"))  # never offer a downgrade

    def test_bad_version(self):
        for text in ("", "1.0-beta", "v1.0", "1..0"):
            with self.assertRaises(ValueError):
                updates.parse_version(text)

    def test_version_in_source(self):
        source = '"""Doc."""\n\n__version__ = "1.2.3"\nAPP_ID = "x"\n'
        self.assertEqual(updates.version_in(source), "1.2.3")
        with self.assertRaises(updates.UpdateError):
            updates.version_in("<html>404</html>")

    def test_own_version_is_valid(self):
        updates.parse_version(updates.__version__)
        source = (Path(updates.__file__).parent / "__init__.py").read_text()
        self.assertEqual(updates.version_in(source), updates.__version__)


class RunInstaller(unittest.TestCase):
    def setUp(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        for name, value in (("CACHE_DIR", tmp), ("LOG_FILE", tmp / "update.log")):
            patcher = mock.patch.object(updates, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_script(self, script):
        with mock.patch.object(updates, "_download", return_value=script):
            updates.run_installer()

    def test_success(self):
        self.run_script("#!/usr/bin/env bash\necho fine\n")
        self.assertIn("fine", updates.LOG_FILE.read_text())

    def test_failure_reports_last_line(self):
        script = "#!/usr/bin/env bash\necho step\nprintf '\\033[1;31m✗\\033[0m %s\\n' 'No space left' >&2\nexit 1\n"
        with self.assertRaisesRegex(updates.UpdateError, "^No space left$"):
            self.run_script(script)

    def test_rejects_non_script(self):
        with self.assertRaises(updates.UpdateError):
            self.run_script("<html>Rate limited</html>")


if __name__ == "__main__":
    unittest.main()
