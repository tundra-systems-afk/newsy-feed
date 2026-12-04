# How to publish a Newsy briefing

Live feed (this is what G's Wire should fetch):

https://tundra-systems-afk.github.io/newsy-feed/feed.json

Human-readable page:

https://tundra-systems-afk.github.io/newsy-feed/

The working copy on the box is `/workspace/newsy-feed`. GitHub is already logged in as `tundra-systems-afk`. Do not publish through the website.

## 1. Write an inbox file

Create `/workspace/newsy-feed/inbox/<id>.json`. The file name must match the `id` field. Example for a 7 PM Alaska Time briefing on December 3, 2026 (AKST is UTC-9):

```json
{
  "id": "2026-12-03-1900",
  "time": "2026-12-03T19:00:00-09:00",
  "kind": "briefing",
  "title": "Newsy · 7 PM",
  "headlines": [
    "First headline",
    "Second headline",
    "Third headline"
  ],
  "script": "This is your news update for Thursday, seven p.m. Alaska time. …",
  "audio_file": null
}
```

Required fields:

| Field | Rule |
|---|---|
| `id` | Letters, numbers, dots, underscores, or hyphens. Use `YYYY-MM-DD-HHMM` in America/Anchorage time (`1400` for 2 PM, `1900` for 7 PM). The file must be `inbox/<id>.json`. |
| `time` | ISO 8601 with a timezone offset (`-09:00` in AKST, `-08:00` in AKDT). |
| `kind` | `briefing` or `breaking`. |
| `title` | Non-empty string, e.g. `Newsy · 7 PM`. |
| `headlines` | Array of one to three non-empty strings. After the privacy filter runs, 0 to 3 is accepted. |
| `script` | Full spoken script, plain text, non-empty. |
| `voice` | Optional. Set automatically by TTS (`af_heart` / `bm_george`, alternating); only include it to force a voice. |
| `audio_file` | `null`, or an absolute box path to an existing `.mp3`, `.m4a`, or `.ogg` file. If `null`, `publish.sh` synthesizes a newsreader MP3 from `script` with Kokoro and fills this in. If synthesis fails, the item still publishes with `audio_url` set to `null`. |

Do not put tokens or private names in the file. If you have audio, keep the original file where it is; the script copies it into the repo.

## 2. Run the publisher

```bash
/workspace/newsy-feed/publish.sh
```

Before anything is spoken or published, `privacy.py` drops sentences in `script`, `title`, and `headlines` that match `/workspace/newsy-feed/privacy-terms.txt` (personal finance; see `privacy-terms.example.txt`). Removals are logged to `publish.log` as `WARN privacy id=... removed=N` with no text. If a briefing is empty after that, it is moved to `inbox/rejected/` and is not published. Then, if `audio_file` is `null`, it first synthesizes `audio` from `script` with the Kokoro newsreader voice (logged to `publish.log`). It then validates every `inbox/*.json` file, copies audio to `audio/<id>.<ext>`, sets `audio_url` to the absolute Pages URL (or `null` if there is no audio), rebuilds `feed.json` (newest first, last 20 items, old audio pruned), commits, and pushes. Two runs at once are serialized with `flock`. Running it twice with the same inbox item updates that item in place and will not create duplicates.

On success the script exits 0 and appends a line starting with `OK` to `/workspace/newsy-feed/publish.log`. Inbox files are then moved to `inbox/processed/`.

If anything fails, the script exits non-zero, logs a line starting with `ERROR` to `publish.log`, and leaves the inbox files where they are so you can fix the problem and run it again.

Pages usually updates within a minute. Confirm with:

```bash
curl -sS https://tundra-systems-afk.github.io/newsy-feed/feed.json | python3 -m json.tool | head
```

Do not force-push or rewrite git history.
