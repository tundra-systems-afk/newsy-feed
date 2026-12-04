# Newsy feed

Public feed of audio news briefings from the Newsy Stuff bot. G's Wire (and this page) read `feed.json` and play the latest update.

Live URLs (GitHub Pages):

- Feed: https://tundra-systems-afk.github.io/newsy-feed/feed.json
- Page: https://tundra-systems-afk.github.io/newsy-feed/

This repo is public on purpose. The Android app fetches the feed with no login.

## Feed format

`feed.json` is a single JSON object:

```json
{
  "version": 1,
  "updated": "2026-12-03T14:24:37-09:00",
  "items": [
    {
      "id": "2026-12-03-1400",
      "title": "Newsy · 2 PM",
      "time": "2026-12-03T14:24:37-09:00",
      "script": "This is your news update for Thursday, two p.m. Alaska time. …",
      "audio_url": null
    }
  ]
}
```

| Field | Required | Meaning |
|---|---|---|
| `version` | yes | Schema version. Keep `1`. |
| `updated` | yes | ISO 8601 timestamp of the latest change, America/Anchorage offset (`-09:00` AKST or `-08:00` AKDT). |
| `items` | yes | Newest first. Keep the most recent 20. |
| `items[].id` | yes | Stable unique id, `YYYY-MM-DD-HHMM` in Alaska time (use `1400` for 2 PM, `1900` for 7 PM). |
| `items[].title` | yes | Short label shown in the app, e.g. `Newsy · 2 PM`. |
| `items[].time` | yes | ISO 8601 time the briefing was published, with Alaska offset. |
| `items[].script` | yes | Full spoken script. This is what the phone reads aloud when there is no audio file. |
| `items[].audio_url` | no | Absolute HTTPS URL of an mp3 (or other playable audio). Omit or use `null` to have the app/page speak `script` instead. |

To attach audio later, commit the file under `audio/` (e.g. `audio/2026-12-03-1400.mp3`) and set `audio_url` to `https://tundra-systems-afk.github.io/newsy-feed/audio/2026-12-03-1400.mp3`.

## Publish a briefing

Work from `/workspace/newsy-feed` on the box. Exact steps are in [PUBLISH.md](PUBLISH.md). Short version:

1. Prepend a new object to `items` (and delete anything past the 20th).
2. Set `updated` to the same timestamp as the new item's `time`.
3. `git add feed.json` (and any audio file), then commit and `git push origin main`.
4. Pages usually updates within a minute. Confirm with: `curl -sI https://tundra-systems-afk.github.io/newsy-feed/feed.json`

Do not put tokens, passwords, or private names in this repo. It is public.
