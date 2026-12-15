---
name: bits-video
description: Turn a bits-narasi episode folder (narrator-script.txt and tts/epNN.wav) into a finished MP4. The agent designs and writes the visual direction, scene code, camera, typography, and assets for that episode; the skill supplies timing, render drivers, approval gates, and verification. No visual template, motif library, palette preset, or example episode ships with it.
license: MIT
metadata:
  author: BITS
  author_url: https://github.com/bitscoid
  version: "2.0.0"
---

# BITS Video

Turn one `bits-narasi` episode into one MP4. The script is already written and
voiced. This skill is the production stage: it measures the real timing, gives the
agent a place to author the visual piece, renders it through the engine the agent
chose, and proves the output matches the audio.

**No watermark. No end card. No intro slate.** The video ends with the audio.

Bicara dengan user dalam bahasa yang ia pakai (default: Indonesia). Dokumen ini
berbahasa Inggris.

## The one rule that shapes everything

**The skill contains no visual library.**

There is no palette table, no motif file, no shot recipe, no HTML template, no
example episode, and no reference still. Those things make every episode converge
on the same look. Instead:

- The **skill** owns timing, drivers, approval, and verification.
- The **agent** authors the art direction and the scene code for this episode.
- The **episode folder** owns every colour, shape, font, image, and cut decision.

If you catch yourself importing a look from another episode, stop and design this
episode from its own script.

## Input

```
<format>/<category>/<title>/ep01/narrator-script.txt
<format>/<category>/<title>/ep01/tts/ep01.wav
```

The path is how the skill knows the format and category. Do not rename the folders.
Never edit the script or the WAV. They are the source of truth.

One episode is one output file. `epNN` is never concatenated with another episode.

## Stages

One stage per reply unless the user asked for the whole run. Announce the resolved
format, category, aspect, engine, and caption mode at the top of the Stage 2 reply.

### Stage 0 - Resolve

Read the format and category from the path. Read the WAV duration with `ffprobe`;
that number is the timeline. `<episode>/meta.json` records the mode, aspect, and
ceiling; keep them. Run `python scripts/setup.py` once per machine if the
toolchain has not been checked yet.

Do **not** ask which engine to use. You choose it in Stage 2 and record why.

### Stage 1 - Timing

```bash
python scripts/cues.py <episode> --lang id
```

This writes `cues.json`: one entry per script sentence with `start`, `end`, and
`text`, aligned to word-level ASR, plus a `words` list (`start`, `end`, `text`)
when ASR ran. `caption: word` animates against that list; without it, reveal
captions per sentence. Narration markers such as `<short pause>` are dropped from
the script split, so they never reach a caption. State three numbers in the reply:

- WAV duration.
- Words heard by ASR vs words in `narrator-script.txt`.
- Largest gap between a script line and its nearest ASR line.

If ASR and script differ by more than about 8%, report it and continue. The audio is
what the viewer hears.

### Stage 2 - Direction

Read the whole script before deciding anything. Then write
`<episode>/video/direction.json`. This is the episode's visual contract, not a
template: every value is a decision about this story.

```json
{
  "format": "<from path>",
  "category": "<from path>",
  "aspect": "16:9",
  "engine": "seek",
  "why": "<one line: why this engine fits this piece>",
  "concept": "<one paragraph: the visual idea, not a plot summary>",
  "palette": {
    "bg": "<#rrggbb>",
    "fg": "<#rrggbb>",
    "mid": "<#rrggbb>",
    "far": "<#rrggbb>",
    "accent": "<#rrggbb>",
    "accent2": "<#rrggbb>",
    "text": "<#rrggbb>"
  },
  "type": {
    "display": "<font family + weight + tracking>",
    "body": "<font family + weight>",
    "caption": "<font family + weight>"
  },
  "devices": ["<visual device 1>", "<visual device 2>", "<visual device 3>"],
  "recurring_object": "<the object or shape the piece returns to>",
  "camera": "<the camera grammar: moves, speed, when it holds>",
  "transitions": ["<cut>", "<dissolve>", "<...>"],
  "texture": "<grain, paper, scanlines, clean, ...>",
  "caption": "word",
  "caption_style": "<one line: layout and motion>",
  "assets": "none",
  "seek": {"entry": "index.html"},
  "remotion": {"dir": "video/remotion", "entry": "src/index.ts", "composition": "<name>"},
  "render": {"cwd": "video", "command": ["<tool>", "{out}"]}
}
```

Fill only the engine block you use. `aspect` is decided by `meta.json`: `9:16`
for `short`, `16:9` for `long`. Keep it unless the user asks for another shape;
`--plan` fails on a portrait/landscape contradiction. `meta.json` is mandatory
— `--plan` refuses to run without it.

