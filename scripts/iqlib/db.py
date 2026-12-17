"""Paths, connection and schema for the Interrogator record."""
import os
import pathlib
import sqlite3

SCHEMA_VERSION = "1"

SCHEMA = """
create table if not exists projects (
  id integer primary key,
  name text not null,
  path text not null unique,
  last_run_at text,
  last_run_commit text
);
create table if not exists areas (
  id integer primary key,
  project_id integer not null references projects(id),
  name text not null,
  paths text not null default '',
  status text not null default 'not_covered'
    check (status in ('not_covered','in_progress','covered'))
);
create table if not exists topics (
  id integer primary key,
  name text not null unique,
  aliases text not null default ''
);
create table if not exists topic_seen (
  topic_id integer not null references topics(id),
  project_id integer not null references projects(id),
  first_seen text not null,
  last_seen text not null,
  primary key (topic_id, project_id)
);
create table if not exists concepts (
  id integer primary key,
  project_id integer not null references projects(id),
  topic_id integer not null references topics(id),
  area_id integer references areas(id),
  title text not null,
  status text not null default 'open' check (status in ('open','understood')),
  created_at text not null default (strftime('%Y-%m-%dT%H:%M:%f','now','localtime'))
);
create table if not exists tickets (
  id integer primary key,
  project_id integer not null references projects(id),
  topic_id integer references topics(id),
  kind text not null default 'gap' check (kind in ('gap','unquestioned')),
  issue_number integer,
  item_id text,
  stage text,
  body text not null default '',
  title text not null default '',
  state text not null default 'open',
  created_at text not null,
  closed_at text
);
create table if not exists questions (
  id integer primary key,
  concept_id integer not null references concepts(id),
  kind text not null check (kind in ('what','why','whatif')),
  text text not null,
  source_ref text not null default '',
  created_at text not null default (strftime('%Y-%m-%dT%H:%M:%f','now','localtime')),
  status text not null default 'open' check (status in ('open','provisional','understood')),
  passed_at text,
  ticket_id integer references tickets(id)
);
create table if not exists attempts (
  id integer primary key,
  question_id integer not null references questions(id),
  at text not null default (strftime('%Y-%m-%dT%H:%M:%f','now','localtime')),
  score integer not null check (score between 0 and 3),
  answer_summary text not null default '',
  gap text not null default '',
  after_explanation integer not null default 0
);
create table if not exists meta (
  key text primary key,
  value text
);
"""


def home() -> pathlib.Path:
    """IQ_HOME, or ~/.claude/interrogator; created if missing."""
    p = pathlib.Path(os.environ.get("IQ_HOME") or
                     pathlib.Path.home() / ".claude" / "interrogator")
    p.mkdir(parents=True, exist_ok=True)
    return p


def connect() -> sqlite3.Connection:
    con = sqlite3.connect(str(home() / "iq.db"))
    con.row_factory = sqlite3.Row
    con.execute("pragma foreign_keys = on")
    con.executescript(SCHEMA)
    con.execute("insert or ignore into meta(key, value) values ('schema_version', ?)",
                (SCHEMA_VERSION,))
    con.commit()
    return con
