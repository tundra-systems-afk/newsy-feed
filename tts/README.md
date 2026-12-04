# Newsy newsreader TTS

`publish.sh` calls `synthesize.py` whenever an inbox item has `audio_file` set to `null`. The script is read aloud with [Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M) on CPU, then written as a 96 kbps mono MP3. The default voice is `af_heart`, a polished American newsreader with the highest Kokoro quality grade. Speed is 0.93, with short pauses between sentences and a slightly longer beat at topic changes.

To try a different voice, set `NEWSY_TTS_VOICE` before running `publish.sh`. Useful options, with sample clips in `/workspace/attachments/`:

- `af_heart` (default) — American female, most natural
- `bf_emma` — British female, BBC-like
- `am_michael` — American male, Reuters-like
- `bm_george` — British male

The Python environment and model files live outside this repo, in `/workspace/newsy-tts/` (venv + `models/kokoro-v1.0.onnx` + `models/voices-v1.0.bin`). If they are missing, `synthesize.py` will try to download the models; the venv has to be recreated by hand (`python3 -m venv /workspace/newsy-tts/venv && /workspace/newsy-tts/venv/bin/pip install -U kokoro-onnx soundfile`). Synthesis failures are logged as `WARN` and the briefing still publishes without `audio_url`.
