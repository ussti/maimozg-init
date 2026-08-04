# Optional — OpenViking semantic recall

**Off by default.** The kit's default recall is local keyword grep (`hooks/local-recall.mjs`) — no
server, works everywhere. This module upgrades recall to **semantic** (meaning-based) search over your
cold archive, at the cost of running a local [OpenViking](https://pypi.org/project/openviking/)
instance. Only worth it once your archive is large and you miss things by wording.

## What's here

- `auto-recall.mjs` — UserPromptSubmit hook that queries OpenViking and injects semantic matches
  (same shape as `local-recall.mjs`). No-ops if OpenViking env vars are unset.
- `ov-session-sync.sh` — pushes `hot/recent.md` + `warm/decisions.md` into OpenViking (run daily via
  cron). No-ops unless configured.

## Enable (advanced)

1. **Run OpenViking locally** (see its docs) and note its URL (usually `http://localhost:1933`),
   an API key, and your account id.
2. **Set the env vars** (shell profile or a `.env` next to your agent's `.claude`):
   ```bash
   export OPENVIKING_URL="http://localhost:1933"
   export OPENVIKING_KEY="your-key"
   export OPENVIKING_ACCOUNT="your-account"
   ```
3. **Add the semantic recall hook** — either replace `local-recall.mjs` in `settings.json`'s
   `UserPromptSubmit` with this `auto-recall.mjs`, or run both (grep + semantic).
4. **Schedule the sync** — add a cron line, e.g.
   `30 6 * * * AGENT_WS="<agent>/.claude" <agent>/.claude/scripts/ov-session-sync.sh`.

The `install.sh` "optional add-ons" step can wire steps 3–4 for you if you answer **yes** to
OpenViking. You still do steps 1–2 (run OpenViking + set the env) yourself.

## Disable

Remove the hook from `settings.json` and the sync cron line, or just unset the env vars — both hooks
no-op when OpenViking isn't configured. The default grep recall keeps working throughout.
