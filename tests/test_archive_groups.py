import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from archive import folder_archive_scan, archive_scan, DAY


class FolderArchiveTests(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory()
        self.root=Path(self.t.name).resolve()
        self.now=time.time()+400*DAY

    def tearDown(self):
        self.t.cleanup()

    def make(self,name,size,age=200):
        p=self.root/name
        p.parent.mkdir(parents=True,exist_ok=True)
        p.write_bytes(b"x"*size)
        stamp=self.now-age*DAY
        os.utime(p,(stamp,stamp))
        return p

    def scan(self,source=None,**kwargs):
        with patch("archive._protected_directory",return_value=False):
            return folder_archive_scan(source or self.root,days=90,minimum_bytes=100,now=self.now,**kwargs)

    def test_whole_folder_includes_small_files_and_sidecars(self):
        self.make("Mapping/regional/cover.shp",80)
        self.make("Mapping/regional/cover.dbf",30)
        self.make("Mapping/regional/cover.shx",10)
        self.make("Mapping/regional/project.qgz",70)
        r=self.scan()
        self.assertEqual(r.count,1)
        g=r.items[0]
        self.assertEqual(g.path,self.root/"Mapping")
        self.assertEqual(g.observed_bytes,190)
        self.assertEqual(g.matching_bytes,150)
        self.assertEqual(g.file_count,4)
        self.assertTrue(g.eligible_for_review)
        self.assertTrue((self.root/"Mapping/regional/project.qgz").exists())

    def test_recent_small_or_unknown_file_blocks_whole_folder(self):
        self.make("Projects/old.zip",300)
        self.make("Projects/sub/current.unknown",1,age=2)
        g=self.scan().items[0]
        self.assertEqual(g.recent_files,1)
        self.assertFalse(g.eligible_for_review)
        self.assertIn("Mixed",g.recommendation)

    def test_docker_excluded_and_runtime_folder_not_recommended(self):
        self.make("Docker/Desktop/resources/wsl/docker-wsl-cli.iso",400)
        self.make("Docker/Desktop/archive.zip",400)
        self.make("PortableApp/manual.pdf",500)
        self.make("PortableApp/app.exe",1)
        good=self.make("Data/old.zip",200)
        r=self.scan()
        self.assertEqual({g.path.name for g in r.items},{"Data","PortableApp"})
        app=next(g for g in r.items if g.path.name=="PortableApp")
        self.assertFalse(app.eligible_for_review)
        self.assertEqual(app.software_files,1)
        with patch("archive._protected_directory",return_value=False):
            files=archive_scan(self.root,days=90,minimum_bytes=100,now=self.now)
        self.assertNotIn("Docker",str([p.path for p in files.items]))

    def test_excluded_descendant_marks_observed_size_incomplete(self):
        self.make("Project/old.pdf",200)
        self.make("Project/cache/hidden.zip",900)
        g=self.scan().items[0]
        self.assertEqual(g.observed_bytes,200)
        self.assertGreater(g.excluded,0)
        self.assertFalse(g.eligible_for_review)

    def test_nonoverlapping_direct_children_and_drill_down(self):
        self.make("Projects/one/old.pdf",200)
        self.make("Projects/two/old.zip",300)
        self.make("loose.zip",400)
        r=self.scan()
        self.assertEqual(r.count,2)
        self.assertEqual(r.total_bytes,900)
        self.assertNotIn(self.root,[g.path for g in r.items])
        self.assertEqual({g.path.name for g in r.items},{"Projects","loose.zip"})
        drilled=self.scan(self.root/"Projects")
        self.assertEqual({g.path.name for g in drilled.items},{"one","two"})
        self.assertEqual(drilled.total_bytes,500)

    def test_cancelled_results_are_never_whole_folder_candidates(self):
        self.make("Old/old.zip",300)
        cancel=threading.Event()
        cancel.set()
        r=self.scan(cancel=cancel)
        self.assertTrue(r.cancelled)
        self.assertFalse(r.items)

    def test_loose_gis_file_not_recommended_for_move(self):
        self.make("coverage.shp",200)
        g=self.scan().items[0]
        self.assertFalse(g.is_folder)
        self.assertFalse(g.eligible_for_review)

if __name__=="__main__":
    unittest.main()
