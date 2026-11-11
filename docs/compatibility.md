# Compatibility and known limits

## Platforms and versions

| Component | Minimum | Notes |
|-----------|---------|-------|
| OS | macOS, Linux | Windows only through WSL (untested) |
| bash | 3.2 | the stock macOS `/bin/bash` works; scripts avoid GNU-only `sed`/`grep` flags |
| Python | 3.8 | stdlib only; the installer refuses to run without it |
| Node.js | 18 | recall and the learnings engine; without Node the recall hook exits quietly |
| Claude Code | current release | terminal `claude` or the Code tab of the desktop app |

CI runs the shell self-test and the Python tests on `ubuntu-latest` and `macos-latest`
(`/bin/bash` 3.2 there), plus a floor job with Python 3.8 and Node 18.

## Desktop app

The Code tab reads the same `~/.claude` as the terminal, so the global layer works there unchanged.
Project memory depends on the folder the session is opened in: open the project folder itself, not
its parent. A parent folder without `.claude/core` gets the profile and rules but no project memory.

## Git worktrees

A worktree is a separate checkout, and the gitignored parts of project memory do not exist in it:

- `hot/handoff.md` and `hot/recent.md` are gitignored, so a worktree session starts without the
  handoff and writes no journal;
- `.claude/settings.local.json` is gitignored, so the project hooks (recall, handoff, logging) do not
  run there;
- committed `decisions.md`, `MEMORY.md` and `LEARNINGS.md` show the state of the worktree's commit,
  not the latest one.

Keep memory work in the main checkout. To give a long-lived worktree its own memory, run
`agent-kit new .` inside it; it is then a separate project.

## Nightly upkeep on macOS

`agent-kit cron install` adds one crontab line. On macOS:

- **Sleep skips runs.** cron does not catch up after the Mac wakes. Run `agent-kit maintain` by hand
  if the Mac is usually asleep at the scheduled time, or pick a time it is awake (`--at HH:MM`).
- **Protected folders.** Projects in `Documents`, `Desktop` or `Downloads` need Full Disk Access for
  `/usr/sbin/cron` (System Settings → Privacy & Security). Without it the job fails silently for those
  projects.
- **PATH.** cron runs with a minimal PATH, so the installer writes the current locations of `python3`,
  `bash` and `node` into the line. Homebrew lives in `/opt/homebrew` on Apple Silicon and
  `/usr/local` on Intel: after moving to another Mac or reinstalling Homebrew, run
  `agent-kit cron install` again.

Skipping upkeep is safe: memory keeps working and grows until the next `maintain`.

## Legacy files

The per-agent installer is gone, but these files stay because `tg-agent-init` syncs them from this
repo (see [downstream-port.md](downstream-port.md)):

- `templates/CLAUDE.md.template`, `templates/global-CLAUDE.md.template`,
  `templates/settings.json.template`, `templates/core/rules.md.template`,
  `templates/tools/TOOLS.md.template`;
- `cron/install-cron.sh`, `cron/crontab.snippet`, `cron/com.local-agent-kit.memory.plist`.

The local kit itself uses `templates/global/`, `templates/project/`, `templates/global-rules/`, the
other files in `templates/core/`, and `agent-kit cron` instead of the `cron/` folder.
