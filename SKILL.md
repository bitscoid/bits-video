---
name: bits-video
description: Turn an episode folder from bits-narasi (narrator-script.txt and tts/epNN.wav) into a finished MP4 - prefers a CC0 or self-made music bed, times subtitles to the real audio with word-level ASR, renders every bit of script narration into H.264 + AAC at 30 fps, and verifies the final duration against the WAV. Trigger when the user asks to turn a narrator script or TTS audio into video, an episode into a video, or a storyboard into a rendered episode.
license: MIT
metadata:
  author: BITS
  author_url: https://github.com/bitscoid
  version: "1.0.0"
---

# BITS Video

Turn one `bits-narasi` episode into a finished MP4. The script is already written
and voiced; this skill is the production stage: it finds the real timing, designs
a shot list, renders, and proves the output matches the audio before handing it over.

**No watermark. No end card.** The video ends with the audio, not a logo.

Bicara dengan user dalam bahasa yang ia pakai (default: Indonesia). Dokumen lain di
skill ini berbahasa Inggris.

## Input

The episode folder this skill consumes is exactly the folder `bits-narasi` wrote:

```
<format-slug>/<category-slug>/<title-slug>/ep01/narrator-script.txt
<format-slug>/<category-slug>/<title-slug>/ep01/tts/ep01.wav
```

Never edit the script or the WAV. `narrator-script.txt` and `ep01.wav` are the source
of truth. If the folder lacks either file, stop and say which one is missing.

If `bits-narasi` is not installed, the folder is still the contract: any folder with
those two files works. This skill does not import or require the other skill.

## What one file is

One episode is one output file. Never concatenate episodes: each `epNN` is uploaded
on its own, so each `epNN` is one MP4 whose duration equals its own WAV, plus nothing.

- **Duration comes from the WAV.** `ffprobe` reads `ep01.wav`, and that number is the
  whole timeline. Subtitles, shots, music, and the video container all end at it.
- **No fixed video length.** A 308 s episode is a 308 s video. A 2400 s episode is a
  2400 s video. Render in segments when one pass would be too slow, then join, but
  the joined file is still one episode and still ends at the WAV.

## Stages

One stage per reply, then stop. Skip a stage whose answer the user already gave.

### Stage 0 - Resolve (no separate reply)

The episode folder tells you the format and category from its path. If the path is
not `<format>/<category>/<title>/epNN`, ask once.

Resolve these, and say each in one line at the top of the Stage 1 reply:

| Setting | How it is resolved | Never ask |
|---|---|---|
| Orientation | vertical formats (`stickman`, `whiteboard`, `comic`, `picture-book`, `visual-novel`, `trailer`, `asmr`, `caption`) = 9:16; the rest = 16:9. Ask only if the user names a platform. | platform choice |
| Subtitle timing | word-level ASR on the WAV (default), sentence fallback | — |
| Subtitle display | one caption per sentence, max two lines | — |
| Music | CC0 / self-made bed, ducked under narration | which track |
| Renderer | the format's adapter: `procedural` or `html` | which engine |
| Resolution | draft 540 then final 1080 | — |

`python scripts/setup.py` after Stage 0 proves the toolchain, once. It installs
ffmpeg, Pillow, numpy, faster-whisper with its model, and playwright with a Chromium,
then prints every component as `ok` or `MISSING`. A `MISSING` line names the exact
command that fixes it; report that line, do not guess.

### Stage 1 - Timing (real words, real seconds)

```bash
python scripts/cues.py <episode-dir> --lang id
```

This transcribes `tts/epNN.wav` with word-level timestamps and writes
`cues.json` next to the script: one entry per sentence with `start`, `end`, and the
matched words. It also prints three numbers you must state:

- WAV duration, from `ffprobe`.
- Words heard by ASR vs words in `narrator-script.txt`.
- The largest gap between a script sentence and its nearest ASR sentence.

If ASR words and script words differ by more than about 8%, the WAV is not the script
the folder claims. Report it in one line and continue: the audio is what the viewer
hears. Never "fix" the audio.

### Stage 2 - Shot list

```bash
python scripts/plan.py <episode-dir> --shots <n>
```

The planner splits the episode into shots whose boundaries land on **speech pauses
large enough to hide a cut** (at least 0.28 s), not on arbitrary equal slices. It
writes `storyboard.json` and prints a table: shot number, time range, duration, first
words, and the recommended scale.

