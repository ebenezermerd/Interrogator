# Interrogator Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A personal Claude Code plugin whose `/interrogate` skill questions the owner one question at a time about what was built in their projects, teaches until they understand, and keeps a scored record across projects with learning tickets on a personal GitHub board.

**Architecture:** One skill (`skills/interrogate/SKILL.md`) drives the spoken conversation. A Python CLI (`scripts/iq.py` over the `scripts/iqlib/` package) owns all state in SQLite under `IQ_HOME` (default `~/.claude/interrogator`) and all GitHub calls through an injectable `gh` runner. The CLI prints compact JSON for Claude to read. No MCP server, no hooks.

**Tech Stack:** Python 3 standard library only (sqlite3, argparse, json, subprocess, unittest); `gh` CLI; Claude Code plugin format.

**Spec:** `docs/superpowers/specs/2026-12-17-interrogator-design.md`

## Global Constraints

- Python standard library only; tests run with `python3 -m unittest discover -s tests -v` from the repo root.
- Data lives only in `IQ_HOME` (env var; default `~/.claude/interrogator`), never in a project repo. DB file `iq.db`, profile `profile.md`.
- Every `gh` call runs with `GH_TOKEN` from `gh auth token --user ebenezermerd`; never `gh auth switch`. Repo `ebenezermerd/understanding` (private), Project board titled `Understanding`, owner `ebenezermerd`.
- Question kinds are exactly `what`, `why`, `whatif`. Scores are integers 0 to 3; only 3 passes.
- Question status: `open`, `provisional`, `understood`. Concept status: `open`, `understood`. Area status: `not_covered`, `in_progress`, `covered`.
- Board field `Stage` with options exactly `To learn`, `Learning`, `Understood`.
- Tickets due after each Wednesday 00:00 and Sunday 00:00 local time.
- No startup cost: the plugin adds no hooks and no MCP server.
- Commits: one sentence messages, no AI attribution lines (owner's rule).

## Review Focus

1. `/interrogate` in a folder that is not a git repo (the owner's `~/Developer/DannaAI` is not one): `start` and `end` must work with no commit, using the folder as the project.
2. The same project opened from a subfolder: project identity is the git top level when inside a repo, so runs from `repo/src` and `repo` share one record.
3. Topic names written differently ("JWT auth", "jwt  Auth"): stored once, matched case and space insensitively.
4. `gh` failing or offline during a ticket sync: no local state lost, `last_ticket_run` not advanced, a clear error in the JSON output.
5. Claude adding a question already asked in that project (same text, case insensitive): rejected with the existing id, so nothing repeats.

---

## File Structure

```
.claude-plugin/plugin.json        plugin manifest (name "interrogator")
.claude-plugin/marketplace.json   local marketplace "interrogator-local" listing this plugin
skills/interrogate/SKILL.md       the conversation (the product's behaviour)
scripts/iq.py                     CLI entry: argparse, dispatch, JSON output
scripts/iqlib/__init__.py
scripts/iqlib/db.py               paths, connect, schema
scripts/iqlib/record.py           projects, areas, topics, concepts, questions, attempts, start/end
scripts/iqlib/stats.py            scores and summaries
scripts/iqlib/tickets.py          due logic, desired tickets, sync, GitHub setup (gh runner injected)
tests/helpers.py                  temp IQ_HOME fixture, temp git repo
tests/test_record.py
tests/test_stats.py
tests/test_tickets.py
tests/test_cli.py
README.md
```

---

### Task 1: Storage and project identity

**Files:**
- Create: `scripts/iqlib/__init__.py`, `scripts/iqlib/db.py`, `scripts/iqlib/record.py` (project part), `tests/helpers.py`, `tests/test_record.py`, `.gitignore` (`__pycache__/`)
- Also: `git init` in `~/Developer/Interrogator`, first commit includes the existing spec and this plan.

**Interfaces:**
- Produces:
  - `db.home() -> pathlib.Path` (env `IQ_HOME` or `~/.claude/interrogator`, created if missing)
  - `db.connect() -> sqlite3.Connection` (row_factory `sqlite3.Row`, foreign keys on, schema created idempotently; tables exactly as the spec's Data section: `projects, areas, topics, topic_seen, concepts, questions, attempts, tickets, meta`; `attempts` also has `after_explanation INTEGER`; `tickets.topic_id` nullable and `tickets.kind TEXT` in `gap|unquestioned`)
  - `record.project_root(cwd: str) -> str` (git top level via `git -C cwd rev-parse --show-toplevel`, else `os.path.realpath(cwd)`)
  - `record.get_project(con, cwd: str) -> sqlite3.Row` (creates on first use; `name` = basename of root)
  - `record.head_commit(root: str) -> str | None`
- `tests/helpers.py`: `class IQTest(unittest.TestCase)` with `setUp` setting `IQ_HOME` to a temp dir and `self.con = db.connect()`; `make_repo() -> str` creating a temp git repo with one commit.

- [ ] **Step 1: Write failing tests** in `tests/test_record.py`:
  `test_schema_idempotent` (connect twice, no error, `projects` table exists); `test_project_from_subfolder_same_record` (repo and `repo/src` give the same project id); `test_project_non_git_folder` (plain temp dir: project created, `head_commit` returns `None`).
- [ ] **Step 2: Run** `python3 -m unittest tests.test_record -v`. Expected: FAIL (module not found).
- [ ] **Step 3: Implement** the Produces list above.
- [ ] **Step 4: Run** the same command. Expected: 3 tests OK.
- [ ] **Step 5: Commit** "Add Interrogator storage and project identity".

### Task 2: Record operations and pass rules

**Files:**
- Modify: `scripts/iqlib/record.py`
- Test: `tests/test_record.py`

**Interfaces:**
- Consumes: Task 1.
- Produces:
  - `topic_id(con, name: str) -> int` (normalise: lowercase, collapse spaces; reuse existing)
  - `add_area(con, project_id: int, name: str, paths: str) -> int`; `set_area(con, area_id: int, status: str) -> None`
  - `mark_seen(con, project_id: int, topics: list[str]) -> None` (upsert `topic_seen`, update `last_seen`)
  - `add_concept(con, project_id: int, title: str, topic: str, area_id: int | None) -> int`
  - `add_question(con, concept_id: int, kind: str, text: str, source: str = "") -> tuple[int, bool]` (returns `(id, created)`; duplicate text in the same project, case insensitive, returns existing id and `False`; invalid kind raises `ValueError`)
  - `record_attempt(con, question_id: int, score: int, summary: str, gap: str, after_explanation: bool) -> str` returns the new question status. Rules: score not in 0..3 raises `ValueError`. Score 3 and not after explanation: `understood`. Score 3 after explanation: `provisional` (an already `understood` question stays `understood`). Score below 3: `open`. Sets `passed_at` when it becomes `understood`. When all questions of a concept are `understood`, the concept becomes `understood`, else `open`.
  - `start(con, cwd: str) -> dict` with keys `project` (name, root), `last_run_commit`, `head_commit`, `changed_since_last_run` (bool or null), `areas` (list of id, name, status), `rechecks` (provisional questions: id, text, kind, concept), `open_questions` (open questions in concepts with at least one attempt or created earlier: id, text, kind, concept, tries), `current_concept` (the most recent open concept with its unasked questions, or null), `counts` (understood, provisional, open), `seen_topics` (names), `profile` (contents of `profile.md` or ""), `tickets_due` (bool, from Task 4's `tickets.is_due`; until Task 4 exists, `False`).
  - `end(con, cwd: str) -> dict` (stores `last_run_at` now and `last_run_commit` = head or null; returns counts)

- [ ] **Step 1: Write failing tests:** `test_topic_normalised` ("JWT auth" and "jwt  Auth" same id); `test_duplicate_question_rejected` (second add returns same id, `created` False); `test_invalid_kind_and_score` (`ValueError` for kind `how` and score 4); `test_first_try_pass_is_understood`; `test_pass_after_explanation_is_provisional`; `test_recheck_pass_makes_understood` (provisional, then score 3 without explanation, gives understood); `test_recheck_miss_reopens` (provisional then score 1 gives open); `test_concept_understood_when_all_questions_understood`; `test_start_lists_rechecks_before_open` (keys present, provisional question in `rechecks`); `test_end_without_git_stores_null_commit`.
- [ ] **Step 2: Run** `python3 -m unittest tests.test_record -v`. Expected: new tests FAIL.
- [ ] **Step 3: Implement** the Produces list.
- [ ] **Step 4: Run** again. Expected: all OK.
- [ ] **Step 5: Commit** "Add record operations with provisional pass rules".

### Task 3: Statistics

**Files:**
- Create: `scripts/iqlib/stats.py`
- Test: `tests/test_stats.py`

**Interfaces:**
- Consumes: Task 2.
- Produces: `question_value(status: str, first_try: bool) -> float` with values: understood on first try `1.0`, understood after tries `0.7`, provisional `0.4`, open `0.0`. `summary(con, project_id: int | None = None) -> dict` with `overall` (0 to 100), `by_topic`, `by_kind`, `by_project` (each a list of `{name, score, understood, total}` sorted by score), `first_try_rate` (share of understood questions passed on their first attempt), `avg_tries_to_pass`, `strongest` and `weakest` topic names, `trend` (overall score per week for the last 8 weeks, from `attempts.at`). Score of a group = mean `question_value` × 100, rounded to an integer.

- [ ] **Step 1: Write failing tests:** `test_values`; `test_summary_by_kind_and_topic` (fixture: one `what` understood first try, one `why` open, so `by_kind` gives what 100 and why 0); `test_first_try_rate_and_avg_tries`; `test_empty_record` (all zeros, no error).
- [ ] **Step 2: Run** `python3 -m unittest tests.test_stats -v`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: OK.
- [ ] **Step 5: Commit** "Add understanding statistics".

### Task 4: Tickets and GitHub

**Files:**
- Create: `scripts/iqlib/tickets.py`
- Modify: `scripts/iqlib/record.py` (`start` uses `tickets.is_due`)
- Test: `tests/test_tickets.py`

**Interfaces:**
- Consumes: Tasks 2 and 3.
- Produces:
  - `Runner = Callable[[list[str]], str]`; `gh_runner() -> Runner` (runs `gh` with env `GH_TOKEN` from `gh auth token --user ebenezermerd`; raises `GhError(message)` on non-zero exit)
  - `last_due(now: datetime) -> datetime` (latest Wednesday or Sunday 00:00 local at or before `now`); `is_due(con, now) -> bool` (meta `last_ticket_run` missing or earlier than `last_due(now)`)
  - `desired(con) -> list[dict]`: one per project and topic with any `open` or `provisional` questions (`kind="gap"`, title `"<project>: understand <topic>"`, body listing each such question with its status, tries and last gap); plus one per project with seen topics that have no concepts (`kind="unquestioned"`, topic null, title `"<project>: topics not yet questioned"`, body listing them)
  - `setup_github(con, run: Runner) -> dict`: creates the private repo if missing, the `Understanding` project (`gh project create --owner ebenezermerd --title Understanding --format json`), links it to the repo, creates single-select field `Stage` with the three options, stores in meta `project_number`, `project_id`, `stage_field_id` and the three option ids (from `gh project field-list --format json`). Running it twice does not create duplicates (checks meta and `gh project list` first).
  - `sync(con, run: Runner, now: datetime, dry_run: bool = False) -> dict` with `created`, `updated`, `closed`, `moved_learning`, `errors`. For each desired ticket without an open row: `gh label create --force` for `project:<name>` and `topic:<name>`, `gh issue create`, `gh project item-add`, set Stage `To learn`, store row. Existing open ticket: `gh issue edit --body`; if any of its questions has an attempt after the ticket's `created_at`, set Stage `Learning`. Open ticket no longer desired: `gh issue close --comment` (each question with tries and passed date) and Stage `Understood`. Sets meta `last_ticket_run` only when `errors` is empty. Questions get their `ticket_id` set.

- [ ] **Step 1: Write failing tests** using a fake runner that records argument lists and returns canned JSON: `test_last_due_wednesday_and_sunday` (Tue gives previous Sun 00:00, Thu gives Wed 00:00); `test_is_due_first_time_and_after_run`; `test_desired_groups_by_topic_not_question` (two open questions in one topic give one ticket); `test_desired_unquestioned_topics`; `test_sync_creates_then_closes` (first sync creates one issue; after its questions become understood, a second sync closes it with Stage Understood); `test_sync_provisional_keeps_ticket_open`; `test_sync_error_keeps_state` (runner raises `GhError` on `issue create`: `errors` not empty, `last_ticket_run` unchanged, no ticket row); `test_setup_github_idempotent`.
- [ ] **Step 2: Run** `python3 -m unittest tests.test_tickets -v`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** all tests `python3 -m unittest discover -s tests -v`. Expected: OK.
- [ ] **Step 5: Commit** "Add learning tickets on the personal GitHub board".

### Task 5: Command line

**Files:**
- Create: `scripts/iq.py`
- Test: `tests/test_cli.py`

**Interfaces:**
- Consumes: Tasks 1 to 4.
- Produces (all print one JSON object; errors print `{"error": "..."}` and exit 1):
  - `iq.py start --cwd DIR`
  - `iq.py area add --cwd DIR --name NAME --paths "a,b"` / `iq.py area set --id N --status STATUS`
  - `iq.py seen --cwd DIR TOPIC...`
  - `iq.py concept add --cwd DIR --title T --topic T [--area-id N]`
  - `iq.py question add --concept N --kind what|why|whatif --text T [--source S]`
  - `iq.py attempt --question N --score 0-3 --summary S --gap G [--after-explanation]`
  - `iq.py end --cwd DIR`
  - `iq.py stats [--cwd DIR] [--full]` (`--full` prints plain text tables instead of JSON)
  - `iq.py tickets sync [--dry-run]` / `iq.py tickets setup`

- [ ] **Step 1: Write failing tests** running the script with `subprocess` and a temp `IQ_HOME`: `test_full_flow` (start, concept add, question add, attempt with score 3: status `understood`, stats overall 100, end); `test_bad_score_returns_error_json` (exit 1, `error` key); `test_start_in_non_git_dir`.
- [ ] **Step 2: Run** `python3 -m unittest tests.test_cli -v`. Expected: FAIL.
- [ ] **Step 3: Implement** with argparse subcommands; `iq.py` adds its own folder to `sys.path` so it runs from anywhere.
- [ ] **Step 4: Run** all tests. Expected: OK.
- [ ] **Step 5: Commit** "Add the iq command line".

### Task 6: The skill, the plugin and installation

**Files:**
- Create: `skills/interrogate/SKILL.md`, `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`, `README.md`

**Interfaces:**
- Consumes: Task 5 CLI exactly; `~/.claude/skills/handoff/recall.py` (`list`, `tail SESSION N`, `search SESSION WORDS --talk`).

The SKILL.md must encode the spec's "A run of /interrogate" section as instructions, with these fixed points:
- frontmatter `name: interrogate`, description triggering on "/interrogate", "interrogate me", "quiz me on what we built", "how well do I understand"; arguments: none, a topic, `tickets`, `stats`.
- Scripts referenced as `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/iq.py"`.
- Run order: `start`; read material (changes since `last_run_commit`, then an uncovered area within about 15k tokens; first run in a project proposes areas with `area add`); `seen`; order (rechecks worded differently, open questions, rest of current concept, new concept of 3 to 6 small questions); one question per turn; score 0 to 3 with the spec's meanings; say the score in one sentence, what was right, what was missing, the right answer in a few spoken sentences; record with `attempt` (`--after-explanation` when Claude explained before this answer); below 3, explain in the profile's style and ask again in the owner's own words; "come back later" leaves it open; on "stop": spoken wrap up, `end`, rewrite `profile.md` (under 40 lines). When `tickets_due` is true, run `tickets sync` at the start and say the result in one sentence.
- Code changed since a pass: when the material shows the code behind an understood question changed substantially, add a fresh question about the new version (the old pass stays).
- `/interrogate tickets`: work the questions of the current project's open tickets first. `/interrogate stats`: spoken summary from `stats`; `--full` only when the owner asks to see tables.
- Voice rules: one or two short sentences per turn, no markdown, lists, code, paths or symbols during the conversation.
- First use: if `tickets sync` reports the board is not set up, run `tickets setup` once.

`plugin.json`: `{"name": "interrogator", "version": "0.1.0", "description": "...", "author": {"name": "ebenezermerd"}}`. `marketplace.json`: marketplace `interrogator-local`, owner ebenezermerd, one plugin with `"source": "./"`.

- [ ] **Step 1: Write** the four files.
- [ ] **Step 2: Validate** with `claude plugin validate ~/Developer/Interrogator` (if the command does not exist in this version, check both JSON files parse with `python3 -m json.tool`). Expected: valid.
- [ ] **Step 3: Install:** `claude plugin marketplace add ~/Developer/Interrogator` then `claude plugin install interrogator@interrogator-local`. Expected: `enabledPlugins` in `~/.claude/settings.json` gains `"interrogator@interrogator-local": true`.
- [ ] **Step 4: Live check** in a fresh session in `~/Developer/DannaAI/DannaPlayground` (a git repo): type `/interrogate`. Expected: one short spoken question about real recent work; answering records an attempt (`iq.py stats` shows it). Note whether `/interrogate` works or only `/interrogator:interrogate`, and put the working form in `README.md`.
- [ ] **Step 5: GitHub check:** `python3 scripts/iq.py tickets setup` then `python3 scripts/iq.py tickets sync`. Expected: private repo `ebenezermerd/understanding` and the `Understanding` board exist; a ticket appears for any open gap.
- [ ] **Step 6: Commit** "Add the interrogate skill and plugin packaging".
