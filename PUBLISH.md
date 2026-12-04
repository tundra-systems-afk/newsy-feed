# How to publish a Newsy briefing

The live feed is:

https://tundra-systems-afk.github.io/newsy-feed/feed.json

The human-readable page is:

https://tundra-systems-afk.github.io/newsy-feed/

This repo lives on the box at `/workspace/newsy-feed`. GitHub is already logged in as `tundra-systems-afk`. Publish by committing and pushing; do not use the website.

## 1. Open the repo

```bash
cd /workspace/newsy-feed
git pull origin main
```

## 2. Add the new item at the top of `items`

Edit `feed.json`. Required fields for each item: `id`, `title`, `time`, `script`. `audio_url` is optional (`null` if there is no audio file).

Example for a 7 PM Alaska Time briefing on December 3, 2026 (AKST is UTC-9):

```json
{
  "version": 1,
  "updated": "2026-12-03T19:00:00-09:00",
  "items": [
    {
      "id": "2026-12-03-1900",
      "title": "Newsy · 7 PM",
      "time": "2026-12-03T19:00:00-09:00",
      "script": "This is your news update for Thursday, seven p.m. Alaska time. …",
      "audio_url": null
    }
  ]
}
```

Rules:

- Newest item first.
- `id` is `YYYY-MM-DD-HHMM` in America/Anchorage time. Afternoon briefings use `1400`, evening briefings use `1900`, or the actual time if it differs.
- `title` is `Newsy · <time>`, like `Newsy · 2 PM` or `Newsy · 7 PM`.
- `time` and `updated` are ISO 8601 with the current Alaska offset (`-09:00` in standard time, `-08:00` in daylight time).
- `script` is the full spoken script, the text Newsy would read aloud.
- Keep at most 20 items. Drop the oldest from the bottom.
- Valid JSON only (commas, quotes, and escaped newlines). A quick check: `python3 -m json.tool feed.json >/dev/null`

If you have an audio file, copy it to `audio/<id>.mp3` and set `audio_url` to:

`https://tundra-systems-afk.github.io/newsy-feed/audio/<id>.mp3`

## 3. Commit and push

```bash
cd /workspace/newsy-feed
git add feed.json
# also: git add audio/<id>.mp3   if you added audio
git commit -m "Add Newsy briefing YYYY-MM-DD HH:MM AKST"
git push origin main
```

## 4. Confirm it is live

Wait about a minute, then:

```bash
curl -sS https://tundra-systems-afk.github.io/newsy-feed/feed.json | python3 -m json.tool | head
```

The new `id` should be the first item. If it is still the previous briefing, wait another minute and try again. GitHub Pages does not need a separate deploy step after the push.

If `git pull` or `git push` fails, do not force-push and do not rewrite history. Leave the repo as it is and report the error.