`--shots auto` picks a count from the format's pace. Default rules:

- One shot lasts 2.3-5 s, never over 7.5 s.
- Scale changes on every cut, and wide never follows wide.
- A cut lands on a pause of at least 0.28 s.
- Every shot carries at least one small motion.

Read `references/shot-recipes.md` for the per-format recipes, and
`references/style-guide.md` for the category to palette map.

### Stage 3 - Preview, look, then render

```bash
python scripts/render.py <episode-dir> --plan
python scripts/render.py <episode-dir> --stills 2,8,15 --draft
python scripts/render.py <episode-dir> --out ep01/video/ep01.mp4
```

`--plan` prints the timeline and every error or warning, and nothing is rendered.
`--stills` writes PNG frames at the given seconds: **open them and look** before a
full render. Check that subtitle text is readable, nothing important sits in the
bottom safe band, and the frame is not empty.

The storyboard names an adapter, and the renderer honours it: `procedural` draws with
Pillow, `html` drives a headless browser. `--renderer procedural|html` overrides the
pick when the user asks for a different look. Read only the adapter you picked in
`references/renderers.md`.

A full render prints progress and ends with a verification line. The verifier fails
the run when video duration and WAV duration differ by more than 0.3 s, when any
subtitle appears before its word time, or when the audio is clipped or absent.

### Stage 4 - Music, then the final render

```bash
python scripts/music.py <episode-dir> --source auto
python scripts/render.py <episode-dir> --out ep01/video/ep01.mp4
```

Run music **before** the final render. It writes `video/<ep>.wav`, ducked under the
narration and mastered to -14 LUFS, and the render picks that track automatically; a
render started first would ship dry narration and the mix would be wasted.

`auto` means: use `audio/music.wav` if the user supplied one, otherwise fetch a CC0
track matching the category, otherwise synthesise a deterministic bed locally. Write
the source, author, and license URL to `video/credits.txt` when a downloaded track is
used. A CC-BY track is never used without the user explicitly accepting the
attribution requirement.

If the user wants no music at all, `--source none` normalises the narration alone.

## Upload metadata

This skill does not upload. When the episode is ready, fill
`references/upload.md` with the title, description, tags, language, and thumbnail
frame from what was actually measured, and copy it to `video/upload.md` if the
operator wants it next to the file. Attribution for a downloaded CC0/CC-BY track
goes in the platform description, or in `video/credits.txt` at minimum.

## Reply shape

After a successful render, report, in Indonesian, not inside any file:

- Output path, real duration, and the WAV duration it was checked against.
- Shot count and the scale pattern, in one line.
- Subtitle timing source (ASR words, sentence fallback, or SRT) and the worst drift.
- Music source and license.
- One or two direction notes: which part to slow down, which shot is weak.
- The next episode's folder, ready for the same three commands.

## Hard rules

- **Duration equals the WAV.** Any deviation over 0.3 s is a defect, not a tolerance.
- **A subtitle never appears before its word is spoken.** Appearing early is visible;
  arriving 0.1 s late is not.
- **The bottom band stays dark or quiet**, so subtitles are always readable.
- **Nothing meaningful leaves a 4% safe edge** of the frame.
- **No watermark, no end card, no intro slate, no logo** unless the user asks.
- **Never copy branding, characters, or titles from a reference video.** A reference
  video is read for rhythm and composition only.
- **No image or clip downloaded from the internet** except a music bed whose license
  is recorded. Visuals are drawn by the renderer or supplied by the user.
- **Never edit the source script or WAV.** If they disagree, report it.

## Failure handling

- **Whisper model cannot download:** switch to sentence timing and say so in one line.
  The output is still valid; only the subtitle granularity changes.
- **Renderer missing:** `setup.py` installs it. If the install needs a password or a
  network that is down, stop and say exactly what is missing; do not render a
  half-finished episode.
- **Render exceeds its time limit:** render in segments with `--range`, then join.
  Never lower the resolution to save time on a final render.
- **Music download fails:** fall back to the local bed. Never leave the episode silent
  when music was requested.

## Reference files

- `references/style-guide.md` - every category mapped to a palette, mood, and motion
  language, plus the format to renderer map.
- `references/shot-recipes.md` - copy-ready shot patterns per format, with timing and
  scale rules.
- `references/renderers.md` - the render adapters, what each can draw, and when to use
  it. Read only the one you picked.
- `references/verification.md` - the gates, the tolerances, and how each one fails.
