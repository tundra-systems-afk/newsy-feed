# Newsy newsreader TTS

`publish.sh` calls `synthesize.py` whenever an inbox item has `audio_file` set to `null`. Pipeline:

1. `normalize.py` rewrites the written script into speakable text using broadcast conventions (AP/NPR/BBC): times (`7:00 PM AKST` -> "seven p m Alaska Standard Time", read as a smooth "pee em", never "P...M"), money (`$4.3B` -> "four point three billion dollars"), percentages (`-1.8%`), decimals, ordinals, years, dates, ranges (`51-49` -> "fifty-one to forty-nine"), units, state abbreviations, titles (`Dr.`, `Sen.`, `St.`), dotted initialisms (`U.S.`), all-caps acronyms (letters, or words like NATO), tickers, Roman numerals, symbols, dashes, quotes and parentheses.
2. `lexicon.json` holds pronunciations for names and places (Anchorage, Murkowski, Dunleavy, Nvidia, Nebius, CoreWeave, Kyiv...). Add a word under `phonemes` (IPA, en-US style; converted for the British voice) and it takes effect on the next publish. `acronym_words` are read as words, `acronym_letters` are always spelled.
3. Text is phonemized with espeak, lexicon words are spliced in as phonemes, and any stray `.` inside a word is removed (a dot between phonemes made Kokoro insert a sentence pause mid-word).
4. Kokoro-82M (CPU) renders a whole paragraph in one pass when it fits (up to 480 phonemes), with a short beat after commas, a natural pause after sentences, and a longer gap between stories. ffmpeg then applies a gentle de-esser (5–9 kHz), loudness-normalizes to about −16 LUFS with a true-peak limiter, resamples to 44.1 kHz with soxr (precision 28), and writes a 128 kbps mono MPEG-1 MP3 (widely playable on phones).

Voices alternate between `af_heart` and `bm_george` on successive items. The assignment is persisted in `/workspace/newsy-tts/voice-state.json`, written back to the inbox item as `voice`, and published as an optional `voice` field in `feed.json`. An item may set `voice` itself to override. Re-publishing an item keeps its voice.

Debug: `synthesize.py --show --text "..."` prints the normalized text and phonemes without audio. `NEWSY_TTS_ROTATION=af_heart` disables alternation.

The Python environment and models live outside this repo, in `/workspace/newsy-tts/` (venv, `models/kokoro-v1.0.onnx`, `models/voices-v1.0.bin`, plus a local faster-whisper `small` for ASR checks in `asr_check.py`). If they are missing, `synthesize.py` downloads the models; recreate the venv with `python3 -m venv /workspace/newsy-tts/venv && /workspace/newsy-tts/venv/bin/pip install -U kokoro-onnx soundfile num2words faster-whisper`. espeak-ng must be installed (`apt install espeak-ng`). Synthesis failures are logged as `WARN` and the briefing still publishes without `audio_url`.
