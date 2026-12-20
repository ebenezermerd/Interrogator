"""Learning tickets on the GitHub Project board of whoever runs Interrogator."""
import json
import os
import subprocess
from datetime import datetime, timedelta
from typing import Callable, Dict, List, Optional

REPO_NAME = "understanding"
BOARD = "Understanding"
STAGES = {"To learn": "stage_to_learn", "Learning": "stage_learning", "Understood": "stage_understood"}
DUE_WEEKDAYS = (2, 6)  # Wednesday, Sunday

Runner = Callable[[List[str]], str]


class GhError(Exception):
    pass


def _gh(args, env=None) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(["gh", *args], capture_output=True, text=True, env=env, timeout=30)
    except (OSError, subprocess.SubprocessError) as e:
        raise GhError(f"gh not available: {e}")


def resolve_owner(con) -> str:
    """The GitHub account tickets belong to, fixed on first use so a later
    account switch never moves them: IQ_GH_USER, else the active gh account."""
    owner = _meta(con, "gh_owner")
    if owner:
        return owner
    owner = os.environ.get("IQ_GH_USER", "").strip()
    if not owner:
        who = _gh(["api", "user", "--jq", ".login"])
        owner = who.stdout.strip()
        if who.returncode != 0 or not owner:
            raise GhError(f"no signed-in gh account; run `gh auth login`: {who.stderr.strip()}")
    _set_meta(con, "gh_owner", owner)
    con.commit()
    return owner


def _owner(con) -> str:
    owner = _meta(con, "gh_owner")
    if not owner:
        raise GhError("no ticket owner recorded; run `tickets setup` first")
    return owner


def _repo(con) -> str:
    return f"{_owner(con)}/{REPO_NAME}"


def gh_runner(con) -> Runner:
    """Runs gh as the ticket owner via GH_TOKEN; never switches the active account."""
    owner = resolve_owner(con)
    tok = _gh(["auth", "token", "--user", owner])
    if tok.returncode != 0 or not tok.stdout.strip():
        raise GhError(f"no gh token for {owner}: {tok.stderr.strip()}")
    env = dict(os.environ, GH_TOKEN=tok.stdout.strip())

    def run(args):
        try:
            out = subprocess.run(["gh", *args], capture_output=True, text=True, env=env, timeout=120)
        except (OSError, subprocess.SubprocessError) as e:
            raise GhError(f"gh {' '.join(args[:2])}: {e}")
        if out.returncode != 0:
            raise GhError(f"gh {' '.join(args[:2])}: {(out.stderr or out.stdout).strip()}")
        return out.stdout
    return run


def last_due(now: datetime) -> datetime:
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    while day.weekday() not in DUE_WEEKDAYS:
        day -= timedelta(days=1)
    return day


def _meta(con, key):
    row = con.execute("select value from meta where key = ?", (key,)).fetchone()
    return row["value"] if row else None


def _set_meta(con, key, value):
    con.execute("insert or replace into meta(key, value) values (?, ?)", (key, str(value)))


def is_due(con, now: Optional[datetime] = None) -> bool:
    now = now or datetime.now()
    last = _meta(con, "last_ticket_run")
    return last is None or datetime.fromisoformat(last) < last_due(now)


def _gap_questions(con, project_id, topic_id):
    return con.execute("""select q.*, (select count(*) from attempts a where a.question_id = q.id) tries,
                          (select gap from attempts a where a.question_id = q.id and gap != ''
                           order by at desc, id desc limit 1) last_gap
                          from questions q join concepts c on c.id = q.concept_id
                          where c.project_id = ? and c.topic_id = ? and q.status != 'understood'
                          order by q.id""", (project_id, topic_id)).fetchall()


