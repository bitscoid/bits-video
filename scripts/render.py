#!/usr/bin/env python3
"""Render one storyboard.json into an MP4 whose duration equals its WAV.

Everything is drawn procedurally: no image service, no browser required for the
default renderer. The pipeline is:

    draw frame -> RGB bytes -> ffmpeg stdin (rawvideo) -> H.264 + AAC

and the finished file is then measured with ffprobe. A video that is more than
`DRIFT_LIMIT` seconds off the audio is a failure, not a warning.

Usage:
  python render.py <episode-dir> --plan               timeline and problems only
  python render.py <episode-dir> --stills 2,8,15 --draft
  python render.py <episode-dir> --out ep01/video/ep01.mp4
  python render.py <episode-dir> --range 0 300 --out part01.mp4

Dependencies: Pillow, numpy, ffmpeg. Run `python setup.py` once; this script does
not install anything by itself so a render never stalls on a package prompt.
"""

import argparse
import json
import math
import os
import random
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import runtime

FPS = 30
SIZES = {"9:16": (1080, 1920), "16:9": (1920, 1080), "1:1": (1080, 1080)}
DRIFT_LIMIT = 0.3
SAFE = 0.04  # nothing meaningful outside this edge, as a fraction of the short side
BOTTOM_BAND = 0.66  # subtitles live below this line; keep it dark

PALETTES = {
    "silhouette": {
        "bg": (14, 10, 22),
        "far": (28, 24, 44),
        "mid": (18, 16, 30),
        "fg": (8, 6, 12),
        "accent": (245, 190, 92),
        "text": (242, 236, 222),
    },
    "amber-dark": {
        "bg": (38, 21, 9),
        "far": (120, 78, 36),
        "mid": (86, 52, 24),
        "fg": (25, 15, 4),
        "accent": (251, 205, 124),
        "text": (250, 238, 216),
    },
    "archive-sepia": {
        "bg": (32, 27, 22),
        "far": (96, 82, 64),
        "mid": (66, 55, 42),
        "fg": (18, 14, 11),
        "accent": (208, 178, 128),
        "text": (240, 232, 216),
    },
    "quiet": {
        "bg": (16, 18, 24),
        "far": (40, 46, 58),
        "mid": (26, 30, 38),
        "fg": (10, 12, 16),
        "accent": (150, 176, 200),
        "text": (230, 234, 240),
    },
    "paper": {
        "bg": (238, 236, 228),
        "far": (214, 210, 200),
        "mid": (196, 192, 182),
        "fg": (40, 40, 40),
        "accent": (52, 110, 180),
        "text": (30, 30, 30),
    },
    "pastel": {
        "bg": (250, 238, 232),
        "far": (232, 206, 198),
        "mid": (212, 182, 176),
        "fg": (70, 52, 50),
        "accent": (220, 130, 120),
        "text": (55, 42, 40),
    },
    "neutral": {
        "bg": (20, 20, 26),
        "far": (52, 52, 64),
        "mid": (34, 34, 44),
        "fg": (12, 12, 16),
        "accent": (200, 200, 210),
        "text": (235, 235, 240),
    },
}


@dataclass
class Shot:
    index: int
    start: float
    end: float
    scale: str
    motion: str

    @property
    def duration(self) -> float:
        return self.end - self.start


def load_storyboard(episode: Path) -> dict:
    path = episode / "storyboard.json"
    if not path.is_file():
        raise SystemExit(
            f"FAIL: {path} not found. Run: python scripts/plan.py {episode}"
        )
    return json.loads(path.read_text(encoding="utf-8"))


def load_cues(episode: Path) -> list[dict]:
    path = episode / "cues.json"
    if not path.is_file():
        return []
    return json.loads(path.read_text(encoding="utf-8")).get("cues", [])


VERTICAL_FORMATS = {
    "stickman",
    "whiteboard",
    "comic",
    "picture-book",
    "visual-novel",
    "trailer",
    "asmr",
    "caption",
}


def pick_audio(episode: Path, board: dict) -> Path:
    """Prefer the mixed track from music.py, fall back to the raw narration.

    The music step writes `video/<ep>.wav`; when it exists the MP4 must carry it, not
    the dry narration, or the whole Stage 4 mix would be discarded at render time.
    """
    mixed = episode / "video" / f"{episode.name}.wav"
    if mixed.is_file():
        return mixed
    return episode / board.get("audio", f"tts/{episode.name}.wav")


