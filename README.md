# bits-video

Turn one `bits-narasi` episode into a finished MP4. The script is already written
and voiced; this skill measures the real timing, renders the piece the agent
authored for that episode, mixes music, and proves the output matches the audio.

**No visual library.** There is no motif file, palette table, shot recipe, HTML
template, or example episode in this repository. The agent writes the direction,
scene code, camera, typography, and assets for each episode. The skill ships the
timing tools, render drivers, approval gate, and checks.

## Install

Requirements: Python 3.10+ and an agent that reads `SKILL.md` (OpenCode, Claude Code, or any runtime that supports the `SKILL.md` skill format). `bits-narasi` is the partner skill that writes the episode folder this one consumes.

Install with the skills CLI:

```sh
npx skills add bitscoid/bits-narasi
npx skills add bitscoid/bits-video
```

Or clone and place the folder where your agent loads skills from:

```sh
git clone https://github.com/bitscoid/bits-video.git bits-video
```

| Agent | Skills directory |
|---|---|
| OpenCode (global) | `~/.config/opencode/skills/bits-video` |
| OpenCode (project) | `<project>/.opencode/skills/bits-video` |
| Claude Code | `~/.claude/skills/bits-video` |
| generic `SKILL.md` runtimes | `~/.agents/skills/bits-video` |

Only the directory name matters: a folder containing `SKILL.md` is one skill, and the folder name is the skill ID. Install a copy, not a clone inside the skills directory (see [`CONTRIBUTING.md`](CONTRIBUTING.md)). Nothing needs installing by hand: run the setup check below once per machine.

## What it needs

| Tool | Why | Installed by |
|---|---|---|
| Python 3.10+ | runs the scripts | — |
| ffmpeg + ffprobe | encode, mux, measure | `setup.py` tries the platform package manager |
| Pillow, numpy | `procedural` engine, contact sheet | `setup.py` into `.venv` |
| faster-whisper + a model | word-level subtitle timing | `setup.py`, model downloads once |
| playwright + Chromium | `seek` engine | `setup.py` / `playwright install chromium` |
| node + npm/npx | `remotion` and `command` engines | the operator |

```bash
python scripts/setup.py
```

It reports every component as `ok` or `MISSING`. Nothing is written outside the
skill's `.venv` and the platform cache directory.

## Input

```
<format>/<category>/<title>/ep01/narrator-script.txt
<format>/<category>/<title>/ep01/meta.json
<format>/<category>/<title>/ep01/tts/ep01.wav
```

Exactly the folder `bits-narasi` writes. The path carries the format and category;
`meta.json` carries the mode, aspect, and ceiling it resolved; the WAV carries the
duration. The frame shape is decided by `meta.json`; `--plan` refuses to run
without it.

## Use

```bash
python scripts/cues.py    <episode> --lang id        # -> cues.json (cues + word timings)
# agent writes video/direction.json and edits video/beats.json
python scripts/beats.py   <episode>                  # skeleton cut list
python scripts/pipeline.py <episode> --plan          # validate, render nothing
python scripts/pipeline.py <episode> --stills 2,120,330 --draft
python scripts/pipeline.py <episode> --range 20 30 --draft --out proof.mp4
python scripts/check.py   <episode> --video proof.mp4 --offset 20 --sheet
# user approves; agent writes video/approval.json
python scripts/music.py   <episode> --source auto    # -> video/<ep>.wav
python scripts/pipeline.py <episode> --out episode/video/ep01.mp4
python scripts/check.py   <episode> --determinism --sheet
```

One episode is one file. The duration is the WAV's duration, never a fixed target.

## Engines

The agent picks one per episode and records `engine` + `why` in
`video/direction.json`. There is no default.

- `seek` — the episode writes `video/index.html` with `window.DURATION` and
  `window.seek(t)`; Playwright screenshots each frame. Full control of DOM/SVG/
  Canvas, type, layout, camera.
- `procedural` — the episode writes `video/scene.py` with
  `render(t, width, height)` returning a PIL image.
- `remotion` — the episode writes a React project; the driver installs its npm
  dependencies and renders the requested range. The operator owns the license.
- `command` — the episode names an argv command (Hyperframes, ffmpeg, another
  tool) with `{out}`, `{start}`, `{end}` and friends. The skill only runs it and
  verifies the result.

Every engine is deterministic and produces a video-only file; `pipeline.py` muxes
the WAV afterwards.

## What is verified

- Video duration equals the WAV within 0.3 s, and the frame count matches.
- An audio stream is present.
- A full render is refused until `video/approval.json` records user approval of
  the direction and three stills.
- Every scene changes in the top 62% of the frame; a moving caption alone fails.
- Captions are mandatory: `direction.caption` must be `word` or `sentence`, and
  `--plan` refuses a direction without `caption` and without `cues.json` timing for it.
- Optional: two renders of the same two seconds are frame-identical.
- Optional: a sibling episode's direction is not a near-copy.

`scripts/selftest.py` locks the file layout, the engine contracts, the beat
planner, the approval gate, and portability. CI runs it.

## Layout

```
scripts/
  runtime.py          venv bootstrap, ffmpeg discovery, WAV decode
  setup.py            readiness check and repair
  cues.py             ASR word timing -> cues.json
  beats.py            pause-aware cut skeleton -> video/beats.json
  pipeline.py         engine dispatch, mux, verification, approval gate
  check.py            motion, determinism, novelty, contact sheet
  music.py            local synth bed, CC0 fetch, ducking mix
  drivers/
    seek.py           local server + Playwright seek(t) screenshots
    procedural.py     episode scene.py -> frames
    remotion.py       episode Remotion project -> video
    command.py        episode CLI command -> video
    common.py         sizing, encode, mux, probe
  selftest.py         structure and behaviour assertions
```

## License

MIT. See `LICENSE`.
