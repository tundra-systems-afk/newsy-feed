#!/usr/bin/env python3
"""Build feed.json from inbox/*.json. Called by publish.sh; do not run this alone to publish."""
from __future__ import annotations

import json
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

import privacy

ROOT = Path(__file__).resolve().parent
INBOX = ROOT / "inbox"
AUDIO = ROOT / "audio"
FEED_PATH = ROOT / "feed.json"
PAGES_BASE = "https://tundra-systems-afk.github.io/newsy-feed"
MAX_ITEMS = 20
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
VOICE_RE = re.compile(r"^[a-z]{2}_[a-z0-9]{2,30}$")
AUDIO_EXTS = {".mp3", ".m4a", ".ogg"}
KINDS = {"briefing", "breaking"}


def fail(msg: str) -> None:
    print(f"publish: {msg}", file=sys.stderr)
    raise SystemExit(2)


def parse_time(value: object, where: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        fail(f"{where}: time must be a non-empty ISO 8601 string with an offset")
    try:
        dt = datetime.fromisoformat(value.strip())
    except ValueError:
        fail(f"{where}: time is not valid ISO 8601: {value!r}")
    if dt.tzinfo is None or dt.utcoffset() is None:
        fail(f"{where}: time must include a timezone offset, e.g. 2026-12-03T14:00:00-09:00")
    return dt


def load_json(path: Path) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        fail(f"{path.name}: invalid JSON ({e})")


def validate_item(raw: object, source: str, expected_id: str | None = None) -> dict:
    if not isinstance(raw, dict):
        fail(f"{source}: item must be a JSON object")

    item_id = raw.get("id")
    if not isinstance(item_id, str) or not ID_RE.match(item_id):
        fail(f"{source}: id must match {ID_RE.pattern}")
    if expected_id is not None and item_id != expected_id:
        fail(f"{source}: id {item_id!r} does not match file name")

    title = raw.get("title")
    if not isinstance(title, str) or not title.strip():
        fail(f"{source}: title must be a non-empty string")

    kind = raw.get("kind")
    if kind not in KINDS:
        fail(f"{source}: kind must be 'briefing' or 'breaking'")

    headlines = raw.get("headlines")
    if not isinstance(headlines, list) or not (0 <= len(headlines) <= 3):
        fail(f"{source}: headlines must be an array of 0 to 3 strings")
    if any(not isinstance(h, str) or not h.strip() for h in headlines):
        fail(f"{source}: each headline must be a non-empty string")

    script = raw.get("script")
    if not isinstance(script, str) or not script.strip():
        fail(f"{source}: script must be non-empty plain text")

    dt = parse_time(raw.get("time"), source)
    time_out = raw["time"].strip()

    audio_file = raw.get("audio_file", None)
    if audio_file is not None and audio_file is not False:
        if not isinstance(audio_file, str) or not audio_file.strip():
            fail(f"{source}: audio_file must be an absolute path or null")
        audio_path = Path(audio_file)
        if not audio_path.is_absolute():
            fail(f"{source}: audio_file must be an absolute path")
        if not audio_path.is_file():
            fail(f"{source}: audio file does not exist: {audio_path}")
        ext = audio_path.suffix.lower()
        if ext not in AUDIO_EXTS:
            fail(f"{source}: audio_file must be an .mp3, .m4a, or .ogg file")
        audio_src = audio_path.resolve()
    else:
        audio_src = None

    voice = raw.get("voice", None)
    if voice is not None and not (isinstance(voice, str) and VOICE_RE.match(voice)):
        voice = None  # optional metadata; never block publishing over it
    if audio_src is None:
        voice = None  # no synthesized audio, so no voice to report

    return {
        "id": item_id,
        "time": time_out,
        "time_dt": dt,
        "kind": kind,
        "title": title.strip(),
        "headlines": [h.strip() for h in headlines],
        "script": script.strip(),
        "audio_src": audio_src,
        "voice": voice,
    }


def public_item(item: dict) -> dict:
    out = {
        "id": item["id"],
        "time": item["time"],
        "kind": item["kind"],
        "title": item["title"],
        "headlines": item["headlines"],
        "script": item["script"],
        "audio_url": item.get("audio_url"),
    }
    if item.get("voice"):
        out["voice"] = item["voice"]
    return out


def load_existing_feed() -> list[dict]:
    if not FEED_PATH.exists():
        return []
    data = load_json(FEED_PATH)
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        fail("feed.json is missing an items array")
    items = []
    for i, raw in enumerate(data["items"]):
        if not isinstance(raw, dict) or not isinstance(raw.get("id"), str):
            fail(f"feed.json items[{i}] is missing id")
        try:
            dt = parse_time(raw.get("time"), f"feed.json items[{i}]")
        except SystemExit:
            raise
        audio_url = raw.get("audio_url")
        if audio_url is not None and not isinstance(audio_url, str):
            audio_url = None
        # Existing items may predate kind/headlines. Keep them if present; do not invent.
        kind = raw.get("kind") if raw.get("kind") in KINDS else "briefing"
        headlines = raw.get("headlines")
        if not (isinstance(headlines, list) and 0 <= len(headlines) <= 3 and all(isinstance(h, str) and h.strip() for h in headlines)):
            headlines = []
        script = raw.get("script") if isinstance(raw.get("script"), str) else ""
        title = raw.get("title") if isinstance(raw.get("title"), str) else raw["id"]
        items.append(
            {
                "id": raw["id"],
                "time": raw["time"].strip(),
                "time_dt": dt,
                "kind": kind,
                "title": title,
                "headlines": [h.strip() for h in headlines] if headlines else headlines,
                "script": script,
                "audio_url": audio_url,
                "voice": raw.get("voice") if isinstance(raw.get("voice"), str) and VOICE_RE.match(raw["voice"]) and audio_url else None,
            }
        )
    return items


def inbox_files() -> list[Path]:
    INBOX.mkdir(parents=True, exist_ok=True)
    files = sorted(p for p in INBOX.glob("*.json") if p.is_file())
    return files


def main() -> None:
    existing = {item["id"]: item for item in load_existing_feed()}
    incoming_files = inbox_files()
    processed: list[str] = []

    AUDIO.mkdir(parents=True, exist_ok=True)

    # Validate every inbox item before copying audio or writing feed.json,
    # so a bad file cannot leave a half-updated tree.
    pending: list[dict] = []
    seen_ids: set[str] = set()
    incoming_kept: list[Path] = []
    terms = privacy.load_terms()
    for path in incoming_files:
        expected_id = path.stem
        raw = load_json(path)
        if isinstance(raw, dict):
            filtered, removed = privacy.filter_item(raw, terms)
            if removed:
                privacy.warn(f"privacy id={filtered.get('id', expected_id)} removed={removed}")
            script = filtered.get("script") if isinstance(filtered.get("script"), str) else ""
            if not script.strip():
                rejected = path.parent / "rejected"
                rejected.mkdir(parents=True, exist_ok=True)
                privacy._atomic_write_json(rejected / path.name, filtered)
                path.unlink(missing_ok=True)
                privacy.warn(f"privacy id={filtered.get('id', expected_id)} dropped=1 (nothing left to publish)")
                continue
            if removed:
                privacy._atomic_write_json(path, filtered)
            raw = filtered
        item = validate_item(raw, path.name, expected_id=expected_id)
        if item["id"] in seen_ids:
            fail(f"{path.name}: duplicate id {item['id']!r} in the inbox")
        seen_ids.add(item["id"])
        pending.append(item)
        incoming_kept.append(path)
    incoming_files = incoming_kept

    for item in pending:
        if item["audio_src"] is not None:
            dest = AUDIO / f"{item['id']}{item['audio_src'].suffix.lower()}"
            shutil.copy2(item["audio_src"], dest)
            item["audio_url"] = f"{PAGES_BASE}/audio/{dest.name}"
        else:
            # If a previous publish had audio for this id and this inbox entry has none, drop it.
            item["audio_url"] = None
        existing[item["id"]] = item
        processed.append(item["id"])

    items = list(existing.values())
    items.sort(key=lambda it: it["time_dt"], reverse=True)
    kept = items[:MAX_ITEMS]
    dropped_ids = {it["id"] for it in items[MAX_ITEMS:]}

    used_audio = set()
    for it in kept:
        url = it.get("audio_url")
        if isinstance(url, str) and url.startswith(f"{PAGES_BASE}/audio/"):
            used_audio.add(url.rsplit("/", 1)[-1])

    pruned_audio: list[str] = []
    if AUDIO.exists():
        for f in AUDIO.iterdir():
            if not f.is_file():
                continue
            if f.name.startswith("."):
                continue
            if f.suffix.lower() not in AUDIO_EXTS:
                continue
            if f.name not in used_audio:
                f.unlink()
                pruned_audio.append(f.name)

    if kept:
        updated = max(it["time_dt"] for it in kept).isoformat()
    else:
        updated = datetime.now().astimezone().isoformat(timespec="seconds")

    feed = {
        "version": 1,
        "updated": updated,
        "items": [public_item(it) for it in kept],
    }
    text = json.dumps(feed, indent=2, ensure_ascii=False) + "\n"
    FEED_PATH.write_text(text, encoding="utf-8")

    result = {
        "processed": processed,
        "kept": [it["id"] for it in kept],
        "dropped": sorted(dropped_ids),
        "pruned_audio": pruned_audio,
        "inbox_files": [p.name for p in incoming_files],
    }
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
