import json
import os
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import IQTest, make_repo  # noqa: E402
from iqlib import record, tickets  # noqa: E402
from iqlib.tickets import GhError  # noqa: E402


class FakeGh:
    """Records gh argument lists and answers with canned output."""

    def __init__(self, fail_on=None, has_repo=True, projects=None, fields=None):
        self.calls = []
        self.fail_on = fail_on
        self.has_repo = has_repo
        self.projects = projects if projects is not None else []
        self.fields = fields if fields is not None else []
        self.next_issue = 1

    def __call__(self, args):
        self.calls.append(args)
        key = " ".join(args[:2])
        if self.fail_on and self.fail_on in " ".join(args):
            raise GhError(f"boom on {self.fail_on}")
        if key == "repo view":
            if not self.has_repo:
                raise GhError("not found")
            return json.dumps({"name": "understanding"})
        if key == "repo create":
            self.has_repo = True
            return ""
        if key == "project list":
            return json.dumps({"projects": self.projects, "totalCount": len(self.projects)})
        if key == "project create":
            p = {"number": 7, "id": "PVT_1", "title": "Understanding"}
            self.projects.append(p)
            return json.dumps(p)
        if key == "project field-list":
            return json.dumps({"fields": self.fields})
        if key == "project field-create":
            self.fields.append({"id": "F_stage", "name": "Stage", "type": "ProjectV2SingleSelectField",
                                "options": [{"id": "o1", "name": "To learn"}, {"id": "o2", "name": "Learning"},
                                            {"id": "o3", "name": "Understood"}]})
            return json.dumps(self.fields[-1])
        if key == "issue create":
            n = self.next_issue
            self.next_issue += 1
            return f"https://github.com/tester/understanding/issues/{n}\n"
        if key == "project item-add":
            return json.dumps({"id": f"ITEM_{len(self.calls)}"})
        return ""

    def named(self, *prefix):
        return [c for c in self.calls if c[:len(prefix)] == list(prefix)]


class DueTest(IQTest):
    def test_last_due_wednesday_and_sunday(self):
        tue = datetime(2026, 12, 15, 10, 0)  # Tuesday
        self.assertEqual(tickets.last_due(tue), datetime(2026, 12, 13, 0, 0))  # Sunday
        thu = datetime(2026, 12, 17, 9, 0)
        self.assertEqual(tickets.last_due(thu), datetime(2026, 12, 16, 0, 0))  # Wednesday
        self.assertEqual(tickets.last_due(datetime(2026, 12, 16, 0, 0)), datetime(2026, 12, 16, 0, 0))

    def test_is_due_first_time_and_after_run(self):
        now = datetime(2026, 12, 17, 9, 0)
        self.assertTrue(tickets.is_due(self.con, now))
        self.con.execute("insert or replace into meta values ('last_ticket_run', ?)",
                         (datetime(2026, 12, 16, 8, 0).isoformat(),))
        self.assertFalse(tickets.is_due(self.con, now))
        self.assertTrue(tickets.is_due(self.con, datetime(2026, 12, 20, 1, 0)))  # after Sunday