def orientation(board: dict, override: str | None) -> str:
    if override:
        return override
    return "9:16" if board.get("format", "") in VERTICAL_FORMATS else "16:9"


def find_font() -> str:
    """Pick a font that ships with common Linux, macOS, and Windows installs."""
    import shutil

    candidates = (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/Library/Fonts/Arial Bold.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/arial.ttf",
    )
    for candidate in candidates:
        if Path(candidate).is_file():
            return candidate
    for name in ("DejaVuSans-Bold.ttf", "Arial Bold.ttf", "arialbd.ttf"):
        if found := shutil.which(name):
            return found
    raise SystemExit(
        "FAIL: no usable TTF font found. Install DejaVu Sans or edit find_font()."
    )


def wrap(text: str, font, max_width: int, draw) -> list[str]:
    """Break a caption into at most two lines that fit the width."""
    words, lines, current = text.split(), [], ""
    for word in words:
        trial = f"{current} {word}".strip()
        if draw.textlength(trial, font=font) <= max_width:
            current = trial
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines[:2]


# Formats that must look different from the default silhouette frame. The key is
# the palette name, so one entry changes colour and contrast together.
FORMAT_PALETTES = {
    "whiteboard": "paper",
    "picture-book": "pastel",
    "audiobook": "quiet",
    "asmr": "neutral",
}


def format_palette(fmt: str, base: dict) -> dict:
    """Return the palette a format should be drawn in."""
    return PALETTES.get(FORMAT_PALETTES.get(fmt, ""), base)


def board_palette(board: dict) -> dict:
    """Palette for the format, so the format's look is decided in one place."""
    base = PALETTES.get(board.get("palette", "neutral"), PALETTES["neutral"])
    return format_palette(board.get("format", ""), base)


