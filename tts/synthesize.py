#!/usr/bin/env python3
"""Synthesize a Newsy briefing script to mono MP3 with Kokoro-82M (CPU).

Pipeline: script -> normalize.py (speakable text + phoneme markers) -> espeak
phonemes with lexicon overrides -> Kokoro (is_phonemes=True) -> de-ess, loudnorm to -16 LUFS, soxr resample to 44.1 kHz, 128 kbps mono MPEG-1 MP3.

Used by /workspace/newsy-feed/publish.sh when an inbox item has audio_file null.
Voices alternate between af_heart and bm_george on successive items; the voice used
is written back to the inbox item ("voice") and ends up in feed.json.

Manual use:
  synthesize.py --text-file script.txt --output out.mp3 [--voice bm_george]
  synthesize.py --text "..." --show        # print normalized text + phonemes only
  synthesize.py --inbox /workspace/newsy-feed/inbox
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

sys.path.insert(0, str(Path(__file__).resolve().parent))
from normalize import PH_CLOSE, PH_OPEN, normalize  # noqa: E402

MODEL_DIR = Path(os.environ.get("NEWSY_TTS_MODEL_DIR", "/workspace/newsy-tts/models"))
MODEL_PATH = Path(os.environ.get("NEWSY_TTS_MODEL", str(MODEL_DIR / "kokoro-v1.0.onnx")))
VOICES_PATH = Path(os.environ.get("NEWSY_TTS_VOICES", str(MODEL_DIR / "voices-v1.0.bin")))
OUT_DIR = Path(os.environ.get("NEWSY_TTS_OUT_DIR", "/workspace/newsy-tts/generated"))
STATE_PATH = Path(os.environ.get("NEWSY_TTS_STATE", "/workspace/newsy-tts/voice-state.json"))
VOICE_ROTATION = [v for v in os.environ.get("NEWSY_TTS_ROTATION", "af_heart,bm_george").split(",") if v]
DEFAULT_VOICE = VOICE_ROTATION[0]
DEFAULT_SPEED = float(os.environ.get("NEWSY_TTS_SPEED", "0.98"))
VOICE_SPEED = {"af_heart": 0.98, "bm_george": 0.98}
MP3_BITRATE = os.environ.get("NEWSY_TTS_BITRATE", "128k")
OUTPUT_RATE = int(os.environ.get("NEWSY_TTS_RATE", "44100"))
MODEL_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1/kokoro-v1.0.onnx"
VOICES_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1/voices-v1.0.bin"

# Pacing. Kokoro tops a pause up to these lengths (sentence/clause marks) only where
# the model's own gap is shorter, so these are floors, not additions.
# 0.98 keeps a measured news pace without the slow 0.93 drag. Short commas, a
# natural beat after sentences, and a longer gap between stories (paragraphs).
SENTENCE_PAUSE = 0.28
CLAUSE_PAUSE = 0.07
PARAGRAPH_PAUSE = 0.55
START_PAD = 0.20
END_PAD = 0.40
CROSSFADE_S = 0.025
# Render a whole paragraph in one pass when it fits; 510 is the model limit.
GROUP_MAX_PHONEMES = 480

# Post: gentle de-esser in the 5–9 kHz band, loudness to about -16 LUFS with a
# true-peak ceiling, then soxr resample to 44.1 kHz and 128 kbps mono MPEG-1 MP3
# (24 kHz / 160k was MPEG-2 and many Android players reject it).
TARGET_LUFS = float(os.environ.get("NEWSY_TTS_LUFS", "-16"))
TRUE_PEAK_DB = -1.5
DEESS_INTENSITY = 0.40
DEESS_MAX = 0.45
DEESS_FREQ = 0.55  # ~6.6 kHz at 24 kHz (Nyquist 12 kHz)

TRANSITION_RE = re.compile(
    r"(?<=[.!?])\s+(?="
    r"(?:Turning to|In politics|Here at home|Meanwhile|Separately|"
    r"In other news|And President|Back home|Elsewhere|In sports|In the markets)"
    r")"
)

_KOKORO: Kokoro | None = None


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def lang_for_voice(voice: str) -> str:
    return "en-gb" if voice.strip().startswith("b") else "en-us"


# ------------------------------------------------------------------ models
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


# ------------------------------------------------------------------ phonemes
def to_british(ipa: str) -> str:
    """Convert en-US style IPA (lexicon, letter names) to the en-GB espeak set."""
    return ipa.replace("oʊ", "əʊ").replace("ɚ", "ə").replace("ɑːɹ", "ɑː").replace("ˌɑːt", "ˌɔt")


def clean_phonemes(ph: str, engine: Kokoro) -> str:
    ph = engine.tokenizer.known(ph)
    # A "." glued between phonemes ("pˈiː.ˈɛm") comes from dotted abbreviations and makes
    # Kokoro insert a sentence-length pause mid-word. Only keep sentence punctuation that
    # is followed by a space or the end.
    ph = re.sub(r"[.!?](?=[^\s.!?,;:\"”)])", "", ph)
    ph = re.sub(r"\s+", " ", ph).strip()
    return ph


def phonemize(text: str, lang: str, engine: Kokoro) -> str:
    """Normalized text (may contain phoneme markers) -> one phoneme string."""
    parts = re.split(f"({PH_OPEN}[^{PH_CLOSE}]*{PH_CLOSE})", text)
    out = ""
    for part in parts:
        if not part or not part.strip():
            if part:
                out += " "
            continue
        if part.startswith(PH_OPEN):
            ipa = part[1:-1]
            if lang == "en-gb":
                ipa = to_british(ipa)
            out += " " + ipa
            continue
        seg = part.strip()
        if re.fullmatch(r"[.,;:!?]+", seg):
            out += seg  # punctuation attaches to the preceding word
            continue
        ph = engine.tokenizer.phonemize(seg, lang)
        lead = " " if not re.match(r"[.,;:!?]", seg) else ""
        out += lead + ph
        if part[-1:].isspace():
            out += " "
    return clean_phonemes(out, engine)


def split_sentences(ph: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", ph) if s.strip()]


def group_sentences(sentences: list[str], limit: int = GROUP_MAX_PHONEMES) -> list[str]:
    groups: list[str] = []
    cur = ""
    for s in sentences:
        if cur and len(cur) + 1 + len(s) > limit:
            groups.append(cur)
            cur = s
        else:
            cur = (cur + " " + s).strip()
    if cur:
        groups.append(cur)
    return groups


def silence(seconds: float, sample_rate: int) -> np.ndarray:
    return np.zeros(max(0, int(round(seconds * sample_rate))), dtype=np.float32)


def crossfade(a: np.ndarray, b: np.ndarray, sample_rate: int, seconds: float = CROSSFADE_S) -> np.ndarray:
    """Join two takes with a short overlap so a mid-paragraph split is not a click."""
    n = int(round(seconds * sample_rate))
    if n <= 0 or a.size < n or b.size < n:
        return np.concatenate([a, b])
    fade_out = np.linspace(1.0, 0.0, n, dtype=np.float32)
    fade_in = np.linspace(0.0, 1.0, n, dtype=np.float32)
    mixed = a[-n:] * fade_out + b[:n] * fade_in
    return np.concatenate([a[:-n], mixed, b[n:]])


def speakable_paragraphs(script: str) -> list[str]:
    normalized = normalize(script)
    paras: list[str] = []
    for part in normalized.split("\n\n"):
        part = part.strip()
        if not part:
            continue
        chunks = [c.strip() for c in TRANSITION_RE.split(part) if c.strip()]
        paras.extend(chunks or [part])
    return paras


def show(script: str, voice: str) -> str:
    engine = get_engine()
    lang = lang_for_voice(voice)
    lines = []
    for p in speakable_paragraphs(script):
        lines.append("TEXT: " + p.replace(PH_OPEN, "⟦").replace(PH_CLOSE, "⟧"))
        lines.append("PHON: " + phonemize(p, lang, engine))
        lines.append("")
    return "\n".join(lines)


# ------------------------------------------------------------------ synthesis
def synthesize_script(
    script: str,
    voice: str = DEFAULT_VOICE,
    speed: float | None = None,
) -> tuple[np.ndarray, int, dict]:
    engine = get_engine()
    if voice not in set(engine.get_voices()):
        raise SystemExit(f"unknown voice {voice!r}")
    speed = speed if speed is not None else VOICE_SPEED.get(voice, DEFAULT_SPEED)
    lang = lang_for_voice(voice)
    paras = speakable_paragraphs(script)
    if not paras:
        raise SystemExit("script is empty after cleaning")

    sample_rate = 24000
    t0 = time.perf_counter()
    n_groups = 0
    paragraph_audio: list[np.ndarray] = []
    for para in paras:
        groups = group_sentences(split_sentences(phonemize(para, lang, engine)))
        take: np.ndarray | None = None
        for group in groups:
            samples, sr = engine.create(
                group,
                voice=voice,
                speed=speed,
                lang=lang,
                is_phonemes=True,
                sentence_pause=SENTENCE_PAUSE,
                clause_pause=CLAUSE_PAUSE,
                trim=True,
            )
            sample_rate = int(sr)
            n_groups += 1
            piece = np.asarray(samples, dtype=np.float32)
            take = piece if take is None else crossfade(take, piece, sample_rate)
        if take is not None:
            paragraph_audio.append(take)
    parts: list[np.ndarray] = [silence(START_PAD, sample_rate)]
    for i, take in enumerate(paragraph_audio):
        parts.append(take)
        if i < len(paragraph_audio) - 1:
            parts.append(silence(PARAGRAPH_PAUSE, sample_rate))
    parts.append(silence(END_PAD, sample_rate))
    audio = np.concatenate(parts)
    # Leave headroom for the MP3 encoder and limiter; no hard peak boost here.
    peak = float(np.max(np.abs(audio))) if audio.size else 0.0
    if peak > 0.95:
        audio = audio * (0.95 / peak)
    meta = {
        "voice": voice,
        "lang": lang,
        "speed": speed,
        "paragraphs": len(paras),
        "groups": n_groups,
        "sample_rate": sample_rate,
        "duration_s": round(audio.size / sample_rate, 2),
        "synth_s": round(time.perf_counter() - t0, 2),
        "chars": len(script),
    }
    return audio, sample_rate, meta


def _loudnorm_measure(wav: Path) -> dict | None:
    """First pass of EBU R128 loudnorm; returns the measured values or None."""
    proc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-i", str(wav),
         "-af", f"loudnorm=I={TARGET_LUFS}:TP={TRUE_PEAK_DB}:LRA=11:print_format=json",
         "-f", "null", "-"],
        capture_output=True, text=True,
    )
    matches = list(re.finditer(r"\{[^{}]+\}", proc.stderr or ""))
    if not matches:
        return None
    try:
        return json.loads(matches[-1].group(0))
    except json.JSONDecodeError:
        return None


def _post_filter(wav: Path) -> str:
    """De-esser and loudness at 24 kHz, then soxr resample to OUTPUT_RATE."""
    deess = f"highpass=f=70,deesser=i={DEESS_INTENSITY}:m={DEESS_MAX}:f={DEESS_FREQ}"
    # alimiter limit is linear: 10**(-1.5/20) ≈ 0.841
    limit = f"alimiter=limit=0.84:attack=5:release=50:level=0:latency=1"
    measured = _loudnorm_measure(wav)
    if measured and "input_i" in measured:
        ln = (
            f"loudnorm=I={TARGET_LUFS}:TP={TRUE_PEAK_DB}:LRA=11:"
            f"measured_I={measured['input_i']}:"
            f"measured_LRA={measured['input_lra']}:"
            f"measured_TP={measured['input_tp']}:"
            f"measured_thresh={measured['input_thresh']}:"
            f"offset={measured.get('target_offset', 0)}:linear=true"
        )
    else:
        ln = f"loudnorm=I={TARGET_LUFS}:TP={TRUE_PEAK_DB}:LRA=11"
    resample = f"aresample={OUTPUT_RATE}:resampler=soxr:precision=28"
    return f"{deess},{ln},{limit},{resample}"


def write_mp3(audio: np.ndarray, sample_rate: int, dest: Path) -> None:
    dest = dest.resolve()
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_mp3 = dest.with_name(dest.stem + ".partial.mp3")
    try:
        with tempfile.TemporaryDirectory(prefix="newsy-tts-") as td:
            wav = Path(td) / "audio.wav"
            sf.write(wav, audio, sample_rate, subtype="PCM_16")
            flt = _post_filter(wav)
            cmd = [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(wav),
                "-af", flt,
                "-ac", "1",
                "-ar", str(OUTPUT_RATE),  # MPEG-1: 44.1 kHz, after soxr in the filter graph
                "-c:a", "libmp3lame",
                "-f", "mp3",
                "-b:a", MP3_BITRATE,
                "-compression_level", "2",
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


def synthesize_to_mp3(script: str, dest: Path, voice: str = DEFAULT_VOICE, speed: float | None = None) -> dict:
    audio, sr, meta = synthesize_script(script, voice=voice, speed=speed)
    write_mp3(audio, sr, dest)
    meta["output"] = str(dest)
    meta["bytes"] = dest.stat().st_size
    return meta


# ------------------------------------------------------------------ voice rotation
def load_state() -> dict:
    try:
        data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("assigned"), dict):
            return data
    except Exception:
        pass
    return {"assigned": {}}


def save_state(state: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_PATH.with_name(STATE_PATH.name + ".tmp")
    tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, STATE_PATH)


def _ts(value: str) -> float:
    from datetime import datetime
    try:
        return datetime.fromisoformat(value).timestamp()
    except (ValueError, TypeError):
        return float("-inf")


def assign_voice(item_id: str, item_time: str | None, requested: str | None) -> str:
    """Explicit voice wins; a known id keeps its voice (re-publishing is stable);
    otherwise take the next voice in the rotation after the previous item in time."""
    state = load_state()
    assigned = state["assigned"]
    if isinstance(requested, str) and requested.strip():
        voice = requested.strip()
    elif item_id in assigned and assigned[item_id].get("voice") in VOICE_ROTATION:
        voice = assigned[item_id]["voice"]
    else:
        cutoff = _ts(item_time) if item_time else float("inf")
        earlier = [(_ts(v.get("time") or ""), k, v["voice"]) for k, v in assigned.items()
                   if k != item_id and v.get("voice") in VOICE_ROTATION and _ts(v.get("time") or "") <= cutoff]
        earlier.sort()
        if earlier:
            prev = earlier[-1][2]
            voice = VOICE_ROTATION[(VOICE_ROTATION.index(prev) + 1) % len(VOICE_ROTATION)]
        else:
            voice = VOICE_ROTATION[0]
    assigned[item_id] = {"voice": voice, "time": item_time or ""}
    save_state(state)
    return voice


# ------------------------------------------------------------------ inbox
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
    return isinstance(audio_file, str) and not audio_file.strip()


def process_inbox(inbox: Path, speed: float | None) -> int:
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
        if not isinstance(raw, dict):
            continue
        item_id = raw.get("id") if isinstance(raw.get("id"), str) and raw.get("id").strip() else path.stem
        script = raw.get("script")
        # Record the voice for every item (even ones with their own audio_file is skipped).
        if not needs_tts(raw):
            continue
        if not isinstance(script, str) or not script.strip():
            log(f"WARN TTS skipped {path.name}: script is empty")
            failures += 1
            continue
        out = OUT_DIR / f"{item_id}.mp3"
        try:
            voice = assign_voice(item_id, raw.get("time") if isinstance(raw.get("time"), str) else None, raw.get("voice"))
            meta = synthesize_to_mp3(script.strip(), out, voice=voice, speed=speed)
            raw["audio_file"] = str(out)
            raw["voice"] = voice
            atomic_write_json(path, raw)
            log("OK TTS id={id} voice={voice} duration={dur}s synth={synth}s chars={chars} "
                "paras={paras} groups={groups} file={out}".format(
                    id=item_id, voice=voice, dur=meta["duration_s"], synth=meta["synth_s"],
                    chars=meta["chars"], paras=meta["paragraphs"], groups=meta["groups"], out=out))
        except BaseException as e:  # never let TTS block publishing
            if isinstance(e, KeyboardInterrupt):
                raise
            log(f"WARN TTS failed for {path.name}: {type(e).__name__}: {e}")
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
    p.add_argument("--speed", type=float, default=None)
    p.add_argument("--show", action="store_true", help="Print normalized text and phonemes, no audio")
    return p.parse_args()


def main() -> int:
    args = parse_args()
    if args.inbox:
        process_inbox(args.inbox, speed=args.speed)
        return 0
    script = args.text
    if args.text_file:
        script = args.text_file.read_text(encoding="utf-8")
    if not script or not script.strip():
        log("ERROR no script text provided")
        return 2
    if args.show:
        print(show(script, args.voice))
        return 0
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