`caption` defaults to `word` (the `short` / 9:16 feel). Use `sentence` for `long` /
16:9 pieces, or any time the user asks for calmer captions. Captions are
mandatory; there is no off switch.
`caption_style` names the layout and motion in one line, for example
"bottom band, one line, word pop" or "bottom band, full sentence, soft fade".
`assets` is `none`, `generated`, `downloaded`, or `mixed`.

Caption formats you can write, and when each fits:

| Format | What the viewer sees | Fits |
|---|---|---|
| sentence subtitle | the full sentence, bottom, fade or slide | documentary, audiobook, long form |
| word pop | one word at a time, scale and opacity | reels, TikTok, shorts |
| karaoke highlight | the full line, the spoken word lit | music, fast narration |
| typewriter | characters appear left to right | explainer, tech, terminal |
| mask reveal | the line wiped in by a moving mask | trailer, title sequence |
| boxed tag | solid box or pill behind the text | busy footage, high contrast |
| stacked emphasis | two or three words stacked, key word larger | meme-style shorts |
| lower-third label | name, place, or date in a corner band | documentary, interview |

These are vocabulary, not templates: the episode writes the code. A keyword-only
treatment is typographic emphasis, not a caption; the caption layer still carries
the words actually spoken.

Run:

```bash
python scripts/pipeline.py <episode> --plan
```

Fix every `FAIL` before building. `WARN` is a prompt to reconsider, not a blocker.

### Stage 3 - Beats

```bash
python scripts/beats.py <episode> --min-shot 2.0 --max-shot 6.0
```

This writes `video/beats.json`: scene windows cut at real speech pauses. It is a
skeleton, not a storyboard. Edit every scene:

```json
{
  "fps": 30,
  "duration": 391.6,
  "scenes": [
    {
      "i": 0,
      "start": 0.0,
      "end": 5.8,
      "intent": "<what the viewer should understand or feel>",
      "caption": "<the words on screen, or empty>",
      "device": "<the visual device used here>",
      "camera": "<move or hold>",
      "transition": "<cut, dissolve, ...>"
    }
  ]
}
```

Every scene needs one idea and one primary motion. A scene that only changes its
caption is a slide, not a motion graphic. Move cuts if the script's rhythm asks for
it; keep them on pauses when you can. Write the intent before writing the code.

### Stage 4 - Build the piece

Choose the engine from the work, then write the episode's own code. There is no
default engine and no shared scene code.

| Engine | Choose it when | Episode writes |
|---|---|---|
| `seek` | you want direct control of DOM/SVG/Canvas, typography, layout, camera, and transitions | `video/index.html` (or another entry) defining `window.DURATION` and `window.seek(t)` |
| `procedural` | a Python drawing function is the simplest way to produce the frames, and complex text layout is not needed | `video/scene.py` with `render(t, width, height)` returning a PIL image |
| `remotion` | React components, data-driven layouts, charts, maps, or repeated component trees fit the piece; the operator accepts the Remotion license | a Remotion project under `video/remotion/` |
| `command` | another renderer fits better: Hyperframes, an ffmpeg filter graph, After Effects, a custom tool | a `render.command` in `direction.json` |

**`seek` contract.** All visual state is a pure function of `t`. No CSS animations,
no `requestAnimationFrame` state, no `Date.now()`, no GSAP ticker. The driver loads
the page over a local HTTP server, waits for fonts and images, checks that no CSS
animation is running, and screenshots `seek(t)` frame by frame. Assets stay inside
`video/`.

**`procedural` contract.** `render(t, width, height)` returns a PIL image. Seed any
random generator from `t` or a fixed seed. Keep the function deterministic.

**`remotion` contract.** Put the project in the path named in
`direction.remotion.dir`. The driver runs `npm install` on first use, injects
`duration`, `fps`, `width`, `height`, `beats`, `cues`, and `direction` as props, and
renders only the requested frame range. The operator owns the Remotion license.

**`command` contract.** The command is an argv list with these placeholders:
`{episode} {out} {start} {end} {duration} {width} {height} {fps} {draft} {time}
{frame}`. It must write the file named by `{out}`. Add `still_command` if you want
`--stills` to work. This is how Hyperframes and other CLI renderers plug in; the
skill does not wrap their APIs.

Build a local vocabulary for this episode: a small set of functions or components
that exist because this story needs them. Reuse them inside the episode. Do not
import them into another episode.

### Stage 5 - Proof and approval

Render three stills (one per act) and, when useful, a short proof clip:

```bash
python scripts/pipeline.py <episode> --stills 2,120,330 --draft
python scripts/pipeline.py <episode> --range 20 30 --draft --out <episode>/video/proof.mp4
python scripts/check.py <episode> --video <episode>/video/proof.mp4 --offset 20
```

