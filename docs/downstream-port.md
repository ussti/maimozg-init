# Port of downstream core fixes

This repo is the core source for `tg-agent-init` (`scripts/sync-core.sh` copies `templates/`,
`hooks/`, `scripts/`, `skills/onboard` and `cron/install-cron.sh` from here). Between 2026-09-28
and 2026-11-09 these fixes landed directly in `tg-agent-init/core/` and were ported back on
2026-11-10, so the next sync does not erase them:

| tg-agent-init commit | Change | Files here |
|---|---|---|
| 1c8aff9 | memory-rotate no longer archives the MEMORY.md index | scripts/memory-rotate.sh, scripts/tests/test_memory_rotate.py |
| c41deb5 | decisions.md rotation by entry date | scripts/rotate-warm.sh, scripts/tests/test_rotate_warm.py |
| 54a74c1 | crontab read under pipefail, installer fixes | cron/install-cron.sh |
| 3900aee | default writing rules in rules.md | templates/core/rules.md.template |
| 029b1ac | 5-question onboarding, defaults + Overrides slot | templates/**, skills/onboard/SKILL.md |
| sync-core rewrites | generic comments instead of names | hooks/write-handoff.sh, scripts/learnings-engine.mjs |

Not ported: the `/check` self-check step (54cd0f2) — it depends on `kit/bin/agent-selfcheck`,
which checks the server runtime. The local kit has no `/check`.
Local adaptations: USER.md `Channels` default is Claude Code (terminal or desktop app); the keys
folder in TOOLS.md is `~/.config/agent-kit/<agent>` and is created by the installer.