def desired(con) -> list:
    out = []
    for p in con.execute("select * from projects order by id").fetchall():
        for t in con.execute("""select distinct t.id, t.name from topics t join concepts c on c.topic_id = t.id
                                join questions q on q.concept_id = c.id
                                where c.project_id = ? and q.status != 'understood' order by t.name""",
                             (p["id"],)).fetchall():
            qs = _gap_questions(con, p["id"], t["id"])
            lines = [f"What to understand about **{t['name']}** in **{p['name']}**.", "",
                     "Still open:", ""]
            for q in qs:
                state = "understood once after an explanation, needs a recheck" \
                    if q["status"] == "provisional" else "open"
                line = f"- [ ] ({q['kind']}) {q['text']} — {state}, {q['tries']} tries"
                if q["last_gap"]:
                    line += f". Missed: {q['last_gap']}"
                lines.append(line)
            lines += ["", f"Work it with `/interrogate tickets` in {p['path']}, or read the code behind "
                          "these questions and ask Claude to walk you through it."]
            out.append({"project_id": p["id"], "project": p["name"], "topic_id": t["id"],
                        "topic": t["name"], "kind": "gap", "title": f"{p['name']}: understand {t['name']}",
                        "body": "\n".join(lines), "question_ids": [q["id"] for q in qs]})
        unq = [r["name"] for r in con.execute(
            """select t.name from topic_seen s join topics t on t.id = s.topic_id
               where s.project_id = ? and not exists
               (select 1 from concepts c where c.project_id = s.project_id and c.topic_id = s.topic_id)
               order by t.name""", (p["id"],))]
        if unq:
            body = "\n".join([f"Topics noticed in **{p['name']}** that have not been questioned yet:", ""]
                             + [f"- [ ] {n}" for n in unq]
                             + ["", f"Run `/interrogate <topic>` in {p['path']} to start on one."])
            out.append({"project_id": p["id"], "project": p["name"], "topic_id": None, "topic": None,
                        "kind": "unquestioned", "title": f"{p['name']}: topics not yet questioned",
                        "body": body, "question_ids": []})
    return out


def _label(prefix, name):
    return f"{prefix}:{name}"[:50]


def _set_stage(con, run, item_id, stage):
    run(["project", "item-edit", "--id", item_id, "--project-id", _meta(con, "project_id"),
         "--field-id", _meta(con, "stage_field_id"),
         "--single-select-option-id", _meta(con, STAGES[stage])])


def _add_item(con, run, issue_number):
    out = run(["project", "item-add", _meta(con, "project_number"), "--owner", _owner(con),
               "--url", f"https://github.com/{_repo(con)}/issues/{issue_number}", "--format", "json"])
    return json.loads(out)["id"]


def _close_comment(con, ticket):
    if ticket["kind"] == "unquestioned":
        return "Every topic listed here now has questions. Closed by Interrogator."
    lines = ["Understood. Closed by Interrogator.", ""]
    for q in con.execute("""select q.text, q.passed_at, (select count(*) from attempts a
                            where a.question_id = q.id) tries from questions q
                            where q.ticket_id = ? order by q.id""", (ticket["id"],)):
        lines.append(f"- {q['text']} — {q['tries']} tries, understood {(q['passed_at'] or '')[:10]}")
    return "\n".join(lines)


