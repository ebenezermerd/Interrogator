"""Projects, areas, topics, concepts, questions, attempts, start and end."""
import os
import sqlite3
import subprocess


def _git(root: str, *args: str):
    try:
        out = subprocess.run(["git", "-C", root, *args], capture_output=True,
                             text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def project_root(cwd: str) -> str:
    """Git top level when inside a repo, else the folder itself."""
    top = _git(cwd, "rev-parse", "--show-toplevel")
    return os.path.realpath(top) if top else os.path.realpath(cwd)


def head_commit(root: str):
    return _git(root, "rev-parse", "HEAD")


def get_project(con: sqlite3.Connection, cwd: str) -> sqlite3.Row:
    root = project_root(cwd)
    row = con.execute("select * from projects where path = ?", (root,)).fetchone()
    if row is None and _git(root, "rev-parse", "--show-toplevel") is None:
        # Not git: a folder inside a known project belongs to that project.
        parents = [r for r in con.execute("select * from projects")
                   if root.startswith(r["path"].rstrip(os.sep) + os.sep)]
        if parents:
            return max(parents, key=lambda r: len(r["path"]))
    if row is None:
        con.execute("insert into projects(name, path) values (?, ?)",
                    (os.path.basename(root) or root, root))
        con.commit()
        row = con.execute("select * from projects where path = ?", (root,)).fetchone()
    return row


KINDS = ("what", "why", "whatif")
AREA_STATUSES = ("not_covered", "in_progress", "covered")


def now_iso() -> str:
    from datetime import datetime
    return datetime.now().isoformat(timespec="milliseconds")


def norm(text: str) -> str:
    """Lowercase and collapse whitespace, for matching names and question text."""
    return " ".join(text.lower().split())


def qnorm(text: str) -> str:
    """Question text for duplicate checks: norm() without trailing punctuation."""
    return norm(text).rstrip("?.!:; ")


def question_status(con, question_id: int) -> str:
    row = con.execute("select status from questions where id = ?", (question_id,)).fetchone()
    if row is None:
        raise ValueError(f"no question {question_id}")
    return row["status"]


def topic_id(con, name: str) -> int:
    n = norm(name)
    if not n:
        raise ValueError("topic name is empty")
    row = con.execute("select id from topics where name = ?", (n,)).fetchone()
    if row:
        return row["id"]
    cur = con.execute("insert into topics(name) values (?)", (n,))
    con.commit()
    return cur.lastrowid


def add_area(con, project_id: int, name: str, paths: str) -> int:
    cur = con.execute("insert into areas(project_id, name, paths) values (?, ?, ?)",
                      (project_id, name.strip(), paths))
    con.commit()
    return cur.lastrowid


def set_area(con, area_id: int, status: str) -> None:
    if status not in AREA_STATUSES:
        raise ValueError(f"area status must be one of {', '.join(AREA_STATUSES)}")
    if con.execute("update areas set status = ? where id = ?", (status, area_id)).rowcount == 0:
        raise ValueError(f"no area {area_id}")
    con.commit()


def mark_seen(con, project_id: int, topics: list) -> None:
    t = now_iso()
    for name in topics:
        tid = topic_id(con, name)
        con.execute("""insert into topic_seen(topic_id, project_id, first_seen, last_seen)
                       values (?, ?, ?, ?)
                       on conflict(topic_id, project_id) do update set last_seen = excluded.last_seen""",
                    (tid, project_id, t, t))
    con.commit()


def add_concept(con, project_id: int, title: str, topic: str, area_id=None) -> int:
    tid = topic_id(con, topic)
    mark_seen(con, project_id, [topic])
    cur = con.execute("""insert into concepts(project_id, topic_id, area_id, title, created_at)
                         values (?, ?, ?, ?, ?)""", (project_id, tid, area_id, title.strip(), now_iso()))
    con.commit()
    return cur.lastrowid


def add_question(con, concept_id: int, kind: str, text: str, source: str = ""):
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    if not norm(text):
        raise ValueError("question text is empty")
    c = con.execute("select project_id from concepts where id = ?", (concept_id,)).fetchone()
    if c is None:
        raise ValueError(f"no concept {concept_id}")
    n = qnorm(text)
    for row in con.execute("""select q.id, q.text from questions q join concepts c on c.id = q.concept_id
                              where c.project_id = ?""", (c["project_id"],)):
        if qnorm(row["text"]) == n:
            return row["id"], False
    cur = con.execute("""insert into questions(concept_id, kind, text, source_ref, created_at)
                         values (?, ?, ?, ?, ?)""", (concept_id, kind, text.strip(), source, now_iso()))
    con.execute("update concepts set status = 'open' where id = ?", (concept_id,))
    con.commit()
    return cur.lastrowid, True


def record_attempt(con, question_id: int, score: int, summary: str, gap: str,
                   after_explanation: bool) -> str:
    if not isinstance(score, int) or isinstance(score, bool) or not 0 <= score <= 3:
        raise ValueError("score must be an integer from 0 to 3")
    q = con.execute("select * from questions where id = ?", (question_id,)).fetchone()
    if q is None:
        raise ValueError(f"no question {question_id}")
    t = now_iso()
    con.execute("""insert into attempts(question_id, at, score, answer_summary, gap, after_explanation)
                   values (?, ?, ?, ?, ?, ?)""",
                (question_id, t, score, summary, gap, 1 if after_explanation else 0))
    if score < 3:
        status, passed_at = "open", None
    elif q["status"] == "understood" or not after_explanation:
        status, passed_at = "understood", q["passed_at"] or t
    else:
        status, passed_at = "provisional", None
    con.execute("update questions set status = ?, passed_at = ? where id = ?",
                (status, passed_at, question_id))
    left = con.execute("select count(*) from questions where concept_id = ? and status != 'understood'",
                       (q["concept_id"],)).fetchone()[0]
    con.execute("update concepts set status = ? where id = ?",
                ("understood" if left == 0 else "open", q["concept_id"]))
    con.commit()
    return status


def _counts(con, project_id: int) -> dict:
    out = {"understood": 0, "provisional": 0, "open": 0}
    for row in con.execute("""select q.status, count(*) n from questions q join concepts c on c.id = q.concept_id
                              where c.project_id = ? group by q.status""", (project_id,)):
        out[row["status"]] = row["n"]
    return out


def _qrow(row) -> dict:
    return {"id": row["id"], "text": row["text"], "kind": row["kind"], "concept": row["title"],
            "topic": row["topic"], "ticket": row["ticket"], "tries": row["tries"]}


def start(con, cwd: str) -> dict:
    from . import db
    p = get_project(con, cwd)
    pid, root = p["id"], p["path"]
    head = head_commit(root)
    last = p["last_run_commit"]
    changed = None if (head is None or last is None) else head != last
    base = """select q.*, c.title, t.name topic,
              (select k.issue_number from tickets k where k.id = q.ticket_id and k.state = 'open') ticket,
              (select count(*) from attempts a where a.question_id = q.id) tries
              from questions q join concepts c on c.id = q.concept_id join topics t on t.id = c.topic_id
              where c.project_id = ?"""
    rechecks = [_qrow(r) for r in con.execute(base + " and q.status = 'provisional' order by q.id", (pid,))]
    last_run_at = p["last_run_at"] or ""
    open_q = [_qrow(r) for r in con.execute(
        base + " and q.status = 'open' and (tries > 0 or q.created_at < ?) order by q.id", (pid, last_run_at))]
    listed = {r["id"] for r in open_q}
    current = None
    for c in con.execute("""select * from concepts where project_id = ? and status = 'open'
                            order by created_at desc, id desc""", (pid,)):
        unasked = [_qrow(r) for r in con.execute(
            base + " and q.concept_id = ? and q.status = 'open' and tries = 0 order by q.id", (pid, c["id"]))
            if r["id"] not in listed]
        if unasked:
            topic = con.execute("select name from topics where id = ?", (c["topic_id"],)).fetchone()["name"]
            current = {"id": c["id"], "title": c["title"], "topic": topic, "unasked": unasked}
            break
    areas = [{"id": r["id"], "name": r["name"], "status": r["status"]}
             for r in con.execute("select * from areas where project_id = ? order by id", (pid,))]
    seen = [r["name"] for r in con.execute("""select t.name from topic_seen s join topics t on t.id = s.topic_id
                                              where s.project_id = ? order by t.name""", (pid,))]
    prof = db.home() / "profile.md"
    try:
        from . import tickets
        due = tickets.is_due(con)
    except ImportError:
        due = False
    return {
        "project": {"name": p["name"], "root": root},
        "last_run_commit": last,
        "last_run_at": p["last_run_at"],
        "head_commit": head,
        "changed_since_last_run": changed,
        "areas": areas,
        "rechecks": rechecks,
        "open_questions": open_q,
        "current_concept": current,
        "known_concepts": [{"title": r["title"], "topic": r["topic"], "status": r["status"]} for r in con.execute(
            """select c.title, t.name topic, c.status from concepts c join topics t on t.id = c.topic_id
               where c.project_id = ? order by c.id""", (pid,))],
        "counts": _counts(con, pid),
        "seen_topics": seen,
        "profile": prof.read_text() if prof.exists() else "",
        "tickets_due": due,
    }


def end(con, cwd: str) -> dict:
    p = get_project(con, cwd)
    con.execute("update projects set last_run_at = ?, last_run_commit = ? where id = ?",
                (now_iso(), head_commit(p["path"]), p["id"]))
    con.commit()
    return {"project": p["name"], "counts": _counts(con, p["id"])}
