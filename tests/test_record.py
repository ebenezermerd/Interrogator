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


class RecordOpsTest(IQTest):
    def setUp(self):
        super().setUp()
        self.repo = make_repo()
        self.pid = record.get_project(self.con, self.repo)["id"]
        self.cid = record.add_concept(self.con, self.pid, "How auth guards work", "JWT auth", None)

    def q(self, text="What does the guard check?", kind="what", cid=None):
        qid, created = record.add_question(self.con, cid or self.cid, kind, text)
        self.assertTrue(created)
        return qid

    def status(self, qid):
        return self.con.execute("select status, passed_at from questions where id=?", (qid,)).fetchone()

    def test_topic_normalised(self):
        self.assertEqual(record.topic_id(self.con, "JWT auth"), record.topic_id(self.con, "jwt  Auth"))
        self.assertEqual(self.con.execute("select count(*) from topics").fetchone()[0], 1)

    def test_duplicate_question_rejected(self):
        qid = self.q("Why a stand-in token?")
        other = record.add_concept(self.con, self.pid, "Other", "Docker", None)
        again, created = record.add_question(self.con, other, "why", "  why a STAND-IN token? ")
        self.assertEqual((again, created), (qid, False))

    def test_invalid_kind_and_score(self):
        with self.assertRaises(ValueError):
            record.add_question(self.con, self.cid, "how", "x")
        qid = self.q()
        with self.assertRaises(ValueError):
            record.record_attempt(self.con, qid, 4, "", "", False)

    def test_first_try_pass_is_understood(self):
        qid = self.q()
        self.assertEqual(record.record_attempt(self.con, qid, 3, "good", "", False), "understood")
        self.assertIsNotNone(self.status(qid)["passed_at"])

    def test_pass_after_explanation_is_provisional(self):
        qid = self.q()
        self.assertEqual(record.record_attempt(self.con, qid, 1, "partial", "missed why", False), "open")
        self.assertEqual(record.record_attempt(self.con, qid, 3, "good", "", True), "provisional")
        self.assertIsNone(self.status(qid)["passed_at"])

    def test_recheck_pass_makes_understood(self):
        qid = self.q()
        record.record_attempt(self.con, qid, 3, "", "", True)
        self.assertEqual(record.record_attempt(self.con, qid, 3, "", "", False), "understood")

    def test_recheck_miss_reopens(self):
        qid = self.q()
        record.record_attempt(self.con, qid, 3, "", "", True)
        self.assertEqual(record.record_attempt(self.con, qid, 1, "", "gap", False), "open")

    def test_understood_stays_understood_after_explained_pass(self):
        qid = self.q()
        record.record_attempt(self.con, qid, 3, "", "", False)
        self.assertEqual(record.record_attempt(self.con, qid, 3, "", "", True), "understood")

    def test_concept_understood_when_all_questions_understood(self):
        a, b = self.q("A?"), self.q("B?")
        cstat = lambda: self.con.execute("select status from concepts where id=?", (self.cid,)).fetchone()[0]
        record.record_attempt(self.con, a, 3, "", "", False)
        self.assertEqual(cstat(), "open")
        record.record_attempt(self.con, b, 3, "", "", True)
        self.assertEqual(cstat(), "open")
        record.record_attempt(self.con, b, 3, "", "", False)
        self.assertEqual(cstat(), "understood")

    def test_start_lists_rechecks_before_open(self):
        prov, missed, fresh = self.q("P?"), self.q("M?"), self.q("F?")
        record.record_attempt(self.con, prov, 3, "", "", True)
        record.record_attempt(self.con, missed, 0, "", "no idea", False)
        s = record.start(self.con, self.repo)
        for k in ["project", "last_run_commit", "head_commit", "changed_since_last_run", "areas",
                  "rechecks", "open_questions", "current_concept", "counts", "seen_topics",
                  "profile", "tickets_due"]:
            self.assertIn(k, s)
        self.assertEqual([r["id"] for r in s["rechecks"]], [prov])
        self.assertEqual([r["id"] for r in s["open_questions"]], [missed])
        self.assertEqual(s["open_questions"][0]["tries"], 1)
        self.assertEqual([r["id"] for r in s["current_concept"]["unasked"]], [fresh])
        self.assertEqual(s["counts"], {"understood": 0, "provisional": 1, "open": 2})
        self.assertIsNone(s["changed_since_last_run"])
        self.assertTrue(s["tickets_due"])  # never synced yet

    def test_seen_and_areas_in_start(self):
        record.mark_seen(self.con, self.pid, ["OCR", "ocr", "Prisma migrations"])
        aid = record.add_area(self.con, self.pid, "auth module", "src/auth")
        record.set_area(self.con, aid, "in_progress")
        with self.assertRaises(ValueError):
            record.set_area(self.con, aid, "done")
        s = record.start(self.con, self.repo)
        self.assertEqual(sorted(s["seen_topics"]), ["jwt auth", "ocr", "prisma migrations"])
        self.assertEqual(s["areas"], [{"id": aid, "name": "auth module", "status": "in_progress"}])

    def test_end_stores_commit_and_start_sees_change(self):
        record.end(self.con, self.repo)
        self.assertFalse(record.start(self.con, self.repo)["changed_since_last_run"])

    def test_end_without_git_stores_null_commit(self):
        plain = os.path.realpath(tempfile.mkdtemp(prefix="plain-"))
        out = record.end(self.con, plain)
        row = self.con.execute("select last_run_at, last_run_commit from projects where path=?", (plain,)).fetchone()
        self.assertIsNotNone(row["last_run_at"])
        self.assertIsNone(row["last_run_commit"])
        self.assertIn("counts", out)


class ReviewFixTest(IQTest):
    def setUp(self):
        super().setUp()
        self.repo = make_repo()
        self.pid = record.get_project(self.con, self.repo)["id"]
        self.cid = record.add_concept(self.con, self.pid, "Guards", "JWT auth", None)

    def test_non_git_subfolder_joins_parent_project(self):
        plain = os.path.realpath(tempfile.mkdtemp(prefix="plain-"))
        os.makedirs(os.path.join(plain, "Deliverables"))
        a = record.get_project(self.con, plain)
        b = record.get_project(self.con, os.path.join(plain, "Deliverables"))
        self.assertEqual(a["id"], b["id"])

    def test_duplicate_reports_status_and_ignores_punctuation(self):
        qid, _ = record.add_question(self.con, self.cid, "why", "Why JWT?")
        record.record_attempt(self.con, qid, 3, "", "", False)
        res = record.add_question(self.con, self.cid, "why", "why jwt")
        self.assertEqual(res, (qid, False))
        self.assertEqual(record.question_status(self.con, qid), "understood")

    def test_start_lists_known_concepts(self):
        s = record.start(self.con, self.repo)
        self.assertEqual(s["known_concepts"], [{"title": "Guards", "topic": "jwt auth", "status": "open"}])

    def test_open_questions_carry_topic_and_ticket(self):
        qid, _ = record.add_question(self.con, self.cid, "why", "Why JWT?")
        record.record_attempt(self.con, qid, 1, "", "gap", False)
        self.con.execute("insert into tickets(project_id, topic_id, kind, issue_number, created_at) "
                         "values (?, (select topic_id from concepts where id=?), 'gap', 12, 'x')", (self.pid, self.cid))
        self.con.execute("update questions set ticket_id = 1 where id = ?", (qid,))
        self.con.commit()
        q = record.start(self.con, self.repo)["open_questions"][0]
        self.assertEqual((q["topic"], q["ticket"]), ("jwt auth", 12))