class TicketsTest(IQTest):
    def setUp(self):
        super().setUp()
        self.repo = make_repo()
        self.name = os.path.basename(self.repo)
        self.pid = record.get_project(self.con, self.repo)["id"]
        self.cid = record.add_concept(self.con, self.pid, "Guards", "JWT auth", None)
        for k, v in {"gh_owner": "tester", "project_number": "7", "project_id": "PVT_1", "stage_field_id": "F_stage",
                     "stage_to_learn": "o1", "stage_learning": "o2", "stage_understood": "o3"}.items():
            self.con.execute("insert or replace into meta values (?, ?)", (k, v))
        self.con.commit()
        self.now = datetime.now()

    def q(self, text, cid=None):
        return record.add_question(self.con, cid or self.cid, "why", text)[0]

    def test_desired_groups_by_topic_not_question(self):
        self.q("Why A?")
        self.q("Why B?")
        d = tickets.desired(self.con)
        self.assertEqual(len(d), 1)
        self.assertEqual(d[0]["kind"], "gap")
        self.assertEqual(d[0]["title"], f"{self.name}: understand jwt auth")
        self.assertIn("Why A?", d[0]["body"])
        self.assertIn("Why B?", d[0]["body"])

    def test_desired_unquestioned_topics(self):
        record.mark_seen(self.con, self.pid, ["OCR", "Docker deploys"])
        d = [t for t in tickets.desired(self.con) if t["kind"] == "unquestioned"]
        self.assertEqual(len(d), 1)
        self.assertIsNone(d[0]["topic_id"])
        self.assertEqual(d[0]["title"], f"{self.name}: topics not yet questioned")
        self.assertIn("ocr", d[0]["body"])
        self.assertNotIn("jwt auth", d[0]["body"])

    def test_sync_creates_then_closes(self):
        a = self.q("Why A?")
        gh = FakeGh()
        out = tickets.sync(self.con, gh, self.now)
        self.assertEqual((len(out["created"]), out["errors"]), (1, []))
        self.assertEqual(len(gh.named("issue", "create")), 1)
        self.assertEqual(gh.named("project", "item-edit")[-1][-1], "o1")
        self.assertEqual(self.con.execute("select ticket_id from questions where id=?", (a,)).fetchone()[0], 1)
        self.assertIsNotNone(self.con.execute("select value from meta where key='last_ticket_run'").fetchone())
        record.record_attempt(self.con, a, 3, "", "", False)
        gh2 = FakeGh()
        out2 = tickets.sync(self.con, gh2, self.now + timedelta(seconds=1))
        self.assertEqual(len(out2["closed"]), 1)
        close = gh2.named("issue", "close")[0]
        self.assertIn("Why A?", close[close.index("--comment") + 1])
        self.assertEqual(gh2.named("project", "item-edit")[-1][-1], "o3")
        self.assertEqual(self.con.execute("select state from tickets").fetchone()[0], "closed")

    def test_sync_provisional_keeps_ticket_open_and_moves_learning(self):
        a = self.q("Why A?")
        tickets.sync(self.con, FakeGh(), self.now)
        record.record_attempt(self.con, a, 3, "", "", True)
        gh = FakeGh()
        out = tickets.sync(self.con, gh, self.now)
        self.assertEqual(out["closed"], [])
        self.assertEqual(len(out["moved_learning"]), 1)
        self.assertEqual(gh.named("project", "item-edit")[-1][-1], "o2")
        self.assertEqual(len(gh.named("issue", "edit")), 1)  # body now says provisional
        self.assertEqual(tickets.sync(self.con, FakeGh(), self.now)["moved_learning"], [])

    def test_sync_error_keeps_state(self):
        self.q("Why A?")
        out = tickets.sync(self.con, FakeGh(fail_on="issue create"), self.now)
        self.assertTrue(out["errors"])
        self.assertIsNone(self.con.execute("select value from meta where key='last_ticket_run'").fetchone())
        self.assertEqual(self.con.execute("select count(*) from tickets").fetchone()[0], 0)

    def test_sync_item_add_failure_is_retried_without_duplicate_issue(self):
        self.q("Why A?")
        out = tickets.sync(self.con, FakeGh(fail_on="item-add"), self.now)
        self.assertTrue(out["errors"])
        gh = FakeGh()
        out2 = tickets.sync(self.con, gh, self.now)
        self.assertEqual(out2["errors"], [])
        self.assertEqual(gh.named("issue", "create"), [])
        self.assertEqual(len(gh.named("project", "item-add")), 1)

    def test_sync_without_board_is_an_error(self):
        self.con.execute("delete from meta where key='project_number'")
        self.q("Why A?")
        gh = FakeGh()
        out = tickets.sync(self.con, gh, self.now)
        self.assertIn("tickets setup", out["errors"][0])
        self.assertEqual(gh.calls, [])

    def test_dry_run_calls_nothing(self):
        self.q("Why A?")
        gh = FakeGh()
        out = tickets.sync(self.con, gh, self.now, dry_run=True)
        self.assertEqual(len(out["created"]), 1)
        self.assertEqual(gh.calls, [])
        self.assertEqual(self.con.execute("select count(*) from tickets").fetchone()[0], 0)

    def test_setup_github_idempotent(self):
        self.con.execute("delete from meta where key like 'project%' or key like 'stage%'")
        gh = FakeGh(has_repo=False)
        out = tickets.setup_github(self.con, gh)
        self.assertEqual(out["project_number"], 7)
        self.assertEqual(len(gh.named("repo", "create")), 1)
        self.assertIn("--private", gh.named("repo", "create")[0])
        self.assertEqual(len(gh.named("project", "create")), 1)
        self.assertEqual(len(gh.named("project", "field-create")), 1)
        tickets.setup_github(self.con, gh)
        self.assertEqual(len(gh.named("project", "create")), 1)
        self.assertEqual(len(gh.named("project", "field-create")), 1)
        self.assertEqual(self.con.execute("select value from meta where key='stage_learning'").fetchone()[0], "o2")


class OwnerTest(IQTest):
    def test_owner_from_env_is_kept(self):
        old = os.environ.get("IQ_GH_USER")
        os.environ["IQ_GH_USER"] = "alice"
        try:
            self.assertEqual(tickets.resolve_owner(self.con), "alice")
            os.environ["IQ_GH_USER"] = "bob"
            self.assertEqual(tickets.resolve_owner(self.con), "alice")  # fixed on first use
        finally:
            if old is None:
                os.environ.pop("IQ_GH_USER", None)
            else:
                os.environ["IQ_GH_USER"] = old

    def test_setup_uses_owner(self):
        self.con.execute("insert or replace into meta values ('gh_owner', 'alice')")
        gh = FakeGh(has_repo=False)
        out = tickets.setup_github(self.con, gh)
        self.assertEqual(out["repo"], "alice/understanding")
        self.assertIn("alice/understanding", gh.named("repo", "create")[0])
        self.assertTrue(all("alice" in c for c in gh.named("project", "create")))

    def test_no_owner_is_an_error(self):
        with self.assertRaises(GhError):
            tickets.setup_github(self.con, FakeGh())
