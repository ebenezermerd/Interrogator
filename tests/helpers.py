import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

from iqlib import db  # noqa: E402


def make_repo() -> str:
    """A temp git repo with one commit and a src/ subfolder."""
    path = os.path.realpath(tempfile.mkdtemp(prefix="iqrepo-"))
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
    subprocess.run(["git", "init", "-q", path], check=True, env=env)
    os.makedirs(os.path.join(path, "src"))
    with open(os.path.join(path, "src", "a.txt"), "w") as f:
        f.write("a\n")
    subprocess.run(["git", "-C", path, "add", "."], check=True, env=env)
    subprocess.run(["git", "-C", path, "commit", "-qm", "init"], check=True, env=env)
    return path


class IQTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="iqhome-")
        self._old = os.environ.get("IQ_HOME")
        os.environ["IQ_HOME"] = self._tmp.name
        self.con = db.connect()

    def tearDown(self):
        self.con.close()
        if self._old is None:
            os.environ.pop("IQ_HOME", None)
        else:
            os.environ["IQ_HOME"] = self._old
        self._tmp.cleanup()
