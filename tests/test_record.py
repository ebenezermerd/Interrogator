import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import IQTest, make_repo
from iqlib import db, record


class StorageTest(IQTest):
    def test_schema_idempotent(self):
        con2 = db.connect()
        names = {r[0] for r in con2.execute("select name from sqlite_master where type='table'")}
        con2.close()
        for t in ["projects", "areas", "topics", "topic_seen", "concepts",
                  "questions", "attempts", "tickets", "meta"]:
            self.assertIn(t, names)

    def test_project_from_subfolder_same_record(self):
        repo = make_repo()
        a = record.get_project(self.con, repo)
        b = record.get_project(self.con, os.path.join(repo, "src"))
        self.assertEqual(a["id"], b["id"])
        self.assertEqual(a["name"], os.path.basename(repo))
        self.assertIsNotNone(record.head_commit(repo))

    def test_project_non_git_folder(self):
        plain = os.path.realpath(tempfile.mkdtemp(prefix="plain-"))
        p = record.get_project(self.con, plain)
        self.assertEqual(p["path"], plain)
        self.assertIsNone(record.head_commit(plain))
