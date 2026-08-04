# Example — `assistant` (personal assistant-strategist-coach)

A filled reference agent so you can see the finished shape before building your own. This shows the
**personalized layer** — the files that make an agent *yours*:

```
.claude/
  CLAUDE.md              filled SOUL (role, character, principles)
  core/USER.md           a completed operator profile
  core/rules.md          boundaries
  core/AGENTS.md         models + recall config
  core/warm/decisions.md two seeded decisions
  core/hot/handoff.md    one seeded session entry
  core/MEMORY.md         a seeded topic index
  tools/TOOLS.md
  settings.json          hooks wired (grep-recall, safety, self-learning)
```

**Not shown here** (to avoid duplication): `hooks/`, `scripts/`, and `skills/`. Those are identical
for every agent and are copied in by `install.sh` — see the kit root.

To make your own, don't copy this by hand — run `bash install.sh` and answer the prompts, then fill
`core/USER.md` like the one here.

Try the recall: with this folder as the project, a prompt like *"what did we decide about weekly
planning?"* makes `local-recall.mjs` surface the `decisions.md` entry.
