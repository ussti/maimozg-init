# Notice — bundled components

This kit is MIT-licensed (see `LICENSE`). It bundles two third-party skills under their own licenses,
kept in their folders:

| Component | Source | License |
|-----------|--------|---------|
| `skills/deep-research/` | [Weizhena/Deep-Research-skills](https://github.com/Weizhena/Deep-Research-skills) (research-en) | MIT — © 2026 Lan Zheng (`skills/deep-research/LICENSE`) |
| `skills/skill-creator/` | [anthropics/skills](https://github.com/anthropics/skills) | Apache-2.0 (`skills/skill-creator/LICENSE.txt`) |

Installed separately (not bundled), from their own upstreams:

| Tool | Source | License |
|------|--------|---------|
| superpowers | [obra/superpowers](https://github.com/obra/superpowers) | MIT |
| Brave Search (optional) | [brave/brave-search-skills](https://github.com/brave/brave-search-skills) | MIT |

Everything else — identity/memory templates, hooks, rotation scripts, `local-recall.mjs`, and the
five wrapper skills (`quick-reminders`, `groq-voice`, `youtube-transcript`, `markdown-new`, `gws`) —
is original to this kit under the MIT license above.
