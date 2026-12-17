"""Understanding scores and summaries."""
from datetime import datetime, timedelta
from typing import Any, Dict, List


def question_value(status: str, first_try: bool) -> float:
    if status == "understood":
        return 1.0 if first_try else 0.7
    if status == "provisional":
        return 0.4
    return 0.0


def _replay(attempts) -> str:
    """Question status after these attempts, by the record's pass rules."""
    status = "open"
    for a in attempts:
        if a["score"] < 3:
            status = "open"
        elif status == "understood" or not a["after_explanation"]:
            status = "understood"
        else:
            status = "provisional"
    return status


def _group(items, key) -> list:
    groups: Dict[str, List[dict]] = {}
    for it in items:
        groups.setdefault(it[key], []).append(it)
    out = [{"name": name, "score": round(100 * sum(i["value"] for i in g) / len(g)),
            "understood": sum(1 for i in g if i["status"] == "understood"), "total": len(g)}
           for name, g in groups.items()]
    return sorted(out, key=lambda r: (-r["score"], r["name"]))


def _score(items) -> int:
    return round(100 * sum(i["value"] for i in items) / len(items)) if items else 0


def summary(con, project_id=None) -> dict:
    sql = """select q.id, q.kind, q.status, q.created_at, q.passed_at, t.name topic, p.name project
             from questions q join concepts c on c.id = q.concept_id
             join topics t on t.id = c.topic_id join projects p on p.id = c.project_id"""
    rows = con.execute(sql + (" where c.project_id = ?" if project_id else ""),
                       (project_id,) if project_id else ()).fetchall()
    attempts: Dict[int, List[Any]] = {}
    for a in con.execute("select question_id, at, score, after_explanation from attempts order by at, id"):
        attempts.setdefault(a["question_id"], []).append(a)
    items, tries_to_pass = [], []
    for r in rows:
        att = attempts.get(r["id"], [])
        first_try = bool(att) and att[0]["score"] == 3 and not att[0]["after_explanation"]
        items.append({"status": r["status"], "first_try": first_try, "kind": r["kind"],
                      "topic": r["topic"], "project": r["project"],
                      "value": question_value(r["status"], first_try)})
        if r["status"] == "understood" and r["passed_at"]:
            tries_to_pass.append(sum(1 for a in att if a["at"] <= r["passed_at"]) or 1)
    understood = [i for i in items if i["status"] == "understood"]
    by_topic = _group(items, "topic")
    now = datetime.now()
    trend = []
    for w in range(7, -1, -1):
        end = (now - timedelta(weeks=w)).isoformat(timespec="milliseconds")
        week = []
        for r in rows:
            if r["created_at"] > end:
                continue
            att = [a for a in attempts.get(r["id"], []) if a["at"] <= end]
            ft = bool(att) and att[0]["score"] == 3 and not att[0]["after_explanation"]
            week.append({"value": question_value(_replay(att), ft)})
        trend.append({"week_ending": end[:10], "score": _score(week)})
    return {
        "overall": _score(items),
        "by_topic": by_topic,
        "by_kind": _group(items, "kind"),
        "by_project": _group(items, "project"),
        "first_try_rate": round(sum(1 for i in understood if i["first_try"]) / len(understood), 2)
        if understood else 0,
        "avg_tries_to_pass": round(sum(tries_to_pass) / len(tries_to_pass), 2) if tries_to_pass else 0,
        "strongest": by_topic[0]["name"] if by_topic else None,
        "weakest": by_topic[-1]["name"] if by_topic else None,
        "trend": trend,
    }
