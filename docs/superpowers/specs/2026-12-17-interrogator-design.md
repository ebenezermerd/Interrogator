# Interrogator: design

Date: 2026-12-17. Owner: ebenezermerd (personal use only).

## Intent and why

AI now builds most of what the owner ships. It is easy to ship with 1% understanding of what was built, and the owner wants an honest, traceable record of which parts they truly understand and which they don't. The skill that matters in this era is knowing your own gaps. Interrogator questions the owner about what was actually built in their projects, one question at a time, teaches what they miss until they get it, scores every answer, and keeps a lasting record across all projects. Its purpose is learning as much as assessment. It should give the owner the courage that comes from knowing where they stand.

## Goals

- Manually started conversation (`/interrogate`) that asks **one question at a time** about what was really built in the current project (its code, decisions and configuration), never a list.
- Works by voice in the Claude desktop app: short spoken-style questions and replies, no tables, code blocks or numbered lists during the conversation.
- After each answer: say how it went, give the right way to answer, score it, record it.
- A missed question is **not** left as failed. The AI explains it (in the way the owner learns best) and the owner answers again in their own words until they understand it. A question passes only when the owner's answer shows real understanding.
- Memory across runs: it knows every question asked, passed, or still open, and the next run continues with new questions rather than repeating passed ones.
- One personal record across all projects, organised by project and by topic (the things each project is built on, such as JWT auth, OCR, Prisma migrations, Docker deploys). The same topic met in several projects counts toward one topic understanding.
- Statistics: scores per topic, per project, and per question kind (below), first try pass rate, tries needed to pass, and change over time.
- A learner profile: how the owner thinks and what kinds of explanation make things clear for them. It is updated as sessions go and used to shape later explanations.
- Twice weekly (midweek and end of week) it generates learning **tickets** for what the owner still needs to understand, on a personal GitHub Project board.

## Non goals

- Not for the team. No sharing, no other people's scores.
- Not automatic. Nothing interrupts building sessions; nothing runs at commits or handoffs.
- Not a generic quiz on textbook topics. Questions come from the owner's real projects.

## Anti goals (failure even if it technically works)

- Feels like an exam form: lists of questions, "question 3 of 10", walls of text read aloud.
- Lets a question pass on a vague or lucky answer, so the record overstates understanding.
- Repeats questions already passed, or forgets where the last run stopped.
- Adds startup tokens to every Claude Code session beyond one skill list line.
- Floods the GitHub board with dozens of tiny tickets nobody will read.

## Constraints

- Runs inside Claude Code (desktop app and terminal) on the owner's Mac. No MCP server and no SessionStart or prompt hooks, so idle cost is one skill line.
- Data is private and lives outside every project repo: `~/.claude/interrogator/`.
- GitHub work uses the `gh` CLI as account **ebenezermerd** (the owner is also logged in as seasoncarry; always pass the owner explicitly). Needs the `project` token scope (owner is adding it).
- The owner's ClaudeSlate `recall.py` (`~/.claude/skills/handoff/recall.py`) already searches session transcripts by session id or project folder; reuse it to read what was built.

## Approaches

1. **Plugin made of one skill plus a helper script (chosen).** The skill drives the conversation; a Python script owns all state (SQLite) and GitHub calls. Idle cost: one skill line. Chosen because it keeps the conversation natural, state exact, and startup cost near zero.
2. Plugin with an MCP tool server. Stronger structure for recording, but its tool schemas load into every session, the cost the owner just cut. Rejected.
3. Standalone app with its own voice UI. Loses the project context (transcripts, git history) and is a far bigger build. Rejected.

The owner handed the how to Claude; approach 1 is Claude's call.

## Design

### Packaging

A local Claude Code plugin `interrogator` in `~/Developer/Interrogator` (git repo, may later be pushed privately to ebenezermerd), installed through a local marketplace entry. Contents: `skills/interrogate/SKILL.md` (the conversation), `scripts/iq.py` (state, stats, tickets; Python 3 standard library only), `README.md`.

### Question kinds (the "levels" of understanding)

From the owner's own words, every question is one of:
- **What**: what this part does and how it works.
- **Why**: why it was built or configured this way.
- **What if**: what happens if it were done differently, removed, or fails.

Statistics are reported per kind as well as per topic and project, so the owner sees, for example, "you know what things do but not why".

### Concepts broken into small questions (owner's decision)

Questions are never packed. Each thing worth understanding is a **concept** (for example "how staff auth guards the source endpoints"), and Claude breaks it into a short set of small, specific questions, each about one part of it (what the guard checks, why a stand-in token exists, what breaks if the token leaks). A run stays on one concept and works through its questions before moving to a different concept, so the owner builds the idea piece by piece and the record shows exactly which part of it is missing. A concept is understood when all its questions are understood.

### When a question counts as understood (owner's decision)

- **Passed on the first try** (score 3 with no explanation given): understood, final.
- **Passed after an explanation**: *provisional*. The next run asks it again, worded differently, before anything new. Pass again: understood. Miss: it reopens and goes through the teach and retry loop again.
- **Code changed since**: when the code behind an understood question changes substantially, Claude adds a fresh question about the new version. The old pass stays in the record.

### A run of `/interrogate`