def sync(con, run: Optional[Runner], now: datetime, dry_run: bool = False) -> dict:
    res: Dict[str, List[str]] = {"created": [], "updated": [], "closed": [], "moved_learning": [], "errors": []}
    want = desired(con)
    keyed = {(d["project_id"], d["topic_id"], d["kind"]): d for d in want}
    open_rows = con.execute("select * from tickets where state = 'open'").fetchall()
    have = {(r["project_id"], r["topic_id"], r["kind"]): r for r in open_rows}
    if dry_run:
        res["created"] = [d["title"] for k, d in keyed.items() if k not in have]
        res["updated"] = [d["title"] for k, d in keyed.items() if k in have and have[k]["body"] != d["body"]]
        res["closed"] = [r["title"] for k, r in have.items() if k not in keyed]
        return res
    if not _meta(con, "project_number"):
        res["errors"].append("The board is not set up yet: run iq.py tickets setup first.")
        return res
    if run is None:
        raise ValueError("a gh runner is needed unless dry_run is set")
    ts = now.isoformat(timespec="milliseconds")
    for key, d in keyed.items():
        row = have.get(key)
        try:
            if row is None:
                labels = [_label("project", d["project"])] + ([_label("topic", d["topic"])] if d["topic"] else [])
                for lab in labels:
                    run(["label", "create", lab, "--repo", _repo(con), "--force",
                         "--color", "1d76db" if lab.startswith("project") else "fbca04"])
                args = ["issue", "create", "--repo", _repo(con), "--title", d["title"], "--body", d["body"]]
                for lab in labels:
                    args += ["--label", lab]
                url = run(args).strip().splitlines()[-1]
                number = int(url.rstrip("/").rsplit("/", 1)[-1])
                cur = con.execute("""insert into tickets(project_id, topic_id, kind, issue_number, state,
                                     created_at, body, title) values (?, ?, ?, ?, 'open', ?, ?, ?)""",
                                  (d["project_id"], d["topic_id"], d["kind"], number, ts, d["body"], d["title"]))
                tid = cur.lastrowid
                con.executemany("update questions set ticket_id = ? where id = ?",
                                [(tid, q) for q in d["question_ids"]])
                con.commit()
                res["created"].append(d["title"])
                row = con.execute("select * from tickets where id = ?", (tid,)).fetchone()
            else:
                con.executemany("update questions set ticket_id = ? where id = ?",
                                [(row["id"], q) for q in d["question_ids"]])
                con.commit()
                if row["body"] != d["body"]:
                    run(["issue", "edit", str(row["issue_number"]), "--repo", _repo(con), "--body", d["body"]])
                    con.execute("update tickets set body = ? where id = ?", (d["body"], row["id"]))
                    con.commit()
                    res["updated"].append(d["title"])
            if not row["item_id"]:
                item = _add_item(con, run, row["issue_number"])
                con.execute("update tickets set item_id = ? where id = ?", (item, row["id"]))
                con.commit()
                row = con.execute("select * from tickets where id = ?", (row["id"],)).fetchone()
            if not row["stage"]:
                _set_stage(con, run, row["item_id"], "To learn")
                con.execute("update tickets set stage = 'To learn' where id = ?", (row["id"],))
                con.commit()
            if row["stage"] != "Learning" and d["question_ids"]:
                marks = ",".join("?" * len(d["question_ids"]))
                worked = con.execute(f"select 1 from attempts where question_id in ({marks}) and at > ? limit 1",
                                     (*d["question_ids"], row["created_at"])).fetchone()
                if worked:
                    _set_stage(con, run, row["item_id"], "Learning")
                    con.execute("update tickets set stage = 'Learning' where id = ?", (row["id"],))
                    con.commit()
                    res["moved_learning"].append(d["title"])
        except (GhError, ValueError, KeyError) as e:
            res["errors"].append(f"{d['title']}: {e}")
    for key, row in have.items():
        if key in keyed:
            continue
        try:
            run(["issue", "close", str(row["issue_number"]), "--repo", _repo(con),
                 "--comment", _close_comment(con, row)])
            if row["item_id"]:
                _set_stage(con, run, row["item_id"], "Understood")
            con.execute("update tickets set state = 'closed', stage = 'Understood', closed_at = ? where id = ?",
                        (ts, row["id"]))
            con.commit()
            res["closed"].append(row["title"])
        except GhError as e:
            res["errors"].append(f"{row['title']}: {e}")
    if not res["errors"]:
        _set_meta(con, "last_ticket_run", ts)
        con.commit()
    return res


def setup_github(con, run: Runner) -> dict:
    """The owner's private repo, the Understanding board linked to it, and its Stage field. Safe to rerun."""
    try:
        run(["repo", "view", _repo(con), "--json", "name"])
    except GhError:
        run(["repo", "create", _repo(con), "--private",
             "--description", "Personal learning tickets from Interrogator"])
    projects = json.loads(run(["project", "list", "--owner", _owner(con), "--format", "json"]))["projects"]
    board = next((p for p in projects if p.get("title") == BOARD), None)
    if board is None:
        board = json.loads(run(["project", "create", "--owner", _owner(con), "--title", BOARD, "--format", "json"]))
        try:
            run(["project", "link", str(board["number"]), "--owner", _owner(con), "--repo", _repo(con)])
        except GhError:
            pass  # linking is a convenience; the board works without it
    number = str(board["number"])

    def stage_field():
        fields = json.loads(run(["project", "field-list", number, "--owner", _owner(con), "--format", "json"]))["fields"]
        return next((f for f in fields if f.get("name") == "Stage"), None)
    field = stage_field()
    if field is None:
        run(["project", "field-create", number, "--owner", _owner(con), "--name", "Stage",
             "--data-type", "SINGLE_SELECT", "--single-select-options", ",".join(STAGES), "--format", "json"])
        field = stage_field()
    options = {o["name"]: o["id"] for o in field.get("options", [])}
    missing = [s for s in STAGES if s not in options]
    if missing:
        raise GhError(f"Stage field lacks options: {', '.join(missing)}")
    _set_meta(con, "project_number", number)
    _set_meta(con, "project_id", board["id"])
    _set_meta(con, "stage_field_id", field["id"])
    for name, key in STAGES.items():
        _set_meta(con, key, options[name])
    con.commit()
    return {"repo": _repo(con), "board": BOARD, "project_number": int(number),
            "url": board.get("url", f"https://github.com/users/{_owner(con)}/projects/{number}")}
