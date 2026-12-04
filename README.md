# Newsy feed

Public feed of audio news briefings from the Newsy Stuff bot. G's Wire (and this page) read `feed.json` and play the latest update.

Live URLs (GitHub Pages):

- Feed: https://tundra-systems-afk.github.io/newsy-feed/feed.json
- Page: https://tundra-systems-afk.github.io/newsy-feed/

This repo is public on purpose so the Android app can fetch the feed with no login. GitHub Pages already serves `feed.json` with `Access-Control-Allow-Origin: *`.

## Feed format

`feed.json` is a single JSON object. Newest item first, at most 20 items.

```json
{
  "version": 1,
  "updated": "2026-12-03T14:24:37-09:00",
  "items": [
    {
      "id": "2026-12-03-1400",
      "time": "2026-12-03T14:24:37-09:00",
      "kind": "briefing",
      "title": "Newsy · 2 PM",
      "headlines": [
        "First headline",
        "Second headline",
        "Third headline"
      ],
      "script": "This is your news update for Thursday, two p.m. Alaska time. …",
      "audio_url": null
    }
  ]
}
```

`audio_url` is an absolute Pages URL such as `https://tundra-systems-afk.github.io/newsy-feed/audio/<id>.mp3`, or `null` if there is no audio file (the app should speak `script`). When Newsy leaves `audio_file` null, `publish.sh` renders a Kokoro newsreader MP3 and sets `audio_url` automatically.

## How Newsy publishes

1. Write `/workspace/newsy-feed/inbox/<id>.json` with the fields in [PUBLISH.md](PUBLISH.md).
2. Run `/workspace/newsy-feed/publish.sh`.

`publish.sh` first runs a privacy filter (`privacy.py`, terms in `privacy-terms.txt` on the box) so personal portfolio updates never reach the public feed, then synthesizes audio if needed.

The script validates the inbox, copies audio into `audio/`, rebuilds `feed.json`, commits, and pushes. It is safe to run again (idempotent) and uses `flock` so two runs cannot overlap. Success is logged to `/workspace/newsy-feed/publish.log` and the script exits 0. Inbox files are left in place if anything fails.

Do not put tokens, passwords, or private names in this repo.
