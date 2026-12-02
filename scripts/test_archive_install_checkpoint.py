import contextlib
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from night_signal_archive_install_checkpoint import record,verify


class Checkpoint(unittest.TestCase):
    def git(self,*args):
        return subprocess.check_output(["git",*args],cwd=self.root,text=True,
                                       stderr=subprocess.DEVNULL).strip()
    def put(self,path,body):
        p=self.root/path
        p.parent.mkdir(parents=True,exist_ok=True)
        p.write_text(body)
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root=Path(t.name)
        self.git("init","-q")
        self.git("config","user.name","test");self.git("config","user.email","test@example.invalid")
        self.day="2026-11-28"
        self.dest=f"archive-recovery/corrected/{self.day}/"
        self.put(".night-signal-issue-date","2026-12-01\n")
        self.put("site/index.html","latest")
        self.put("site/2026-12-01/index.html","latest")
        self.put(f"archive-corrections/{self.day}/request.json","{}")
        self.git("add",".");self.git("commit","-qm","trigger")
        self.trigger=self.git("rev-parse","HEAD")
        self.put(f"site/corrections/{self.day}/index.html","corrected")
        self.put(self.dest+"issue.json","{}")
        self.put(self.dest+"preflight.json",json.dumps({"issue_date":self.day,"archive_render_verified":True}))
        self.git("add",".")
        with contextlib.redirect_stdout(io.StringIO()):
            record(self.root,self.trigger,"123",self.day)
        self.git("add",".");self.git("commit","-qm","installed")
    def assert_rejected(self):
        with self.assertRaises(ValueError),contextlib.redirect_stdout(io.StringIO()):
            verify(self.root,self.trigger,"123",self.day)
    def test_same_run(self):
        with contextlib.redirect_stdout(io.StringIO()):
            x=verify(self.root,self.trigger,"123",self.day)
        self.assertEqual(x["install_run_id"],"123")
    def test_other_run(self):
        with self.assertRaises(ValueError):
            verify(self.root,self.trigger,"456",self.day)
    def test_later_commit(self):
        self.put("unrelated","new")
        self.git("add",".");self.git("commit","-qm","different")
        self.assert_rejected()
    def test_dirty_tree(self):
        self.put("site/index.html","wrong")
        self.assert_rejected()
    def test_different_site_tree(self):
        self.put(f"site/corrections/{self.day}/index.html","tampered")
        self.git("add",".");self.git("commit","--amend","--no-edit","-q")
        self.assert_rejected()
    def test_existing_receipt(self):
        self.put(self.dest+"reader-verification.json","{}")
        self.assert_rejected()
    def test_unrelated_amendment(self):
        self.put("unrelated","new")
        self.git("add",".");self.git("commit","--amend","--no-edit","-q")
        self.assert_rejected()

if __name__=="__main__":
    unittest.main()
