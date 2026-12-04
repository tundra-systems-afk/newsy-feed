#!/usr/bin/env bash
# Publish Newsy inbox items to GitHub Pages.
# Newsy writes /workspace/newsy-feed/inbox/<id>.json, then runs this script.
# Inbox files are never deleted or moved until the feed is on origin/main.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOCK="$ROOT/.publish.lock"
LOG="$ROOT/publish.log"
INBOX="$ROOT/inbox"
PROCESSED="$INBOX/processed"
FEED_URL="https://tundra-systems-afk.github.io/newsy-feed/feed.json"

log() {
  local line
  line="$(TZ=America/Anchorage date '+%Y-%m-%d %H:%M:%S %Z') $*"
  printf '%s\n' "$line" | tee -a "$LOG"
}

die() {
  log "ERROR $*"
  exit 1
}

if ! command -v flock >/dev/null; then
  # Cannot use log yet if we exit before lock; still try.
  line="$(TZ=America/Anchorage date '+%Y-%m-%d %H:%M:%S %Z') ERROR flock is required"
  printf '%s\n' "$line" | tee -a "$LOG"
  exit 1
fi

exec 9>"$LOCK"
if ! flock -w 360 9; then
  log "ERROR could not get the publish lock within 360 seconds"
  exit 1
fi

cd "$ROOT"
mkdir -p "$INBOX"

# Refuse unexpected dirty tracked files. feed.json and audio/ are publish outputs
# and may be left dirty after a failed commit; publish.py will rebuild them.
# Inbox is never a tracked publish artifact.
dirty="$(git status --porcelain --untracked-files=no -- . \
  ':!feed.json' ':!audio' ':!publish.log' ':!.publish.lock' ':!tts' || true)"
if [[ -n "$dirty" ]]; then
  log "ERROR repo has unexpected uncommitted changes; inbox items were left in place"
  printf '%s\n' "$dirty" | tee -a "$LOG" >&2
  exit 1
fi

git fetch origin main || die "git fetch failed; inbox items were left in place"

if ! git merge --ff-only origin/main; then
  die "local main could not fast-forward to origin/main; inbox items were left in place"
fi

# If a previous run committed but failed to push, push that first.
if [ "$(git rev-parse HEAD)" != "$(git rev-parse origin/main)" ]; then
  if ! git push origin main; then
    log "ERROR unpushed commit could not be pushed; retrying once after rebase"
    git pull --rebase origin main || die "rebase failed; inbox items were left in place"
    git push origin main || die "git push failed; inbox items were left in place"
  fi
fi

# Privacy backstop: drop personal-finance sentences before TTS or publishing.
# Fail closed if the filter cannot run, so personal text cannot slip through.
PRIVACY="$ROOT/privacy.py"
if [[ ! -f "$PRIVACY" ]]; then
  log "ERROR privacy.py is missing; refusing to publish"
  exit 1
fi
if compgen -G "$INBOX/*.json" > /dev/null; then
  set +e
  python3 "$PRIVACY" --inbox "$INBOX" 2> >(tee -a "$LOG" >&2)
  priv_status=$?
  set -e
  if [ "$priv_status" -ne 0 ]; then
    log "ERROR privacy filter failed (exit $priv_status); inbox items were left in place"
    exit 1
  fi
fi

# When an inbox item has no audio_file, synthesize a newsreader MP3 from the
# script. Failures are logged as WARN and the item still publishes without audio.
TTS_PYTHON="${NEWSY_TTS_PYTHON:-/workspace/newsy-tts/venv/bin/python}"
TTS_SCRIPT="$ROOT/tts/synthesize.py"
if compgen -G "$INBOX/*.json" > /dev/null; then
  if [[ -x "$TTS_PYTHON" && -f "$TTS_SCRIPT" ]]; then
    set +e
    # grep drops harmless library warnings; timeout keeps a hang from blocking the publish.
    timeout 900 "$TTS_PYTHON" "$TTS_SCRIPT" --inbox "$INBOX" 2>&1 >/dev/null | { grep -v -E 'UserWarning|warnings.warn' || true; } | tee -a "$LOG" >&2
    tts_status=${PIPESTATUS[0]}
    set -e
    if [ "$tts_status" -ne 0 ]; then
      log "WARN TTS failed (exit $tts_status); publishing without synthesized audio"
    fi
  else
    log "WARN TTS is not installed ($TTS_PYTHON or $TTS_SCRIPT missing); publishing without synthesized audio"
  fi
fi

set +e
python3 "$ROOT/publish.py"
status=$?
set -e
if [ "$status" -ne 0 ]; then
  log "ERROR publish.py failed (exit $status); inbox items were left in place"
  exit "$status"
fi

# Stage only published artifacts, never inbox, lock, or log.
git add -A -- feed.json audio
if [[ -f .nojekyll ]]; then
  git add -- .nojekyll
fi

pushed=0
if git diff --cached --quiet; then
  if [ "$(git rev-parse HEAD)" != "$(git rev-parse origin/main)" ]; then
    git push origin main || die "git push failed; inbox items were left in place"
    pushed=1
  fi
else
  msg_ids="$(python3 -c 'import json; print(", ".join(i["id"] for i in json.load(open("feed.json"))["items"][:8]))')"
  git commit -m "Publish Newsy feed: ${msg_ids}"
  if ! git push origin main; then
    log "ERROR push failed, rebasing onto origin/main and retrying once"
    git pull --rebase origin main || die "rebase failed; inbox items were left in place"
    git push origin main || die "git push failed; inbox items were left in place"
  fi
  pushed=1
fi

# Confirm origin has our HEAD before touching inbox files.
git fetch origin main || die "post-push fetch failed; inbox items were left in place"
if [ "$(git rev-parse HEAD)" != "$(git rev-parse origin/main)" ]; then
  die "origin/main does not have the local commit; inbox items were left in place"
fi

shopt -s nullglob
files=("$INBOX"/*.json)
archived=0
if ((${#files[@]})); then
  mkdir -p "$PROCESSED"
  # Copy first, then remove the originals, so a crash cannot lose the only copy.
  cp -f "${files[@]}" "$PROCESSED/"
  rm -f "${files[@]}"
  archived=${#files[@]}
fi

head="$(git rev-parse --short HEAD)"
ids="$(python3 -c 'import json; print(",".join(i["id"] for i in json.load(open("feed.json"))["items"][:8]) or "(none)")')"
if [ "$pushed" -eq 1 ]; then
  log "OK published ids=${ids} archived=${archived} head=${head} feed=${FEED_URL}"
else
  log "OK nothing new to push ids=${ids} archived=${archived} head=${head} feed=${FEED_URL}"
fi
exit 0
