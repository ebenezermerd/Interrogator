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
    if row is None:
        con.execute("insert into projects(name, path) values (?, ?)",
                    (os.path.basename(root) or root, root))
        con.commit()
        row = con.execute("select * from projects where path = ?", (root,)).fetchone()
    return row