1. **Context.** `iq.py start --cwd <project>` returns, compactly: the project name, the topics already known for it, open (unpassed) questions, a count of passed ones, the learner profile, and whether tickets are due. Optional argument narrows the run: `/interrogate auth` (a topic) or `/interrogate tickets` (work the open tickets).
2. **Material, covering the whole project over time.** The goal is understanding everything built so far, not only new work. Each run reads first what changed since the stored last run commit (`git log`/diff, recent transcripts via `recall.py list`, `tail`, `search`), then, if budget remains, an older part of the project not yet covered. The record keeps a **coverage** list per project (areas such as a module, folder or subsystem, each marked not covered, in progress or covered), so successive runs walk through the backlog. Claude proposes the area list on the first run in a project from its structure.
3. **Order.** (a) provisional passes to recheck, worded differently; (b) open questions; (c) the rest of the current concept; (d) a new concept from the material. New concepts and their small questions are drafted by Claude from real decisions in the material, tagged with project, topic, area and kind, checked against the record so nothing passed is repeated, and saved with `iq.py add`. Draft one concept (3 to 6 questions) at a time. Claude also records with `iq.py seen` the topics it noticed in the material, so topics not yet questioned are known.
4. **One question.** Short, spoken style, about one concrete thing ("Why does the scorecard endpoint accept a stand-in token in development?").
5. **Answer and feedback.** Claude scores the answer 0 to 3: 0 no idea or wrong, 1 partial, 2 mostly right with a gap, 3 could explain it to someone else. It says the score plainly in a sentence, says what was right and what was missing, and gives the right way to answer in a few spoken sentences. Recorded with `iq.py attempt` (score, a one line summary of the answer, the gap).
6. **Retry until understood.** Below 3: Claude explains in the style the learner profile says works, then asks the owner to answer again in their own words (it may rephrase the question). Repeat. A 3 after an explanation is a provisional pass; a 3 on the first try is understood (`iq.py pass --provisional` or `--final`). The owner can say "come back to this later": the question stays open and returns at the start of a later run.
7. **Stopping.** The run continues until the owner says stop. Then a short spoken wrap up: questions passed today, still open, one sentence on the pattern seen. `iq.py end` stores the last run commit, and Claude updates the learner profile.

### Learner profile

A short markdown file `~/.claude/interrogator/profile.md` that Claude rewrites at the end of each run: what explanation styles land (analogy, concrete example from their own code, step by step trace, diagrams in words), common reasoning patterns, recurring blind spots. Kept under about 40 lines. Read at the start of each run.

### Data (SQLite, `~/.claude/interrogator/iq.db`)

- `projects(id, name, path, last_run_at, last_run_commit)`
- `areas(id, project_id, name, paths, status not_covered|in_progress|covered)`: the coverage list.
- `topics(id, name, aliases)`: global across projects; Claude reuses an existing topic name when it fits.
- `topic_seen(topic_id, project_id, first_seen, last_seen)`: topics noticed in a project's work, questioned or not.
- `concepts(id, project_id, topic_id, area_id, title, status open|understood)`
- `questions(id, concept_id, kind, text, source_ref, created_at, status open|provisional|understood, passed_at, ticket_id)`
- `attempts(id, question_id, at, score, answer_summary, gap)`
- `tickets(id, project_id, topic_id, issue_number, state, created_at, closed_at)`
- `meta(key, value)`: last ticket run, schema version.

Topic understanding = share of its questions passed, weighted toward first try passes; per kind and per project rolled up the same way.

### Stats

`/interrogate stats` (or "how am I doing" in a run): spoken summary in the conversation (strongest and weakest topics, weakest kind, trend). `iq.py stats --full` prints tables for reading on screen when asked.

### Tickets on GitHub

- One time setup by `iq.py setup-github`: a private repo `ebenezermerd/understanding`, a personal Project board "Understanding" with a Status field (To learn, Learning, Understood), and labels `project:<name>` and `topic:<name>`.
- **Schedule:** due after each Wednesday and Sunday. Because the Mac may be off, tickets are created at the first `/interrogate` (or `iq.py tickets`) after a due time, not by a timer.
- **Granularity:** one ticket per project and topic with open gaps, not per question. The ticket body lists the open and provisional questions, what was missed, and suggests what to read or ask. Topics in `topic_seen` with no questions yet get one ticket per project, "not yet questioned", listing them (the tickets table allows topic to be empty for this kind).
- **Who makes them:** the script, from the record, at the first run after a due time (it needs no project reading, because seen topics are already recorded).
- **Updates:** when every question in a ticket is understood (provisional is not enough), the script closes the issue with a comment (tries per question, date) and moves it to Understood. Working a ticket in a run moves it to Learning. New gaps in a closed topic open a new ticket.
- **`/interrogate tickets`** works the open tickets of the project you are in.
- **Account:** every `gh` call runs as ebenezermerd via `GH_TOKEN=$(gh auth token --user ebenezermerd)`, never by switching accounts.

### Voice

The owner uses the Claude app's built-in voice input and read-aloud; nothing extra is built. The skill's job is a spoken style: one or two short sentences per turn, no markdown during the conversation, no symbols or code read aloud (say "the staff guard file", not a path).

## Left to the builder

- Exact SQL, script argument names and output wording, provided the conversation stays voice friendly.
- How to install the local plugin (local marketplace entry) and verify the skill loads.
- How much of git history and transcripts to read per run, within a modest token budget (aim under about 15k tokens of material per run).
- Ticket body format and label colours.
