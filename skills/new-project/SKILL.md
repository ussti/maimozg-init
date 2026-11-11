---
name: new-project
description: Start a project from the Local Agent Kit structure -- per-project memory (decisions, handoff, recent journal, archive), the import block in the project's CLAUDE.md, memory hooks and maintenance registration. Use when the operator says "new project", "set up this project", "start a project here", "подключи проект", "новый проект", "заведи проект", or wants the project's memory imported through its CLAUDE.md so it travels with the repo. Memory itself starts automatically in every folder; this skill is optional. Also lists registered projects ("какие у меня проекты").
---

# New project

Project memory already starts by itself: the first session in any folder creates `.claude/core`
(kept out of git) and loads it at every session start. If the operator only wants the agent to
remember the work, say so and stop. Run this skill when they want more: a project name, the
import block in the project's `CLAUDE.md`, the memory hooks in `.claude/settings.local.json`.

All the work is done by one command; this skill only decides the folder and reports. Never
create `.claude/core`, CLAUDE.md blocks, hooks or registry entries by hand.

```
"$HOME/.claude/agent-kit/bin/agent-kit" new "<folder>"
"$HOME/.claude/agent-kit/bin/agent-kit" list
```

## Flow

1. Folder: the one the operator named; otherwise the current project folder. Say which folder
   you are about to set up in one line. If it is the home folder, `~/.claude`, or a folder that
   holds many unrelated projects, ask before running.
2. Run `agent-kit new "<folder>"` (add `--name "<name>"` if the operator gave one). Quote the
   path: folder names often contain spaces.
3. Read the exit code and the output:
   - `0` -- report what it created (or "already set up, nothing changed" on a re-run).
   - `1` with "already exists; run again with --adopt" -- the folder already has a
     CLAUDE.md the operator wrote. Show that, and ask whether to keep it and add only the kit's
     import block. Only on a clear yes run again with `--adopt`. Never delete or rewrite their
     CLAUDE.md.
   - any other refusal -- show the message as is; nothing was written. Do not work around it.
   - `agent-kit: ... missing; re-run install.sh` -- the kit is not installed for this user;
     point to install.sh and stop.
4. Finish with one line: the import block works from the next session opened in that folder
   (CLAUDE.md is read at session start); the existing memory is kept.

## Notes

- Project memory stays in the project. Lessons go to the project's `.claude/core/LEARNINGS.md`;
  the global journal gets a lesson only by promotion the operator agrees to.
- Local memory and logs are gitignored by the command; nothing private is committed.
- `agent-kit maintain` tidies every registered project's memory; `agent-kit cron install`
  schedules it nightly. Mention it only if the operator asks about upkeep.
