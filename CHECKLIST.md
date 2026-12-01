# Checklist — from a clean Mac to a working setup

No terminal? Step-by-step guide in Russian for the desktop app: [docs/install-desktop-ru.md](docs/install-desktop-ru.md).

Steps 1–4 are the whole setup, about 15 minutes. Steps 5–7 are optional.

## 1. Prepare the Mac (once)

Skip anything you already have.

- [ ] **Homebrew**:
      `/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"`
- [ ] Run the two `eval ... brew shellenv` lines Homebrew prints at the end (on Apple Silicon it
      lives in `/opt/homebrew` and is not on PATH until you do), then open a new terminal.
- [ ] **Node, Git, Python**: `brew install node git python`
- [ ] **Claude Code**: `curl -fsSL https://claude.ai/install.sh | bash`
- [ ] `claude` → log in **with your subscription** (Pro/Max), not an API key → `/exit`

The desktop app works too: its Code tab runs the same Claude Code locally and reads the same
`~/.claude`, so everything below applies to it.

## 2. Install the kit (once)

- [ ] `git clone <this-repo> local-agent-kit && cd local-agent-kit`
- [ ] `bash install.sh` → answer: your name, how to address you, timezone, language, and the
      daily memory-upkeep time (default 13:00; pick a time the computer is on)
- [ ] The installer adds Superpowers (planning, TDD, debugging, review): it enables the plugin in
      `~/.claude/settings.json`, and Claude Code (the desktop app too) downloads it on next start.
      If `/` in a new session shows no `superpowers:` skills, run inside `claude`:
      `/plugin marketplace add obra/superpowers-marketplace`, then
      `/plugin install superpowers@superpowers-marketplace`

- [ ] Put the `agent-kit` command on PATH (the commands below assume it):
      `echo 'export PATH="$HOME/.claude/agent-kit/bin:$PATH"' >> ~/.zshrc`, then open a new
      terminal. Without it, use the full path `"$HOME/.claude/agent-kit/bin/agent-kit"`.

Check: `~/.claude/CLAUDE.md` now has an `agent-kit` block, and `agent-kit list` runs.

## 3. Fill in your profile

- [ ] Open `claude` in any folder and type `/onboard`. One question at a time: who you are, links,
      goals, style, services. Skip anything; run `/onboard` again later for the rest.

The answers go to `~/.claude/agent-kit/core/USER.md`, which loads in every project, and to
`tools/TOOLS.md`, which the agent reads when it needs a tool.

## 4. Give a project its memory

- [ ] Open the project folder (in the desktop app: the exact project folder, not its parent).
      Memory turns on by itself in the first session there; nothing to run.
- [ ] Optional: `agent-kit new .` (or say "new project") also adds an import block to the
      folder's `CLAUDE.md` and names the project. If the folder already has your own `CLAUDE.md`,
      `agent-kit new . --adopt` adds the block and keeps your text.

Repeat for every project that should remember its work. `agent-kit list` shows them.

## 5. Optional — skill keys

Add only the keys you will use; a skill without its key stays inert and says what it needs.

- [ ] `GROQ_API_KEY` — voice transcription (https://console.groq.com/keys, free)
- [ ] `BRAVE_SEARCH_API_KEY` — web search for deep-research (https://api.search.brave.com)
- [ ] `GOOGLE_ACCESS_TOKEN` — Google Workspace read (`gcloud auth print-access-token`)
- [ ] `JINA_API_KEY` — higher rate limit for markdown-new

Keep key files in `~/.config/agent-kit/` (the installer creates it, private). **Never commit them.**

## 6. Daily upkeep

- [ ] Scheduled by the installer if you gave a time. To change or add it later:
      `agent-kit cron install --at HH:MM` (default 13:00); `agent-kit cron remove` turns it off
- [ ] Or run `agent-kit maintain` by hand now and then.

On macOS a sleeping Mac skips the run; see [docs/compatibility.md](docs/compatibility.md).

## 7. Verify it remembers

- [ ] In a project from step 4, ask something, then end the session.
- [ ] `<project>/.claude/core/hot/recent.md` has your turn; `hot/handoff.md` is updated.
- [ ] A new session in that folder knows where the last one stopped.
- [ ] Correct the agent once ("no, that's wrong..."): it offers to record the lesson in the
      project's `.claude/core/LEARNINGS.md`.
