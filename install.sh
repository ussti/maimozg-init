#!/usr/bin/env bash
# Local Agent Kit — global installer.
# Installs the shared layer once into ~/.claude: operator profile, global rules, a shared
# learnings journal, guardrail hooks, memory scripts and skills. Projects are scaffolded
# separately. Re-runnable: files you edited are kept, kit files you never touched upgrade.
# No server, no network, no keys.
#
# Usage: bash install.sh [--yes] [--name NAME] [--address ADDRESS] [--timezone TZ]
#   [--language LANGUAGE] [--upkeep-at HH:MM | --no-upkeep] [--no-superpowers]
#   [--projects-dir DIR]
# Without --yes and on a terminal it asks for each value; otherwise it uses the defaults
# (with --yes the daily memory upkeep is scheduled only when --upkeep-at is given, and the
# projects folder is created only when --projects-dir is given).
set -euo pipefail

KIT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
T="$KIT_DIR/templates"
KC="$KIT_DIR/scripts/kit-config.py"
DEST="$HOME/.claude"
AK="$DEST/agent-kit"
MANIFEST="$AK/manifest.json"
MIN_PYTHON="3.8"

say() { printf '%s\n' "$*"; }
die() { printf 'agent-kit: %s\n' "$*" >&2; exit 1; }

usage() {
  sed -n '8,13p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
}

