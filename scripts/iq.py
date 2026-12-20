#!/usr/bin/env python3
"""Interrogator command line. Every command prints one JSON object (stats --full prints text)."""
import argparse
import json
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from iqlib import db, record, stats, tickets  # noqa: E402


class Parser(argparse.ArgumentParser):
    def error(self, message):
        print(json.dumps({"error": message}))
        sys.exit(1)


def build() -> Parser:
    p = Parser(prog="iq.py", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True, parser_class=Parser)

    s = sub.add_parser("start"); s.add_argument("--cwd", default=os.getcwd())
    s = sub.add_parser("end"); s.add_argument("--cwd", default=os.getcwd())

    area = sub.add_parser("area").add_subparsers(dest="sub", required=True, parser_class=Parser)
    s = area.add_parser("add"); s.add_argument("--cwd", default=os.getcwd())
    s.add_argument("--name", required=True); s.add_argument("--paths", default="")
    s = area.add_parser("set"); s.add_argument("--id", type=int, required=True)
    s.add_argument("--status", required=True)

    s = sub.add_parser("seen"); s.add_argument("--cwd", default=os.getcwd())
    s.add_argument("topics", nargs="+")

    concept = sub.add_parser("concept").add_subparsers(dest="sub", required=True, parser_class=Parser)
    s = concept.add_parser("add"); s.add_argument("--cwd", default=os.getcwd())
    s.add_argument("--title", required=True); s.add_argument("--topic", required=True)
    s.add_argument("--area-id", type=int)

    question = sub.add_parser("question").add_subparsers(dest="sub", required=True, parser_class=Parser)
    s = question.add_parser("add"); s.add_argument("--concept", type=int, required=True)
    s.add_argument("--kind", required=True); s.add_argument("--text", required=True)
    s.add_argument("--source", default="")

    s = sub.add_parser("attempt"); s.add_argument("--question", type=int, required=True)
    s.add_argument("--score", type=int, required=True); s.add_argument("--summary", default="")
    s.add_argument("--gap", default=""); s.add_argument("--after-explanation", action="store_true")

    s = sub.add_parser("stats"); s.add_argument("--cwd"); s.add_argument("--full", action="store_true")

    t = sub.add_parser("tickets").add_subparsers(dest="sub", required=True, parser_class=Parser)
    s = t.add_parser("sync"); s.add_argument("--dry-run", action="store_true")
    t.add_parser("setup")
    return p


def table(title, rows) -> str:
    if not rows:
        return f"{title}\n  (none yet)\n"
    w = max(len(r["name"]) for r in rows)
    lines = [title] + [f"  {r['name']:<{w}}  {r['score']:>3}  ({r['understood']}/{r['total']} understood)"
                       for r in rows]
    return "\n".join(lines) + "\n"


def full_text(s) -> str:
    out = [f"Overall understanding: {s['overall']}",
           f"First try pass rate: {round(100 * s['first_try_rate'])}%   "
           f"Average tries to pass: {s['avg_tries_to_pass']}", ""]
    out += [table("By topic", s["by_topic"]), table("By kind", s["by_kind"]), table("By project", s["by_project"])]
    out.append("Trend (week ending: score)")
    out += [f"  {t['week_ending']}: {t['score']}" for t in s["trend"]]
    return "\n".join(out)


def run(a, con):
    if a.cmd == "start":
        return record.start(con, a.cwd)
    if a.cmd == "end":
        return record.end(con, a.cwd)
    if a.cmd == "area" and a.sub == "add":
        pid = record.get_project(con, a.cwd)["id"]
        return {"id": record.add_area(con, pid, a.name, a.paths)}
    if a.cmd == "area" and a.sub == "set":
        record.set_area(con, a.id, a.status)
        return {"id": a.id, "status": a.status}
    if a.cmd == "seen":
        pid = record.get_project(con, a.cwd)["id"]
        record.mark_seen(con, pid, a.topics)
        return {"seen": [record.norm(t) for t in a.topics]}
    if a.cmd == "concept":
        pid = record.get_project(con, a.cwd)["id"]
        return {"id": record.add_concept(con, pid, a.title, a.topic, a.area_id)}
    if a.cmd == "question":
        qid, created = record.add_question(con, a.concept, a.kind, a.text, a.source)
        return {"id": qid, "created": created, "status": record.question_status(con, qid)}
    if a.cmd == "attempt":
        return {"question": a.question,
                "status": record.record_attempt(con, a.question, a.score, a.summary, a.gap, a.after_explanation)}
    if a.cmd == "stats":
        pid = record.get_project(con, a.cwd)["id"] if a.cwd else None
        s = stats.summary(con, pid)
        return full_text(s) if a.full else s
    if a.cmd == "tickets" and a.sub == "sync":
        if a.dry_run:
            return tickets.sync(con, None, datetime.now(), dry_run=True)
        return tickets.sync(con, tickets.gh_runner(con), datetime.now())
    if a.cmd == "tickets" and a.sub == "setup":
        return tickets.setup_github(con, tickets.gh_runner(con))
    raise ValueError("unknown command")


def main(argv=None) -> int:
    a = build().parse_args(argv)
    con = db.connect()
    try:
        out = run(a, con)
    except (ValueError, tickets.GhError) as e:
        print(json.dumps({"error": str(e)}))
        return 1
    finally:
        con.close()
    print(out if isinstance(out, str) else json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
