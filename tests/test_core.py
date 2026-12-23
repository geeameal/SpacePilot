import os
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path

from core import Rule, clean, scan, largest_files, format_size

NOW = time.time()
OLD = NOW - 40 * 86400


class CleanupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        # resolve the system temp path, which may itself be a platform symlink
        self.root = Path(self.temp.name).resolve()
        self.cache = self.root / "cache"
        self.cache.mkdir()
        self.rule = Rule("Test cache", self.cache, 14, (".tmp",), False)

    def tearDown(self):
        self.temp.cleanup()

    def make(self, name, age=OLD, data=b"123"):
        p = self.cache / name
        p.parent.mkdir(exist_ok=True, parents=True)
        p.write_bytes(data)
        os.utime(p, (age, age))
        return p

    def test_cleanup_only_approved_old_snapshot(self):
        old = self.make("old.tmp")
        recent = self.make("recent.tmp", NOW)
        project = self.make("field-data.gpkg")
        nested = self.make("nested/other.tmp")
        items = scan((self.rule,), NOW)
        self.assertEqual([c.path for c in items], [old])
        self.assertEqual(clean(items, (self.rule,), NOW), (1, 3, 0))
        self.assertFalse(old.exists())
        for p in (recent, project, nested):
            self.assertTrue(p.exists())

    def test_changed_file_and_unauthorized_rule_are_skipped(self):
        p = self.make("old.tmp")
        items = scan((self.rule,), NOW)
        p.write_bytes(b"changed")
        self.assertEqual(clean(items, (self.rule,), NOW), (0, 0, 1))
        os.utime(p, (OLD, OLD))
        items = scan((self.rule,), NOW)
        self.assertEqual(clean(items, (), NOW), (0, 0, 1))
        self.assertTrue(p.exists())

    def test_reject_outside_root(self):
        self.make("old.tmp")
        item = scan((self.rule,), NOW)[0]
        outside = self.root / "outside.tmp"
        outside.write_bytes(b"123")
        os.utime(outside, (OLD, OLD))
        self.assertEqual(clean([replace(item, path=outside)], (self.rule,), NOW), (0,0,1))
        self.assertTrue(outside.exists())

    def test_hardlink_is_skipped(self):
        p = self.make("old.tmp")
        try:
            os.link(p, self.root / "hardlink")
        except OSError:
            self.skipTest("Hardlinks unavailable")
        self.assertEqual(scan((self.rule,), NOW), [])

    def test_links_not_followed(self):
        outside = self.root / "outside"
        outside.mkdir()
        p = outside / "data.tmp"
        p.write_bytes(b"123")
        os.utime(p, (OLD, OLD))
        try:
            (self.cache / "link").symlink_to(outside, target_is_directory=True)
            (self.cache / "file.tmp").symlink_to(p)
        except OSError:
            self.skipTest("Symlink privilege unavailable")
        self.assertEqual(scan((Rule("recursive", self.cache, 14),), NOW), [])
        self.assertTrue(p.exists())

    def test_large_file_scan_is_read_only(self):
        a = self.make("one.gpkg", data=b"x"*100)
        b = self.make("two.tif", data=b"x"*200)
        self.assertEqual(largest_files(self.cache, 1, 1), [(200, str(b))])
        self.assertTrue(a.exists())
        self.assertTrue(b.exists())
        self.assertEqual(format_size(1024), "1.0 KiB")


if __name__ == "__main__":
    unittest.main()
