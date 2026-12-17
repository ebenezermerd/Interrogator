import json
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import ROOT, make_repo  # noqa: E402

IQ = os.path.join(ROOT, "scripts", "iq.py")


class CliTest(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory(prefix="iqcli-")
        self.env = dict(os.environ, IQ_HOME=self.home.name)

    def tearDown(self):
        self.home.cleanup()

    def iq(self, *args, ok=True):
        p = subprocess.run([sys.executable, IQ, *args], capture_output=True, text=True,
                           env=self.env, cwd=tempfile.gettempdir())
        if ok:
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        return p

    def js(self, *args):
        return json.loads(self.iq(*args).stdout)

    def test_full_flow(self):
        repo = make_repo()
        self.assertEqual(self.js("start", "--cwd", repo)["counts"]["open"], 0)
        area = self.js("area", "add", "--cwd", repo, "--name", "auth", "--paths", "src/auth,src/guards")["id"]
        self.js("area", "set", "--id", str(area), "--status", "in_progress")
        self.js("seen", "--cwd", repo, "JWT auth", "OCR")
        cid = self.js("concept", "add", "--cwd", repo, "--title", "Guards", "--topic", "JWT auth",
                      "--area-id", str(area))["id"]
        q = self.js("question", "add", "--concept", str(cid), "--kind", "why", "--text", "Why a stand-in token?")
        self.assertTrue(q["created"])
        dup = self.js("question", "add", "--concept", str(cid), "--kind", "why", "--text", "why a stand-in TOKEN?")
        self.assertEqual((dup["id"], dup["created"]), (q["id"], False))
        a = self.js("attempt", "--question", str(q["id"]), "--score", "3", "--summary", "dev only", "--gap", "")
        self.assertEqual(a["status"], "understood")
        self.assertEqual(self.js("stats", "--cwd", repo)["overall"], 100)
        full = self.iq("stats", "--full").stdout
        self.assertIn("jwt auth", full)
        self.assertEqual(self.js("end", "--cwd", repo)["counts"]["understood"], 1)
        self.assertFalse(self.js("start", "--cwd", repo)["changed_since_last_run"])
        dry = self.js("tickets", "sync", "--dry-run")
        self.assertEqual(dry["created"], [f"{os.path.basename(repo)}: topics not yet questioned"])

    def test_bad_score_returns_error_json(self):
        repo = make_repo()
        cid = self.js("concept", "add", "--cwd", repo, "--title", "T", "--topic", "x")["id"]
        qid = self.js("question", "add", "--concept", str(cid), "--kind", "what", "--text", "Q?")["id"]
        p = self.iq("attempt", "--question", str(qid), "--score", "4", "--summary", "", "--gap", "", ok=False)
        self.assertEqual(p.returncode, 1)
        self.assertIn("error", json.loads(p.stdout))

    def test_start_in_non_git_dir(self):
        plain = os.path.realpath(tempfile.mkdtemp(prefix="plain-"))
        s = self.js("start", "--cwd", plain)
        self.assertEqual(s["project"]["root"], plain)
        self.assertIsNone(s["head_commit"])
        self.assertIn("counts", self.js("end", "--cwd", plain))
