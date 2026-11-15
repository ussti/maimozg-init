# Local memory maintenance (cron)

> **Legacy.** This folder is the per-agent cron setup, kept because `tg-agent-init` syncs it.
> The local kit uses `agent-kit cron install` instead (one daily `agent-kit maintain` line, time asked at install);
> see [docs/compatibility.md](../docs/compatibility.md).

Four small jobs keep your agent's memory compact. They run on **your machine's own scheduler** —
no server involved. All are deterministic (no LLM, no network).

| Time (local) | Job | Action |
|--------------|-----|--------|
| 04:30 | `rotate-warm.sh` | WARM decisions older than ~14 days → COLD |
| 05:00 | `trim-hot.sh` | HOT journal trimmed by size/age |
| 06:00 | `compress-warm.sh` | WARM tidied (dedupe bullets, collapse blanks) |
| 21:00 | `memory-rotate.sh` | COLD archived by month when it grows |

## Install

```bash
bash cron/install-cron.sh ~/path/to/<agent>/.claude
# preview first:
bash cron/install-cron.sh ~/path/to/<agent>/.claude --dry-run
```

Idempotent — re-running replaces this agent's block, never duplicates. `install.sh` runs it for you.

## Skip it?

Memory still works without cron — it just grows larger over time. You can also run any job by hand:
`AGENT_WS=~/path/<agent>/.claude bash scripts/rotate-warm.sh`.

## macOS: launchd alternative

crontab works on macOS too and is what `install-cron.sh` uses. If you prefer the native scheduler,
`com.local-agent-kit.memory.plist` is a starting template — edit the paths and load it with
`launchctl load`.
