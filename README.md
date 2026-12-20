# Interrogator

A personal Claude Code plugin. Type `/interrogate` in any project and Claude asks you one short question at a time about what was really built there: what a part does, why it was built that way, and what happens if it changes or fails. It scores each answer from 0 to 3, tells you what was right and what was missing, and teaches you until you can explain it yourself. Everything is recorded across all your projects, and twice a week it turns your open gaps into learning tickets on your private GitHub board.

It is started only by you. It adds no hooks and no MCP server, so its only cost in other sessions is one skill line (about 106 tokens).

## Use

| Say | What happens |
|---|---|
| `/interrogate` | a run on the project you are in; say "stop" to finish |
| `/interrogate auth` | questions only on that topic |
| `/interrogate tickets` | work the questions behind this project's open tickets |
| `/interrogate stats` | a spoken summary of how you are doing |

The plain `/interrogate` form works (checked 2026-12-17).

Scores: 0 wrong or no idea, 1 partly right, 2 mostly right with a gap, 3 you could explain it to someone else. Only a 3 passes. A 3 after Claude explained it is provisional and is asked again, worded differently, at the start of the next run.

## Where things live

- Record: `~/.claude/interrogator/iq.db` (SQLite). Set `IQ_HOME` to use another folder.
- Learner profile: `~/.claude/interrogator/profile.md`, rewritten by Claude at the end of each run.
- Everything above stays on your own machine; nobody else's record or profile is shared with you, and yours is not shared with them.
- Tickets: a private repo `<you>/understanding` and a board "Understanding" on your own GitHub account, with a Stage field: To learn, Learning, Understood. Due after each Wednesday and Sunday; made at the first run after that. The account is the one signed in to `gh` at the first ticket run (or `IQ_GH_USER` if set), and it is kept from then on, so switching `gh` accounts later never moves your tickets. All `gh` calls run as that account through `GH_TOKEN`, never by switching accounts.

## The helper script

`python3 scripts/iq.py --help`. Commands: `start`, `end`, `area add|set`, `seen`, `concept add`, `question add`, `attempt`, `stats [--full]`, `tickets setup|sync [--dry-run]`. Each prints one JSON object.

## Install and update

You need Claude Code and Python 3. For learning tickets you also need the GitHub CLI, signed in with `gh auth login`.

```
claude plugin marketplace add ebenezermerd/Interrogator
claude plugin install interrogator@interrogator-local
```

After changing the plugin, bump `version` in `.claude-plugin/plugin.json` (an unchanged version is not reinstalled), then run `claude plugin marketplace update interrogator-local` and `claude plugin update interrogator@interrogator-local`, then start a new session.

## Tests

`python3 -m unittest discover -s tests -v` (Python 3 standard library only).
