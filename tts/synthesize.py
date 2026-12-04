#!/usr/bin/env python3
"""Synthesize a Newsy briefing script to mono MP3 with Kokoro-82M (CPU).

Used by /workspace/newsy-feed/publish.sh when an inbox item has audio_file null.
Can also be run by hand:

  /workspace/newsy-tts/venv/bin/python /workspace/newsy-feed/tts/synthesize.py \\
      --text-file script.txt --output briefing.mp3
  /workspace/newsy-tts/venv/bin/python /workspace/newsy-feed/tts/synthesize.py \\
      --inbox /workspace/newsy-feed/inbox
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import numpy as np
import soundfile as sf
from kokoro_onnx import Kokoro

MODEL_DIR = Path(os.environ.get("NEWSY_TTS_MODEL_DIR", "/workspace/newsy-tts/models"))
MODEL_PATH = Path(os.environ.get("NEWSY_TTS_MODEL", str(MODEL_DIR / "kokoro-v1.0.onnx")))
VOICES_PATH = Path(os.environ.get("NEWSY_TTS_VOICES", str(MODEL_DIR / "voices-v1.0.bin")))
OUT_DIR = Path(os.environ.get("NEWSY_TTS_OUT_DIR", "/workspace/newsy-tts/generated"))
DEFAULT_VOICE = os.environ.get("NEWSY_TTS_VOICE", "af_heart")
DEFAULT_SPEED = float(os.environ.get("NEWSY_TTS_SPEED", "0.93"))
MP3_BITRATE = os.environ.get("NEWSY_TTS_BITRATE", "96k")
MODEL_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1/kokoro-v1.0.onnx"
VOICES_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1/voices-v1.0.bin"

# News-style pacing: a short beat between sentences, a slightly longer one
# between paragraphs / topic changes.
SENTENCE_PAUSE = 0.42
CLAUSE_PAUSE = 0.16
PARAGRAPH_PAUSE = 0.72
START_PAD = 0.28
END_PAD = 0.55

TRANSITION_RE = re.compile(
    r"(?<=[.!?])\s+(?="
    r"(?:Turning to|In politics|Here at home|Meanwhile|Separately|"
    r"In other news|And President|Back home)"
    r")"
)
VOICE_LANG = {
    "a": "en-us",
    "b": "en-gb",
}

_KOKORO: Kokoro | None = None


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def lang_for_voice(voice: str) -> str:
    prefix = voice.strip().split("_", 1)[0]
    # af_heart -> a, bm_george -> b, am_michael -> a
    if prefix[:1] in VOICE_LANG:
        return VOICE_LANG[prefix[:1]]
    return "en-us"


def download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".partial")
    try:
        urllib.request.urlretrieve(url, tmp)
        tmp.replace(dest)
    except Exception:
        if tmp.exists():
            tmp.unlink()
        raise


def ensure_models() -> None:
    if not MODEL_PATH.is_file():
        log(f"TTS downloading model to {MODEL_PATH}")
        download(MODEL_URL, MODEL_PATH)
    if not VOICES_PATH.is_file():
        log(f"TTS downloading voices to {VOICES_PATH}")
        download(VOICES_URL, VOICES_PATH)


def get_engine() -> Kokoro:
    global _KOKORO
    if _KOKORO is None:
        ensure_models()
        os.environ.setdefault("ONNX_PROVIDER", "CPUExecutionProvider")
        _KOKORO = Kokoro(str(MODEL_PATH), str(VOICES_PATH))
    return _KOKORO


def split_paragraphs(script: str) -> list[str]:
    text = script.replace("\r\n", "\n").replace("\r", "\n").strip()
    text = text.replace("\u2018", "'").replace("\u2019", "'")
    text = text.replace("\u201c", '"').replace("\u201d", '"')
    text = text.replace("\u2014", " — ").replace("\u2013", " — ")
    raw_parts = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    if not raw_parts:
        raw_parts = [text]
    paras: list[str] = []
    for part in raw_parts:
        part = re.sub(r"[ \t]*\n[ \t]*", " ", part).strip()
        chunks = [c.strip() for c in TRANSITION_RE.split(part) if c.strip()]
        paras.extend(chunks or [part])
    return paras


def silence(seconds: float, sample_rate: int) -> np.ndarray:
    n = max(0, int(round(seconds * sample_rate)))
    return np.zeros(n, dtype=np.float32)


def synthesize_script(
    script: str,
    voice: str = DEFAULT_VOICE,
    speed: float = DEFAULT_SPEED,
) -> tuple[np.ndarray, int, dict]:
    engine = get_engine()
    voices = set(engine.get_voices())
    if voice not in voices:
        raise SystemExit(f"unknown voice {voice!r}; available include {sorted(voices)[:12]}...")
    lang = lang_for_voice(voice)
    paras = split_paragraphs(script)
    if not paras:
        raise SystemExit("script is empty after cleaning")

    sample_rate = 24000
    chunks: list[np.ndarray] = [silence(START_PAD, sample_rate)]
    t0 = time.perf_counter()
    for i, para in enumerate(paras):
        samples, sr = engine.create(
            para,
            voice=voice,
            speed=speed,
            lang=lang,
            sentence_pause=SENTENCE_PAUSE,
            clause_pause=CLAUSE_PAUSE,
            trim=True,
        )
        sample_rate = int(sr)
        if i == 0 and chunks:
            # Recreate start pad at the real sample rate.
            chunks[0] = silence(START_PAD, sample_rate)
        chunks.append(np.asarray(samples, dtype=np.float32))
        if i < len(paras) - 1:
            chunks.append(silence(PARAGRAPH_PAUSE, sample_rate))
    chunks.append(silence(END_PAD, sample_rate))
    audio = np.concatenate(chunks)
    peak = float(np.max(np.abs(audio))) if audio.size else 0.0
    # Leave a little headroom so the MP3 encoder doesn't clip.
    if peak > 0.95:
        audio = audio * (0.95 / peak)
    meta = {
        "voice": voice,
        "lang": lang,
        "speed": speed,
        "paragraphs": len(paras),
        "sample_rate": sample_rate,
        "duration_s": round(audio.size / sample_rate, 2),
        "synth_s": round(time.perf_counter() - t0, 2),
        "chars": len(script),
    }
    return audio, sample_rate, meta


def write_mp3(audio: np.ndarray, sample_rate: int, dest: Path) -> None:
    dest = dest.resolve()
    dest.parent.mkdir(parents=True, exist_ok=True)
    # Write the temp MP3 on the same filesystem as dest so replace() is atomic.
    tmp_mp3 = dest.with_name(dest.stem + ".partial.mp3")
    try:
        with tempfile.TemporaryDirectory(prefix="newsy-tts-") as td:
            wav = Path(td) / "audio.wav"
            sf.write(wav, audio, sample_rate, subtype="PCM_16")
            cmd = [
                "ffmpeg",
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                str(wav),
                "-ac",
                "1",
                "-ar",
                str(sample_rate),
                "-c:a",
                "libmp3lame",
                "-f",
                "mp3",
                "-b:a",
                MP3_BITRATE,
                str(tmp_mp3),
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True)
            if proc.returncode != 0 or not tmp_mp3.is_file() or tmp_mp3.stat().st_size < 256:
                err = (proc.stderr or proc.stdout or "ffmpeg failed").strip()
                raise RuntimeError(f"ffmpeg could not write mp3: {err}")
        os.replace(tmp_mp3, dest)
    finally:
        if tmp_mp3.exists():
            try:
                tmp_mp3.unlink()
            except OSError:
                pass


def synthesize_to_mp3(
    script: str,
    dest: Path,
    voice: str = DEFAULT_VOICE,
    speed: float = DEFAULT_SPEED,
) -> dict:
    audio, sr, meta = synthesize_script(script, voice=voice, speed=speed)
    write_mp3(audio, sr, dest)
    meta["output"] = str(dest)
    meta["bytes"] = dest.stat().st_size
    return meta


def atomic_write_json(path: Path, data: object) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def needs_tts(raw: object) -> bool:
    if not isinstance(raw, dict):
        return False
    audio_file = raw.get("audio_file", None)
    if audio_file is None or audio_file is False:
        return True
    if isinstance(audio_file, str) and not audio_file.strip():
        return True
    return False


def process_inbox(inbox: Path, voice: str, speed: float) -> int:
    inbox = inbox.resolve()
    files = sorted(p for p in inbox.glob("*.json") if p.is_file())
    failures = 0
    for path in files:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            log(f"WARN TTS skipped {path.name}: invalid JSON ({e})")
            failures += 1
            continue
        if not needs_tts(raw):
            continue
        script = raw.get("script") if isinstance(raw, dict) else None
        item_id = raw.get("id") if isinstance(raw, dict) else None
        if not isinstance(script, str) or not script.strip():
            log(f"WARN TTS skipped {path.name}: script is empty")
            failures += 1
            continue
        if not isinstance(item_id, str) or not item_id.strip():
            item_id = path.stem
        out = OUT_DIR / f"{item_id}.mp3"
        try:
            meta = synthesize_to_mp3(script.strip(), out, voice=voice, speed=speed)
            raw["audio_file"] = str(out)
            atomic_write_json(path, raw)
            log(
                "OK TTS id={id} voice={voice} duration={dur}s "
                "synth={synth}s chars={chars} paras={paras} file={out}".format(
                    id=item_id,
                    voice=meta["voice"],
                    dur=meta["duration_s"],
                    synth=meta["synth_s"],
                    chars=meta["chars"],
                    paras=meta["paragraphs"],
                    out=out,
                )
            )
        except Exception as e:
            log(f"WARN TTS failed for {path.name}: {e}")
            failures += 1
            if out.exists() and out.stat().st_size < 256:
                try:
                    out.unlink()
                except OSError:
                    pass
    return failures


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Synthesize Newsy briefing audio with Kokoro")
    p.add_argument("--inbox", type=Path, help="Process inbox/*.json items with audio_file null")
    p.add_argument("--text", help="Script text to synthesize")
    p.add_argument("--text-file", type=Path, help="Read script from this file")
    p.add_argument("--output", type=Path, help="Destination .mp3 path")
    p.add_argument("--voice", default=DEFAULT_VOICE)
    p.add_argument("--speed", type=float, default=DEFAULT_SPEED)
    return p.parse_args()


def main() -> int:
    args = parse_args()
    if args.inbox:
        process_inbox(args.inbox, voice=args.voice, speed=args.speed)
        # Inbox mode always exits 0 from the caller's point of view when invoked
        # by publish.sh; warnings are logged and items without audio still publish.
        return 0
    script = args.text
    if args.text_file:
        script = args.text_file.read_text(encoding="utf-8")
    if not script or not script.strip():
        log("ERROR no script text provided")
        return 2
    if not args.output:
        log("ERROR --output is required when synthesizing a single script")
        return 2
    meta = synthesize_to_mp3(script.strip(), args.output, voice=args.voice, speed=args.speed)
    print(json.dumps(meta, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as e:
        log(f"WARN TTS crashed: {e}")
        raise SystemExit(1)