`--offset` is where that proof clip starts inside the episode. With `--video`,
`check.py` measures motion only for the scenes the clip covers and skips the
whole-episode duration and sync checks.

Open every still. Check composition, type, contrast, and whether the frame could
belong to another episode. If it could, the direction is not specific enough.

Then **stop and ask the user for approval**. Show, in Indonesian:

- the concept in one sentence;
- the engine and why;
- the aspect and palette;
- the caption mode and style, `word` or `sentence`, and how the text moves;
- paths to the three stills;
- scene count and the intended rhythm;
- one risk or weak spot you see.

If the user approves, write `video/approval.json`:

```json
{
  "approved": true,
  "by": "<user>",
  "at": "<ISO timestamp>",
  "note": "<what was approved>"
}
```

Never write it yourself. If the direction changes materially, delete it and ask
again. `pipeline.py` refuses a full render without it; `--force` is for tests only.

### Stage 6 - Music, then the render

Run music **before** the final render so the mixed track is picked up:

```bash
python scripts/music.py <episode> --source auto
python scripts/pipeline.py <episode> --out <episode>/video/ep01.mp4
```

`music.py` writes `video/<ep>.wav`, ducked under the narration and mastered to
-14 LUFS. Use `--source none` for narration only. A user-supplied
`audio/music.*` always wins. A downloaded CC0 track records its credit in
`video/credits.txt`. A CC-BY track is never downloaded automatically: that
license needs attribution in the description readers see. If the user supplies
one, put the required credit in `video/credits.txt` yourself and confirm it with
them before delivery.

For a long episode, pass `--segment-seconds 600`; each segment is rendered
separately and joined, then the WAV is muxed once.

### Stage 7 - Verify and deliver

```bash
python scripts/check.py <episode> --determinism --sheet
```

`check.py` measures duration, frame count, audio, caption overlap, and the pixel
change in the **top 62%** of every scene. A scene that only moves its caption
fails. A frame-identical re-render passes determinism. The contact sheet is for the
final visual review.

Report, in Indonesian, not inside a file:

- Output path, real duration, and the WAV duration it was checked against.
- Engine and why it was chosen.
- Scene count, aspect, and the palette in a few words.
- Check results: motion floor, determinism, captions, audio.
- One or two direction notes: what to keep, what to change next time.
- The next episode folder, ready for the same stages.

## Assets

The piece may use generated stills, downloaded stills, or footage. At build time,
not render time:

- Keep every asset under `video/` (or `video/assets/`).
- Record it in `video/assets/manifest.json`:
  `{"path": "...", "source": "...", "author": "...", "license": "...", "hash": "..."}`.
- Prefer public-domain or licensed material. Do not use a copyrighted character,
  logo, or another creator's footage without permission.
- The render must never fetch from the network; a missing asset is a build error.

## Hard rules

- **Duration equals the WAV.** A drift over 0.3 s is a defect, not a tolerance.
- **30 fps.** The timeline is frames, not wall-clock time.
- **A caption never appears before the word it transcribes.**
- **Nothing meaningful leaves a 4% safe edge.**
- **Captions are always on.** `caption` is `word` (default) or `sentence`, and the
  bottom band stays readable.
- **No watermark, end card, intro slate, or logo** unless the user asks.
- **Never edit the source script or WAV.**
- **No visual library, template, or example import.** Every episode's art is written
  for it.
- **No wall-clock animation.** Everything visible is a function of `t`.
- **Full render only after approval.** `video/approval.json` is the record.
- **No network during render.** Assets are local and manifest-backed.
- **Never copy branding, characters, or titles from a reference video.** Read a
  reference for rhythm and composition only.

## Failure handling

- **Missing Python dependency:** run `python scripts/setup.py`.
- **Browser missing:** `python -m playwright install chromium`.
- **Remotion project missing:** the agent writes it; the driver only installs its
  npm dependencies.
- **Remotion license:** the operator decides; do not install it into a shared
  machine without that decision.
- **Command engine fails:** show the last lines of stderr and the exact command;
  do not silently switch engines.
- **Render too long:** use `--range` or `--segment-seconds`, then verify the joined
  file.
- **No approval:** stop and ask. Do not use `--force` in production.
- **ASR model cannot download:** `cues.py --sentences` gives sentence timing; say so
  in one line. The audio is still valid.

## Layout the skill expects

```
<episode>/
  narrator-script.txt
  tts/ep01.wav
  cues.json
  video/
    direction.json
    beats.json
    approval.json
    index.html | scene.py | remotion/ | <command project>
    assets/
    ep01.mp4
```

`pipeline.py` reads `direction.json` and `beats.json` from `video/`. `beats.py`
writes there. `cues.json` stays at the episode root, next to the script.
