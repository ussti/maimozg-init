#!/usr/bin/env bash
# Local Agent Kit — global installer.
# Installs the shared layer once into ~/.claude: operator profile, global rules, a shared
# learnings journal, guardrail hooks, memory scripts and skills. Projects are scaffolded
# separately. Re-runnable: files you edited are kept, kit files you never touched upgrade.
# No server, no network, no keys.
#
# Usage: bash install.sh [--yes] [--name NAME] [--address ADDRESS] [--timezone TZ]
#                        [--language LANGUAGE]
# Without --yes and on a terminal it asks for each value; otherwise it uses the defaults.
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
  sed -n '8,10p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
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

ASSUME_YES=0
NAME="" ADDRESS="" TIMEZONE="" LANGUAGE=""
while [ $# -gt 0 ]; do
  case "$1" in
    --yes|-y) ASSUME_YES=1; shift ;;
    --name|--address|--timezone|--language)
      [ $# -ge 2 ] || die "$1 needs a value"
      case "$1" in
        --name) NAME="$2" ;;
        --address) ADDRESS="$2" ;;
        --timezone) TIMEZONE="$2" ;;
        --language) LANGUAGE="$2" ;;
      esac
      shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) die "unknown option $1 (see --help)" ;;
  esac
done

# ---- dependencies
command -v python3 >/dev/null 2>&1 || die "python3 $MIN_PYTHON+ is required"
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' \
  || die "python3 $MIN_PYTHON+ is required (found $(python3 -V 2>&1))"
[ -f "$KC" ] || die "kit is incomplete: scripts/kit-config.py missing"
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

say
say "== Done: agent kit $(cat "$KIT_DIR/VERSION") installed in $AK"
say "Next:"
say "  1) Superpowers (once, inside claude):"
say "       /plugin marketplace add obra/superpowers"
say "       /plugin install superpowers@superpowers-marketplace"
say "  2) Open claude in any folder and type /onboard -- it fills your profile (all projects)"
say "  3) Give a project its memory: say \"new project\" in claude there, or run in the folder:"
say "       \"\$HOME/.claude/agent-kit/bin/agent-kit\" new ."
say "  4) Optional: tidy every project's memory nightly (or run maintain by hand):"
say "       \"\$HOME/.claude/agent-kit/bin/agent-kit\" cron install"
say "  5) Optional skill keys: see CHECKLIST.md"
