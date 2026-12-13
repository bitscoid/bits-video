# bits-video

Turn one `bits-narasi` episode into a finished MP4. The script is written and voiced;
this skill does the production stage: it measures the real timing from the WAV, plans
a shot list, renders, mixes music, and proves the output matches the audio.

Standalone. It does not import `bits-motion`, `bits-hyperframes`, or `bits-bang-motion`.
The episode folder is the only contract.

## What it needs

| Tool | Why | Auto-installed |
|---|---|---|
| Python 3.9+ | runs the scripts | — |
| ffmpeg + ffprobe | encode, mux, measure | yes, via the platform package manager |
| Pillow, numpy | the `procedural` renderer | yes, into `.venv` |
| faster-whisper + a model | word-level subtitle timing | yes, model downloads once |
| playwright + Chromium | the `html` renderer | yes, `playwright install chromium` |

Run once per machine:

```bash
python scripts/setup.py
```

It reports every component as `ok` or `MISSING` and installs what it can. Nothing is
written outside the skill's `.venv` and the platform cache directory. To verify
portability, clone the repo into any directory and run the same command; a fresh clone
with no `.venv` installs everything and prints `READY`.

## Input

```
<format>/<category>/<title>/ep01/narrator-script.txt
<format>/<category>/<title>/ep01/tts/ep01.wav
```

Exactly the folder `bits-narasi` writes. The path is how the skill knows the format
and category, so do not rename the folders.

## Use

```bash
python scripts/cues.py  <episode>            # word-level timing -> cues.json
python scripts/plan.py  <episode>            # cuts on real pauses -> storyboard.json
python scripts/render.py <episode> --plan     # timeline check, renders nothing
python scripts/render.py <episode> --stills 2,8,15 --draft   # PNGs to look at
python scripts/render.py <episode>            # -> video/ep01.mp4
python scripts/music.py <episode> --source auto              # -> video/ep01-mixed.wav
```

One episode is one file. The duration is the WAV's duration, never a fixed target.

## What is verified before delivery

- Video duration equals the WAV duration within 0.3 s.
- No caption starts before its words are spoken.
- Every shot is between 2.3 s and 7.5 s, cut on a pause of at least 0.28 s.
- Audio is present and mastered near -14 LUFS.

`scripts/selftest.py` locks the tables and the portability rules; CI runs it.

## Layout

```
scripts/
  runtime.py          venv bootstrap, ffmpeg discovery, WAV decode
  setup.py            readiness check and repair
  cues.py             ASR word timing -> cues.json
  plan.py             shot list -> storyboard.json
  render.py           adapter dispatch, verification
  html_renderer.py    headless-browser adapter
  templates/stage.html  the CSS/JS timeline the browser adapter drives
  music.py            local synth bed, CC0 fetch, ducking mix
  selftest.py         table, doc, and portability assertions
references/
  style-guide.md      category -> palette and motion
  shot-recipes.md     per-format shot patterns
  renderers.md        the two adapters and when each is used
```

## License

MIT. See `LICENSE`.