detect_timezone() {
  local link zone
  link="$(readlink /etc/localtime 2>/dev/null || true)"
  case "$link" in
    *zoneinfo/*) zone="${link##*zoneinfo/}" ;;
    *) zone="" ;;
  esac
  if [ -z "$zone" ] && [ -f /etc/timezone ]; then
    zone="$(head -n 1 /etc/timezone)"
  fi
  printf '%s' "${zone:-UTC}"
}

# Daily memory upkeep runs while the computer is on: cron skips runs during sleep.
DEFAULT_UPKEEP_AT="13:00"
# The plugin also sits in the official catalog; this marketplace is the author's own.
SUPERPOWERS_MARKETPLACE="obra/superpowers-marketplace"
SUPERPOWERS_PLUGIN="superpowers@superpowers-marketplace"

ASSUME_YES=0
NAME="" ADDRESS="" TIMEZONE="" LANGUAGE=""
UPKEEP_AT="" NO_UPKEEP=0 NO_SUPERPOWERS=0 PROJECTS_DIR=""
while [ $# -gt 0 ]; do
  case "$1" in
    --yes|-y) ASSUME_YES=1; shift ;;
    --name|--address|--timezone|--language|--upkeep-at|--projects-dir)
      [ $# -ge 2 ] || die "$1 needs a value"
      case "$1" in
        --name) NAME="$2" ;;
        --address) ADDRESS="$2" ;;
        --timezone) TIMEZONE="$2" ;;
        --language) LANGUAGE="$2" ;;
        --upkeep-at) UPKEEP_AT="$2" ;;
        --projects-dir) PROJECTS_DIR="$2" ;;
      esac
      shift 2 ;;
    --no-upkeep) NO_UPKEEP=1; shift ;;
    --no-superpowers) NO_SUPERPOWERS=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) die "unknown option $1 (see --help)" ;;
  esac
done

valid_time() {
  printf '%s' "$1" | grep -Eq '^([01]?[0-9]|2[0-3]):[0-5][0-9]$'
}
[ -z "$UPKEEP_AT" ] || [ "$NO_UPKEEP" -eq 0 ] || die "--upkeep-at and --no-upkeep exclude each other"
[ -z "$UPKEEP_AT" ] || valid_time "$UPKEEP_AT" || die "--upkeep-at $UPKEEP_AT is not HH:MM"

# The projects folder holds the middle CLAUDE.md layer: Claude Code loads CLAUDE.md from
# every parent of the session folder, so one file here reaches every project inside it.
# It must be a real folder below HOME: HOME already has ~/.claude/CLAUDE.md.
check_projects_dir() {
  python3 - "$1" "$HOME" <<'PY'
import os, sys
raw, home = sys.argv[1], os.path.realpath(sys.argv[2])
if not os.path.isabs(raw):
    sys.exit(f"--projects-dir {raw} must be an absolute path")
path = os.path.realpath(raw)
claude = os.path.join(home, ".claude")
if path == home or home.startswith(path.rstrip(os.sep) + os.sep) or path == os.sep:
    sys.exit(f"--projects-dir {raw} must be a folder inside your home folder, not above it")
if path == claude or path.startswith(claude + os.sep):
    sys.exit(f"--projects-dir {raw} must not be inside ~/.claude")
PY
}

# ---- dependencies
command -v python3 >/dev/null 2>&1 || die "python3 $MIN_PYTHON+ is required"
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' \
  || die "python3 $MIN_PYTHON+ is required (found $(python3 -V 2>&1))"
[ -f "$KC" ] || die "kit is incomplete: scripts/kit-config.py missing"
[ -z "$PROJECTS_DIR" ] || check_projects_dir "$PROJECTS_DIR" || die "nothing was installed"
if ! command -v node >/dev/null 2>&1; then
  say "note: node not found -- memory recall and the learnings engine stay off until it is installed"
fi

# ---- answers
ask() {
  local prompt="$1" default="$2" value=""
  read -r -p "$prompt [$default]: " value || true
  printf '%s' "${value:-$default}"
}
DEFAULT_NAME="${USER:-operator}"
DEFAULT_TZ="$(detect_timezone)"
if [ "$ASSUME_YES" -eq 0 ] && [ -t 0 ]; then
  say "== Local Agent Kit: global layer =="
  [ -n "$NAME" ] || NAME="$(ask 'Your name' "$DEFAULT_NAME")"
  [ -n "$ADDRESS" ] || ADDRESS="$(ask 'How should the agent address you' "$NAME")"
  [ -n "$TIMEZONE" ] || TIMEZONE="$(ask 'Timezone' "$DEFAULT_TZ")"
  [ -n "$LANGUAGE" ] || LANGUAGE="$(ask 'Language for replies' 'English')"
  if [ -z "$UPKEEP_AT" ] && [ "$NO_UPKEEP" -eq 0 ]; then
    say "Memory upkeep tidies every project's memory once a day; it takes seconds."
    say "Pick a time when this computer is usually on: a sleeping computer skips the run."
    while :; do
      UPKEEP_AT="$(ask "Daily upkeep time, HH:MM (or 'no')" "$DEFAULT_UPKEEP_AT")"
      case "$UPKEEP_AT" in no|No|NO|n|N) UPKEEP_AT=""; NO_UPKEEP=1; break ;; esac
      valid_time "$UPKEEP_AT" && break
      say "  not a time: use HH:MM, for example 13:00"
    done
  fi
  if [ -z "$PROJECTS_DIR" ]; then
    say "A projects folder keeps your projects together, with one CLAUDE.md for all of them."
    while :; do
      PROJECTS_DIR="$(ask "Projects folder (or 'no')" "$HOME/Projects")"
      case "$PROJECTS_DIR" in no|No|NO|n|N) PROJECTS_DIR=""; break ;; esac
      check_projects_dir "$PROJECTS_DIR" && break
    done
  fi
fi
NAME="${NAME:-$DEFAULT_NAME}"
ADDRESS="${ADDRESS:-$NAME}"
TIMEZONE="${TIMEZONE:-$DEFAULT_TZ}"
LANGUAGE="${LANGUAGE:-English}"
SECRETS_DIR="$HOME/.config/agent-kit"

kc() { python3 "$KC" "$@"; }

# ---- preflight: refuse a malformed settings.json or CLAUDE.md before anything is written
GLOBAL_MD="$DEST/CLAUDE.md"
kc merge-settings "$DEST/settings.json" "$T/global/settings.json" --manifest "$MANIFEST" \
  --check >/dev/null || die "fix $DEST/settings.json (see above); nothing was installed"
kc marker-block "$GLOBAL_MD" "$T/global/claude-block.md" --name agent-kit --check >/dev/null \
  || die "fix $GLOBAL_MD (see above); nothing was installed"

# ---- stage the payload: only what an installed kit runs
STAGE="$(mktemp -d "${TMPDIR:-/tmp}/agent-kit.XXXXXX")"
trap 'rm -rf "$STAGE"' EXIT
mkdir -p "$STAGE/hooks" "$STAGE/scripts" "$STAGE/core" "$STAGE/tools"
for src in "$KIT_DIR"/hooks/* "$KIT_DIR"/scripts/*; do
  [ -f "$src" ] || continue
  case "$src" in *.test.mjs) continue ;; esac
  case "$src" in
    "$KIT_DIR"/hooks/*) cp -p "$src" "$STAGE/hooks/" ;;
    *) cp -p "$src" "$STAGE/scripts/" ;;
  esac
done
VARS=(--var "OPERATOR_NAME=$NAME" --var "OPERATOR_ADDRESS=$ADDRESS"
      --var "TIMEZONE=$TIMEZONE" --var "LANGUAGE=$LANGUAGE" --var "SECRETS_DIR=$SECRETS_DIR")
kc render "$T/core/USER.md.template" "$STAGE/core/USER.md" "${VARS[@]}"
kc render "$T/global/rules.md.template" "$STAGE/core/rules.md" "${VARS[@]}"
kc render "$T/global/TOOLS.md.template" "$STAGE/tools/TOOLS.md" "${VARS[@]}"
# project command and the templates it scaffolds from
mkdir -p "$STAGE/bin" "$STAGE/templates/project" "$STAGE/templates/core/warm" \
  "$STAGE/templates/core/hot"
cp -p "$KIT_DIR/bin/agent-kit" "$STAGE/bin/agent-kit"
cp -p "$T/project/CLAUDE.md.template" "$T/project/settings.json" \
  "$T/project/LEARNINGS.md.template" "$STAGE/templates/project/"
cp -p "$T/core/MEMORY.md.template" "$STAGE/templates/core/"
cp -p "$T/core/warm/decisions.md.template" "$STAGE/templates/core/warm/"
cp -p "$T/core/hot/recent.md.template" "$T/core/hot/handoff.md.template" \
  "$STAGE/templates/core/hot/"

# ---- payload and core: kit-owned files upgrade, edited ones are kept
say "-- installing into $AK"
mkdir -p "$AK"
kc install-tree "$STAGE/hooks" "$AK/hooks" --manifest "$MANIFEST"
kc install-tree "$STAGE/scripts" "$AK/scripts" --manifest "$MANIFEST"
kc install-tree "$STAGE/core" "$AK/core" --manifest "$MANIFEST"
kc install-tree "$STAGE/tools" "$AK/tools" --manifest "$MANIFEST"
kc install-tree "$STAGE/bin" "$AK/bin" --manifest "$MANIFEST"
kc install-tree "$STAGE/templates" "$AK/templates" --manifest "$MANIFEST"

# data the agent writes: created once, never replaced
mkdir -p "$AK/core/learnings"
[ -e "$AK/core/LEARNINGS.md" ] || cp "$T/core/LEARNINGS.md.template" "$AK/core/LEARNINGS.md"
[ -e "$AK/core/learnings/episodes.jsonl" ] || : > "$AK/core/learnings/episodes.jsonl"
( umask 077; mkdir -p "$SECRETS_DIR" )

# Claude Code finds skills one level deep (skills/<name>/SKILL.md), so a bundle such as
# deep-research/ is flattened: each sub-skill becomes its own skill carrying the bundle's
# LICENSE and NOTICE.md.
mkdir -p "$STAGE/skills"
for dir in "$KIT_DIR"/skills/*/; do
  [ -d "$dir" ] || continue
  if [ -f "$dir/SKILL.md" ]; then
    cp -Rp "$dir" "$STAGE/skills/$(basename "$dir")"
    continue
  fi
  for sub in "$dir"*/; do
    [ -f "$sub/SKILL.md" ] || continue
    name="$(basename "$sub")"
    cp -Rp "$sub" "$STAGE/skills/$name"
    for extra in LICENSE NOTICE.md; do
      if [ -f "$dir/$extra" ]; then cp -p "$dir/$extra" "$STAGE/skills/$name/"; fi
    done
  done
done

say "-- skills into $DEST/skills"
for dir in "$STAGE"/skills/*/; do
  [ -d "$dir" ] || continue
  name="$(basename "$dir")"
  kc install-tree "$dir" "$DEST/skills/$name" --manifest "$MANIFEST" --unit
done

# language rules: added when missing, an existing file is never touched
mkdir -p "$DEST/rules"
for lang in bash python typescript; do
  if [ ! -e "$DEST/rules/$lang.md" ]; then
    cp "$T/global-rules/$lang.md" "$DEST/rules/$lang.md"
    say "  added language rules $DEST/rules/$lang.md"
  fi
done

# ---- activation: imports into the global CLAUDE.md, then hooks into settings
if [ ! -e "$GLOBAL_MD" ]; then
  cp "$T/global/CLAUDE.md.template" "$GLOBAL_MD"
fi
kc marker-block "$GLOBAL_MD" "$T/global/claude-block.md" --name agent-kit \
  || die "could not update $GLOBAL_MD (see above); nothing was activated"
kc merge-settings "$DEST/settings.json" "$T/global/settings.json" --manifest "$MANIFEST" \
  || die "could not update $DEST/settings.json (see above); hooks not activated"
# last, so a VERSION file means the install finished
kc install-file "$KIT_DIR/VERSION" "$AK/VERSION" --manifest "$MANIFEST"

# ---- after the layer: Superpowers and the upkeep schedule; a failure here only warns
CLAUDE_BIN="${AGENT_KIT_CLAUDE:-claude}"
SP_STATUS="skipped (--no-superpowers)"
if [ "$NO_SUPERPOWERS" -eq 0 ]; then
  HAVE_CLAUDE=0
  command -v "$CLAUDE_BIN" >/dev/null 2>&1 && HAVE_CLAUDE=1
  if [ "$HAVE_CLAUDE" -eq 1 ] \
      && "$CLAUDE_BIN" plugin list 2>/dev/null | grep -q 'superpowers@'; then
    SP_STATUS="already installed"
  else
    # Declared in settings.json, Claude Code (the app too) fetches it on next start;
    # the claude CLI, when present, fetches it right away.
    sp_state="$(kc enable-plugin "$DEST/settings.json" "$SUPERPOWERS_PLUGIN" \
      --marketplace-repo "$SUPERPOWERS_MARKETPLACE")" || sp_state="refused"
    case "$sp_state" in
      present) SP_STATUS="already enabled" ;;
      disabled) SP_STATUS="off: disabled in $DEST/settings.json, left as is" ;;
      *)
        if [ "$sp_state" = "enabled" ]; then
          SP_STATUS="enabled, Claude downloads it on next start"
        else
          SP_STATUS="not installed: could not update $DEST/settings.json"
        fi
        if [ "$HAVE_CLAUDE" -eq 1 ]; then
          say "-- installing Superpowers (planning, TDD, debugging, review)"
          if ! "$CLAUDE_BIN" plugin marketplace list 2>/dev/null \
              | grep -q 'superpowers-marketplace'; then
            "$CLAUDE_BIN" plugin marketplace add "$SUPERPOWERS_MARKETPLACE" >/dev/null 2>&1 || true
          fi
          if "$CLAUDE_BIN" plugin install "$SUPERPOWERS_PLUGIN" >/dev/null 2>&1; then
            SP_STATUS="installed"
          fi
        fi ;;
    esac
  fi
fi

UPKEEP_STATUS="off"
if [ -n "$UPKEEP_AT" ]; then
  if "$AK/bin/agent-kit" cron install --at "$UPKEEP_AT" >/dev/null 2>&1; then
    UPKEEP_STATUS="daily at $UPKEEP_AT"
  else
    UPKEEP_STATUS="not scheduled: agent-kit cron install --at $UPKEEP_AT failed"
  fi
fi

PROJECTS_STATUS="off"
if [ -n "$PROJECTS_DIR" ]; then
  if mkdir -p "$PROJECTS_DIR" && pf_status="$(kc install-file "$T/projects/CLAUDE.md.template" \
      "$PROJECTS_DIR/CLAUDE.md" --manifest "$MANIFEST")"; then
    case "$pf_status" in
      modified|foreign) PROJECTS_STATUS="$PROJECTS_DIR (your CLAUDE.md there is kept)" ;;
      *) PROJECTS_STATUS="$PROJECTS_DIR" ;;
    esac
  else
    PROJECTS_STATUS="not created: could not write $PROJECTS_DIR/CLAUDE.md"
  fi
fi

say
say "== Done: agent kit $(cat "$KIT_DIR/VERSION") installed in $AK"
say "   Superpowers: $SP_STATUS"
say "   Memory upkeep: $UPKEEP_STATUS"
say "   Projects folder: $PROJECTS_STATUS"
case "$SP_STATUS" in
  enabled*|"not installed"*)
    say "   If Superpowers is missing after a restart, add it inside claude:"
    say "       /plugin marketplace add $SUPERPOWERS_MARKETPLACE"
    say "       /plugin install $SUPERPOWERS_PLUGIN" ;;
esac
case "$UPKEEP_STATUS" in
  off|"not scheduled"*)
    say "   To schedule upkeep later (pick a time the computer is on):"
    say "       \"\$HOME/.claude/agent-kit/bin/agent-kit\" cron install --at $DEFAULT_UPKEEP_AT" ;;
esac
say "Next:"
say "  1) Open claude in any folder and type /onboard -- it fills your profile (all projects)"
say "  2) Open claude in a project folder: its memory starts by itself in the first session"
say "  3) Optional skill keys: see CHECKLIST.md"
