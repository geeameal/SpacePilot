import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from archive import archive_scan, ArchiveCandidate, DAY, is_protected_name


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        # In Windows fixtures are created today. Simulate a later scan so that
        # both last-access/write and original creation time are testable.
        self.now = time.time() + DAY * 400
        self.old = self.now - DAY * 365

    def tearDown(self):
        self.temp.cleanup()

    def make(self, name, size=200, age=None):
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x" * size)
        date = self.old if age is None else self.now - DAY * age
        os.utime(p, (date, date))
        return p

    def scan(self, **kwargs):
        # Real temp paths live in protected Temp/AppData. Explicitly permit
        # the temporary test root only; descendant filtering stays active.
        with patch("archive._protected_directory", return_value=False):
            return archive_scan(self.root, days=90, minimum_bytes=100, now=self.now, **kwargs)

    def test_old_large_files_rank_by_size_and_do_not_delete(self):
        a = self.make("old.pdf", 200)
        b = self.make("mapping/old.tif", 300)
        recent = self.make("active.gpkg", 400, age=5)
        small = self.make("small.zip", 10)
        exe = self.make("program.exe", 600)
        unknown = self.make("unknown.bin", 800)
        r = self.scan(limit=1)
        self.assertEqual(r.count, 2)
        self.assertEqual(r.total_bytes, 500)
        self.assertEqual(r.items[0].path, b)
        self.assertEqual(r.items[0].category, "GIS / mapping")
        self.assertEqual(r.items[0].recommendation, "Review whole GIS project")
        for p in [a,b,recent,small,exe,unknown]:
            self.assertTrue(p.exists())

    def test_recent_access_protects_old_modified_file(self):
        p = self.make("accessed.pdf", 200)
        os.utime(p, (self.now - DAY * 2, self.old))
        self.assertEqual(self.scan().count, 0)

    def test_protected_and_software_directories(self):
        for file in ("Windows/old.pdf", "AppData/a.jpg", "OneDrive - Office/report.pdf",
                     "node_modules/x/archive.zip", "Project/.git/index", "Project/old.pdf",
                     "Env/pyvenv.cfg", "Env/old.tif"):
            self.make(file, 300)
        good = self.make("UserData/pictures.jpg", 150)
        result = self.scan()
        self.assertEqual([item.path for item in result.items], [good])
        self.assertTrue(is_protected_name("Program Files"))

    def test_progress_reports_exact_final_totals(self):
        self.make("old.pdf", 200)
        self.make("old.zip", 400)
        reports=[]
        result=self.scan(progress=lambda n,m,b,path:reports.append((n,m,b,path)))
        self.assertEqual(reports[-1][:3],(2,2,600))
        self.assertEqual(result.count,2)

    def test_cancellation_returns_explicit_partial_status(self):
        self.make("old.pdf")
        cancel = threading.Event()
        cancel.set()
        result = self.scan(cancel=cancel)
        self.assertTrue(result.cancelled)
        self.assertEqual(result.count, 0)

    def test_reparse_link_not_followed(self):
        outside = self.root / "outside"
        outside.mkdir()
        self.make("outside/old.pdf")
        try:
            (self.root / "redirect").symlink_to(outside, target_is_directory=True)
        except OSError:
            self.skipTest("Symlink privilege unavailable")
        r = self.scan()
        self.assertEqual(r.count, 1)


if __name__ == "__main__":
    unittest.main()