def frame(
    t: float,
    board: dict,
    shots: list[Shot],
    cues: list[dict],
    palette: dict,
    size: tuple[int, int],
    font_path: str,
):
    """Draw one frame at time t (seconds). Deterministic for a given t and board."""
    from PIL import Image, ImageDraw, ImageFont

    width, height = size
    image = Image.new("RGB", size, palette["bg"])
    draw = ImageDraw.Draw(image)
    short = min(width, height)
    fmt = board.get("format", "")

    # Per-format look. The procedural engine is one renderer, but the formats that
    # declare `visual` still need to read differently: whiteboard and comic are
    # flat paper with a panel, audiobook and asmr carry almost no figure, and
    # picture-book keeps soft, low-contrast shapes.
    figures = fmt not in {"audiobook", "asmr"}
    panel = fmt == "comic"
    soft = fmt in {"picture-book", "whiteboard"}

    shot = next(
        (s for s in shots if s.start <= t < s.end), shots[-1] if shots else None
    )
    seed = int((t // 1) * 1000) + (shot.index if shot else 0)
    rng = random.Random(seed)

    horizon = int(height * (0.62 if shot and shot.scale == "wide" else 0.72))
    draw.rectangle([0, horizon, width, height], fill=palette["fg"])

    layers = 3 if shot and shot.scale == "wide" else 2
    for layer in range(layers):
        depth = (layer + 1) / (layers + 1)
        colour = _blend(palette["bg"], palette["far"], depth)
        ridge = horizon - int(short * (0.05 + 0.08 * depth))
        points = [(0, horizon)]
        x = 0
        while x <= width:
            y = ridge + int(
                math.sin((x / short) * 6 + layer * 1.7 + t * 0.15) * short * 0.02
            )
            points.append((x, y))
            x += max(8, width // 40)
        points.append((width, horizon))
        draw.polygon(points, fill=colour)

    if shot and (figures and shot.scale != "wide"):
        _figure(draw, width, horizon, short, palette, t, shot, rng)
    elif shot and figures:
        _figure(draw, width, horizon, short, palette, t, shot, rng, distant=True)

    glow_x = int(width * 0.5 + math.sin(t * 0.35) * width * 0.04)
    glow_y = int(horizon * (0.42 if shot and shot.scale == "wide" else 0.34))
    radius = int(short * (0.10 if shot and shot.scale == "close" else 0.16))
    draw.ellipse(
        [glow_x - radius, glow_y - radius, glow_x + radius, glow_y + radius],
        fill=palette["accent"],
    )

    for _ in range(28):
        x = rng.uniform(0, width)
        y = rng.uniform(0, height * BOTTOM_BAND)
        draw.point((x, y), fill=_blend(palette["bg"], palette["accent"], 0.35))

    if panel:
        # Comic: a hard border makes the beat a panel, and the next cut reads as a
        # page turn rather than a camera move.
        margin = int(short * 0.035)
        draw.rectangle(
            [margin, margin, width - margin, height - margin],
            outline=palette["fg"],
            width=max(4, int(short * 0.012)),
        )

    if fmt == "asmr":
        # ASMR: slow texture, no focal figure, nothing that flashes.
        for _ in range(140):
            x = rng.uniform(0, width)
            y = rng.uniform(0, height)
            dot = max(1, int(short * 0.002))
            draw.ellipse(
                [x, y, x + dot, y + dot],
                fill=_blend(palette["far"], palette["bg"], rng.uniform(0.1, 0.5)),
            )

    draw.rectangle(
        [0, int(height * (BOTTOM_BAND + 0.16)), width, height],
        fill=_blend(palette["bg"], (0, 0, 0), 0.55),
    )

    caption_font = ImageFont.truetype(font_path, max(26, short // 26))
    cue = _active_cue(cues, t)
    if cue:
        max_width = int(width * (1 - 2 * SAFE))
        lines = wrap(cue["text"], caption_font, max_width, draw)
        baseline = int(height * 0.80)
        for offset, line in enumerate(lines):
            text_width = draw.textlength(line, font=caption_font)
            draw.text(
                (
                    (width - text_width) / 2,
                    baseline + offset * (caption_font.size * 1.4),
                ),
                line,
                font=caption_font,
                fill=palette["text"],
            )

    return image


def _blend(a, b, f: float):
    return tuple(int(a[i] + (b[i] - a[i]) * f) for i in range(3))


def _figure(draw, width, horizon, short, palette, t, shot: Shot, rng, distant=False):
    """A jointed silhouette. No face, no interior detail: posture carries emotion."""
    figure_h = short * (0.10 if distant else 0.42 if shot.scale == "medium" else 0.68)
    cx = width * 0.5 + math.sin(t * 0.5) * width * 0.01
    sway = math.sin(t * 1.6) * figure_h * 0.012
    head_r = figure_h * 0.09
    top = horizon - figure_h
    body_colour = palette["fg"]

    draw.ellipse([cx - head_r, top - head_r * 2, cx + head_r, top], fill=body_colour)
    draw.polygon(
        [
            (cx - head_r * 0.8, top + 2),
            (cx + head_r * 0.8, top + 2),
            (cx + head_r * 1.1, horizon - figure_h * 0.42),
            (cx - head_r * 1.1, horizon - figure_h * 0.42),
        ],
        fill=body_colour,
    )
    arm = figure_h * 0.30
    draw.line(
        [(cx, top + figure_h * 0.16), (cx + sway - arm * 0.5, top + figure_h * 0.42)],
        fill=body_colour,
        width=max(3, int(figure_h * 0.035)),
    )
    draw.line(
        [(cx, top + figure_h * 0.16), (cx + sway + arm * 0.6, top + figure_h * 0.38)],
        fill=body_colour,
        width=max(3, int(figure_h * 0.035)),
    )
    draw.line(
        [(cx, horizon - figure_h * 0.42), (cx - figure_h * 0.07, horizon)],
        fill=body_colour,
        width=max(3, int(figure_h * 0.04)),
    )
    draw.line(
        [(cx, horizon - figure_h * 0.42), (cx + figure_h * 0.07, horizon)],
        fill=body_colour,
        width=max(3, int(figure_h * 0.04)),
    )


def _active_cue(cues: list[dict], t: float) -> dict | None:
    """The cue on screen at t, or None.

    Linear scan is fine for 64 cues; a script with tens of thousands of cues
    would want a bisect, so that is the upgrade path.
    """
    for cue in cues:
        if cue["start"] <= t <= cue["end"]:
            return cue
    return None


def sync_problems(
    cues: list[dict], board: dict, script_sentences: list[str] | None = None
) -> list[str]:
    """A caption must never be on screen before its words are spoken.

    Three invariants are checked here, and cues.json is supposed to guarantee all
    three: one cue per script line, every cue inside the audio, and no two cues
    overlapping (a second caption on screen is a visible defect).
    """
    problems = []
    if script_sentences is not None:
        if len(script_sentences) > len(cues):
            missing = len(script_sentences) - len(cues)
            problems.append(
                f"{missing} script line(s) have no cue; the audio is shorter than the script"
            )
    if len(cues) > len(script_sentences or []) and script_sentences is not None:
        problems.append(
            f"{len(cues) - len(script_sentences)} caption(s) for "
            f"{len(script_sentences)} script line(s): a line was folded or split"
        )
    duration = board.get("duration")
    for cue in cues:
        if cue["start"] < -0.001:
            problems.append(f"cue {cue['index']} starts before zero")
        if cue["end"] <= cue["start"]:
            problems.append(f"cue {cue['index']} has no duration")
        if duration and cue["end"] > duration + 0.05:
            problems.append(f"cue {cue['index']} ends past the audio")
    for i, cue in enumerate(cues[1:], 1):
        if cue["start"] < cues[i - 1]["end"] - 0.001:
            problems.append(
                f"cue {cue['index']} overlaps cue {cues[i - 1]['index']} "
                f"({cues[i - 1]['end']:.2f} > {cue['start']:.2f})"
            )
    return problems


def plan(episode: Path, board: dict, cues: list[dict]) -> int:
    from cues import script_sentences

    shots = [
        Shot(
            s["index"],
            s["start"],
            s["end"],
            s.get("scale", "wide"),
            s.get("motion", "static"),
        )
        for s in board["shots"]
    ]
    duration = board["duration"]
    print(
        f"episode: {episode.name}  format: {board.get('format')}  "
        f"style: {board.get('style')}  renderer: {board.get('renderer')}"
    )
    print(f"duration: {duration:.1f} s   shots: {len(shots)}   cues: {len(cues)}")

    problems = []
    for shot in shots:
        if shot.duration <= 0:
            problems.append(f"shot {shot.index} has no duration")
    if shots and abs(shots[-1].end - duration) > 0.05:
        problems.append(
            f"last shot ends {shots[-1].end:.2f} s, audio is {duration:.2f} s"
        )
    lines: list[str] | None = None
    if (episode / "narrator-script.txt").is_file():
        try:
            lines = script_sentences(episode)
        except SystemExit:
            lines = None
    problems.extend(sync_problems(cues, board, lines))
    if not cues:
        print("WARN: no cues.json; the video will have no subtitles")
    elif lines is not None and len(cues) != len(lines):
        print(
            f"WARN: {len(cues)} captions for {len(lines)} script line(s); "
            "run `python scripts/cues.py <episode> --force` to re-time"
        )

    for problem in problems:
        print(f"FAIL: {problem}")
    if not problems:
        print("OK: timeline is consistent with the audio")
    return 1 if problems else 0


def _segment(out: Path, start: float, end: float) -> list[Path]:
    """Split an MP4 into pieces and return them in order.

    Kept for probing a finished file, not for producing one: cutting a render at
    arbitrary seconds and re-joining it would shift every subtitle that crossed
    a cut. Production segmentation renders each chunk itself instead (see the
    `segment_seconds` path in `render`), so each chunk starts on a clean frame.
    """
    ffmpeg, ffprobe = runtime.require_ffmpeg()
    duration = runtime.probe_seconds(out)
    if duration is None:
        raise SystemExit(f"FAIL: ffprobe could not read {out}")
    bounds = [start] + [
        round(start + index, 6) for index in range(1, int(math.floor(end)) + 1)
    ]
    bounds = [b for b in bounds if b < end]
    bounds.append(end)
    pieces = []
    for index, (low, high) in enumerate(zip(bounds, bounds[1:]), 1):
        part = out.with_name(f"{out.stem}.part{index:02d}.mp4")
        subprocess.run(
            [
                ffmpeg, "-y", "-v", "error",
                "-ss", f"{low:.3f}", "-t", f"{high - low:.3f}",
                "-i", str(out),
                "-c", "copy",
                "-map", "0",
                "-avoid_negative_ts", "make_zero",
                str(part),
            ],
            check=True,
        )
        pieces.append(part)
    return pieces


def _join(parts: list[Path], out: Path) -> None:
    """Concatenate rendered segments into one file with the original duration."""
    ffmpeg, _ = runtime.require_ffmpeg()
    list_file = out.with_name(f"{out.stem}.parts.txt")
    list_file.write_text(
        "".join(f"file '{path.resolve()}'\n" for path in parts), encoding="utf-8"
    )
    subprocess.run(
        [
            ffmpeg, "-y", "-v", "error",
            "-f", "concat", "-safe", "0", "-i", str(list_file),
            "-c", "copy",
            "-movflags", "+faststart",
            str(out),
        ],
        check=True,
    )
    list_file.unlink(missing_ok=True)
    for part in parts:
        part.unlink(missing_ok=True)


def render(
    episode: Path,
    board: dict,
    cues: list[dict],
    out: Path,
    size_name: str,
    draft: bool,
    start: float,
    end: float,
    renderer_override: str | None = None,
    audio: Path | None = None,
    segment_seconds: float = 0.0,
) -> int:
    """Pick the adapter, render, then verify the result against the audio.

    A pass longer than `segment_seconds` is cut into pieces and rejoined, so a
    2400 s episode renders a 600 s chunk at a time instead of one hour-long pass.
    The joined file is still one episode and still ends at the WAV.
    """
    renderer = renderer_override or board.get("renderer", "procedural")
    duration = board["duration"]
    start = max(0.0, start)
    end = min(duration, end)
    wav = audio or pick_audio(episode, board)
    if not wav.is_file():
        raise SystemExit(f"FAIL: audio {wav} not found")

    if not segment_seconds or end - start <= segment_seconds:
        if renderer == "html":
            import html_renderer

            palette = board_palette(board)
            html_renderer.render_range(
                board, cues, wav, out, SIZES[size_name], palette, start, end, draft
            )
            print(f"OK: {out}  (html adapter)")
        else:
            _render_procedural(
                episode, board, cues, out, size_name, draft, start, end, wav
            )
    else:
        print(f"segmenting: {end - start:.1f} s in {segment_seconds:.0f} s chunks")
        parts = []
        cursor = start
        while cursor < end - 1e-6:
            high = min(cursor + segment_seconds, end)
            part = out.with_name(f"{out.stem}.part{len(parts) + 1:02d}.mp4")
            if render(
                episode,
                board,
                cues,
                part,
                size_name,
                draft,
                cursor,
                high,
                renderer_override,
                audio,
                0.0,
            ) != 0:
                raise SystemExit(f"FAIL: segment {cursor:.1f}-{high:.1f} s")
            parts.append(part)
            cursor = high
        _join(parts, out)

    video_seconds = runtime.probe_seconds(out)
    if video_seconds is None:
        raise SystemExit("FAIL: ffprobe could not read the rendered file")
    drift = abs(video_seconds - (end - start))
    print(
        f"video: {video_seconds:.2f} s   target: {end - start:.2f} s   drift: {drift:.3f} s"
    )
    if drift > DRIFT_LIMIT:
        print(f"FAIL: drift {drift:.3f} s exceeds {DRIFT_LIMIT} s")
        return 1
    print("verdict: duration matches the audio")
    return 0


def _render_procedural(
    episode: Path,
    board: dict,
    cues: list[dict],
    out: Path,
    size_name: str,
    draft: bool,
    start: float,
    end: float,
    wav: Path,
) -> None:
    """Draw every frame with Pillow and pipe raw RGB into ffmpeg."""
    ffmpeg, _ = runtime.require_ffmpeg()
    width, height = SIZES[size_name]
    if draft:
        width, height = width // 2 // 2 * 2, height // 2 // 2 * 2

    shots = [
        Shot(
            s["index"],
            s["start"],
            s["end"],
            s.get("scale", "wide"),
            s.get("motion", "static"),
        )
        for s in board["shots"]
    ]
    palette = board_palette(board)
    font_path = find_font()
    frames = max(1, int(round((end - start) * FPS)))

    out.parent.mkdir(parents=True, exist_ok=True)
    command = [
        ffmpeg,
        "-y",
        "-v",
        "error",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{width}x{height}",
        "-r",
        str(FPS),
        "-i",
        "-",
        "-ss",
        f"{start:.3f}",
        "-t",
        f"{end - start:.3f}",
        "-i",
        str(wav),
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "20" if not draft else "28",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "160k",
        "-movflags",
        "+faststart",
        "-shortest",
        str(out),
    ]
    process = subprocess.Popen(command, stdin=subprocess.PIPE)
    try:
        for index in range(frames):
            t = start + index / FPS
            image = frame(t, board, shots, cues, palette, (width, height), font_path)
            process.stdin.write(image.tobytes())
            if index and index % (FPS * 10) == 0:
                print(f"  {index / FPS:6.1f} / {end - start:.1f} s", file=sys.stderr)
    finally:
        process.stdin.close()
        code = process.wait()

    if code != 0:
        raise SystemExit(f"FAIL: ffmpeg exited {code}")
    print(f"OK: {out}  (procedural adapter)")


def stills(
    episode: Path,
    board: dict,
    cues: list[dict],
    times: list[float],
    size_name: str,
    draft: bool,
    renderer_override: str | None = None,
) -> int:
    width, height = SIZES[size_name]
    if draft:
        width, height = width // 2 // 2 * 2, height // 2 // 2 * 2
    palette = board_palette(board)
    out_dir = episode / "video" / "stills"
    out_dir.mkdir(parents=True, exist_ok=True)
    if renderer_override == "html" or (
        renderer_override is None and board.get("renderer") == "html"
    ):
        import html_renderer

        paths = html_renderer.render_stills(
            board, cues, times, (width, height), palette, out_dir
        )
        for path in paths:
            print(f"OK: {path}")
        print(f"\n{len(paths)} stills in {out_dir}. Open them before a full render.")
        return 0

    shots = [
        Shot(
            s["index"],
            s["start"],
            s["end"],
            s.get("scale", "wide"),
            s.get("motion", "static"),
        )
        for s in board["shots"]
    ]
    font_path = find_font()
    for t in times:
        image = frame(t, board, shots, cues, palette, (width, height), font_path)
        path = out_dir / f"still-{t:07.2f}.png"
        image.save(path)
        print(f"OK: {path}")
    print(f"\n{len(times)} stills in {out_dir}. Open them before a full render.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("episode", type=Path)
    parser.add_argument(
        "--plan", action="store_true", help="report only, render nothing"
    )
    parser.add_argument("--stills", help="comma separated seconds to dump as PNG")
    parser.add_argument("--draft", action="store_true", help="half resolution, fast")
    parser.add_argument("--out", type=Path, help="output MP4 path")
    parser.add_argument("--size", choices=sorted(SIZES), help="orientation override")
    parser.add_argument(
        "--range",
        nargs=2,
        type=float,
        metavar=("START", "END"),
        help="render only this slice, for segmented renders",
    )
    parser.add_argument("--no-install", action="store_true")
    parser.add_argument(
        "--renderer",
        choices=["auto", "procedural", "html"],
        help="adapter override; auto uses the storyboard's pick",
    )
    parser.add_argument(
        "--audio",
        type=Path,
        help="audio to mux; defaults to the mixed track, else the raw WAV",
    )
    parser.add_argument(
        "--segment-seconds",
        type=float,
        default=0.0,
        help="render at most this many seconds per pass, then join; 0 is one pass",
    )
    args = parser.parse_args()

    if not args.no_install:
        runtime.ensure_deps(install=False)

    board = load_storyboard(args.episode)
    cues = load_cues(args.episode)
    size_name = orientation(board, args.size)
    override = None if args.renderer in (None, "auto") else args.renderer

    if args.plan:
        return plan(args.episode, board, cues)
    if args.stills:
        times = [float(x) for x in args.stills.split(",") if x.strip()]
        return stills(args.episode, board, cues, times, size_name, args.draft, override)

    out = args.out or (args.episode / "video" / f"{args.episode.name}.mp4")
    start, end = args.range if args.range else (0.0, board["duration"])
    return render(
        args.episode,
        board,
        cues,
        out,
        size_name,
        args.draft,
        start,
        end,
        override,
        args.audio,
        args.segment_seconds,
    )


if __name__ == "__main__":
    sys.exit(main())
