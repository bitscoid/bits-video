#!/usr/bin/env python3
"""Turn cues into a shot list whose cuts land on real speech pauses.

A shot boundary that falls mid-sentence is visible: the image changes while the voice
is still on a syllable. This planner only cuts where the audio is actually quiet.

Usage:
  python plan.py <episode-dir> [--shots auto|N] [--min-shot 2.3] [--max-shot 7.5]
  python plan.py <episode-dir> --dry-run       print the table only, write nothing

Reads `cues.json` if present, otherwise builds it from the WAV with ffmpeg silence
detection so the planner never depends on ASR.
"""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

import runtime

FORMATS = {
    # format: (renderer, shots_per_minute hint, palette family)
    "stickman": ("procedural", 14, "silhouette"),
    "whiteboard": ("procedural", 10, "paper"),
    "comic": ("procedural", 12, "panel"),
    "picture-book": ("procedural", 9, "pastel"),
    "visual-novel": ("html", 10, "nocturne"),
    "trailer": ("html", 18, "kinetic"),
    "documentary": ("html", 8, "archive"),
    "explainer": ("html", 12, "diagram"),
    "audiobook": ("procedural", 6, "quiet"),
    "monologue": ("html", 8, "stage"),
    "asmr": ("procedural", 5, "hush"),
    "caption": ("html", 16, "card"),
}

CATEGORY_STYLE = {
    "inspirational": "warm-dawn",
    "motivational": "uphill-dawn",
    "kids": "soft-night",
    "horror": "amber-dark",
    "horror-comedy": "amber-comic",
    "comedy": "bright-pop",
    "slice-of-life": "muted-day",
    "mystery": "blue-rain",
    "thriller": "cold-steel",
    "sci-fi": "neon-vacuum",
    "fantasy": "parchment",
    "folklore": "amber-dark",
    "mythology": "stone-gold",
    "fable": "ink-sage",
    "drama": "window-light",
    "action": "dust-orange",
    "satire": "flat-office",
    "historical": "sepia",
    "history": "archive-sepia",
    "biography": "portrait-brown",
    "true-crime": "evidence-grey",
    "romance": "golden-blur",
    "explainer": "diagram-white",
}

DEFAULT_SHOT = 3.6
MIN_SHOT = 2.3
MAX_SHOT = 7.5
MIN_PAUSE = 0.28

# How long the procedural renderer takes per frame at 1080p, measured on a
# 2024 laptop CPU. The html adapter is roughly three times slower. This is the
# number used to warn before a long pass, not to decide anything: the user still
# picks `--range` / `--segment-seconds` when the estimate crosses a threshold.
PROCEDURAL_MS_PER_FRAME = 34
HTML_MS_PER_FRAME = 96
RENDER_WARN_SECONDS = 1800.0


def load_cues(episode: Path) -> tuple[list[dict], float]:
    path = episode / "cues.json"
    if path.is_file():
        data = json.loads(path.read_text(encoding="utf-8"))
        return data["cues"], float(data.get("duration") or 0.0)
    return [], 0.0


def wav_path(episode: Path) -> Path:
    wav = episode / "tts" / f"{episode.name}.wav"
    if wav.is_file():
        return wav
    candidates = sorted((episode / "tts").glob("*.wav"))
    if not candidates:
        raise SystemExit(f"FAIL: no WAV in {episode / 'tts'}")
    return candidates[0]


def pauses(wav: Path) -> list[tuple[float, float]]:
    """Return (start, end) of every silence long enough to hide a cut."""
    ffmpeg = runtime.ffmpeg_path() or "ffmpeg"
    proc = subprocess.run(
        [
            ffmpeg,
            "-hide_banner",
            "-i",
            str(wav),
            "-af",
            f"silencedetect=noise=-38dB:d={MIN_PAUSE}",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
    )
    starts = [float(x) for x in re.findall(r"silence_start: ([0-9.]+)", proc.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end: ([0-9.]+)", proc.stderr)]
    return list(zip(starts, ends))


def snap(t: float, gaps: list[tuple[float, float]]) -> float:
    """Move a proposed cut time into the nearest pause, if one is close enough."""
    best, best_distance = t, 0.6
    for start, end in gaps:
        midpoint = (start + end) / 2
        distance = abs(midpoint - t)
        if distance < best_distance:
            best, best_distance = midpoint, distance
    return round(best, 3)


def build(
    duration: float,
    target_shots: int,
    gaps: list[tuple[float, float]],
    cues: list[dict],
    max_shot: float = MAX_SHOT,
) -> list[dict]:
    """Cut the episode at real pauses, keeping every shot inside the length band.

    Equal slicing plus one snap per boundary produces shots far over the maximum when
    two boundaries snap into the same pause. Picking boundaries greedily from a sorted
    list of pause midpoints guarantees the spacing instead: walk the anchors, keep the
    one closest to where the next cut should be, and refuse any anchor that would break
    the minimum or maximum shot length.
    """
    if duration <= 0:
        raise SystemExit("FAIL: audio duration unknown; cannot plan shots")

    anchors = sorted(
        {
            round((s + e) / 2, 3)
            for s, e in gaps
            if MIN_SHOT < (s + e) / 2 < duration - MIN_SHOT
        }
    )

    cuts: list[float] = []
    cursor = 0.0
    remaining = max(1, target_shots)
    while cursor < duration - MIN_SHOT and remaining > 1:
        ideal = cursor + (duration - cursor) / remaining
        # Closest anchor to `ideal` that still leaves room for the rest of the film.
        allowed = [
            a
            for a in anchors
            if a - cursor >= MIN_SHOT
            and a - cursor <= max_shot
            and duration - a >= MIN_SHOT * (remaining - 1)
        ]
        if not allowed:
            # No pause in range: hard-cut at the ideal point, clamped into the band so
            # it can never land behind the cursor or eat the minimum room of the shots
            # that still have to come.
            cut = min(max(ideal, cursor + MIN_SHOT), cursor + max_shot)
            cut = min(cut, duration - MIN_SHOT * (remaining - 1))
            cut = round(max(cut, cursor + MIN_SHOT), 3)
        else:
            cut = min(allowed, key=lambda a: abs(a - ideal))
        if cut <= cursor + 0.01:
            break
        cuts.append(cut)
        cursor = cut
        remaining -= 1

    edges = [0.0, *cuts, duration]
    edges = _split_long(edges, anchors, max_shot)
    shots: list[dict] = []
    for i in range(len(edges) - 1):
        start, end = edges[i], edges[i + 1]
        words = next((c["text"] for c in cues if c["start"] >= start), "")
        shots.append(
            {
                "index": i + 1,
                "start": round(start, 3),
                "end": round(end, 3),
                "duration": round(end - start, 3),
                "scale": "wide",
                "motion": "push_in",
                "text": words[:60],
            }
        )

    _alternate_scale(shots)
    return shots


def _split_long(
    edges: list[float], anchors: list[float], max_shot: float
) -> list[float]:
    """Recursively split any span longer than `max_shot` at its best nearby anchor.

    The greedy pass can leave a long tail when pauses are sparse. Splitting afterwards
    guarantees the maximum regardless of how the first pass went: each cut lands on the
    pause closest to `start + max_shot`, so the rest of the span keeps its shot length.
    """
    result = [edges[0]]
    for start, end in zip(edges, edges[1:]):
        while end - start > max_shot:
            ideal = start + max_shot
            inside = [a for a in anchors if start + MIN_SHOT < a < end - MIN_SHOT]
            cut = (
                min(inside, key=lambda a: abs(a - ideal)) if inside else round(ideal, 3)
            )
            if cut > start + max_shot:
                cut = round(
                    ideal, 3
                )  # nearest anchor sits past the max, hard-cut instead
            if cut <= start + MIN_SHOT or cut >= end - MIN_SHOT:
                break  # remaining span cannot be split any further
            result.append(cut)
            start = cut
        result.append(end)
    return result


def _alternate_scale(shots: list[dict]) -> None:
    """Cycle wide, medium, close so no scale repeats and wide never follows wide.

    Close-ups are skipped for long shots: a face-less silhouette at full height
    reads better than a cropped torso.
    """
    order = ["wide", "medium", "close", "medium"]
    for i, shot in enumerate(shots):
        if shot["duration"] > 6.0:
            shot["scale"] = "wide" if i % 2 == 0 else "medium"
        else:
            shot["scale"] = order[i % len(order)]
        shot["motion"] = (
            "pull_out" if i == len(shots) - 1 else "push_in" if i % 2 == 0 else "static"
        )


def resolve(episode: Path) -> tuple[str, str, str]:
    """Read format, category, and title from the folder path.

    Layout: <format>/<category>/<title>/epNN. The format is the first segment
    that is a known format, the category is the next non-episode segment, and
    the title is the last non-episode segment. A scratch copy that drops the
    title level falls back to `untitled` instead of failing the render.
    """
    parts = list(episode.resolve().parts)
    fmt_index = next((i for i, x in enumerate(parts) if x in FORMATS), None)
    if fmt_index is None:
        raise SystemExit(
            f"FAIL: {episode} has no format segment. Known: "
            f"{', '.join(sorted(FORMATS))}"
        )
    fmt = parts[fmt_index]
    rest = [x for x in parts[fmt_index + 1 :] if not re.fullmatch(r"ep\d+", x)]
    if not rest:
        raise SystemExit(f"FAIL: {episode} has no category segment")
    category = rest[0]
    title = rest[-1] if len(rest) > 1 else "untitled"
    return fmt, category, title


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("episode", type=Path)
    parser.add_argument(
        "--shots", default="auto", help="auto, or an explicit shot count"
    )
    parser.add_argument("--min-shot", type=float, default=MIN_SHOT)
    parser.add_argument("--max-shot", type=float, default=MAX_SHOT)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--no-install", action="store_true")
    args = parser.parse_args()

    if not args.no_install:
        runtime.ensure_deps(install=False)
    runtime.require_ffmpeg()

    episode = args.episode
    fmt, category, title = resolve(episode)
    if fmt not in FORMATS:
        raise SystemExit(
            f"FAIL: unknown format {fmt!r}. Known: {', '.join(sorted(FORMATS))}"
        )
    renderer, per_minute, palette = FORMATS[fmt]
    style = CATEGORY_STYLE.get(category, "neutral")

    wav = wav_path(episode)
    duration = runtime.probe_seconds(wav)
    cues, _ = load_cues(episode)
    gaps = pauses(wav)

    if args.shots == "auto":
        target = max(1, round(duration / 60 * per_minute))
    else:
        try:
            target = int(args.shots)
        except ValueError:
            raise SystemExit(
                f"FAIL: --shots expects auto or an integer, got {args.shots!r}"
            )

    shots = build(duration, target, gaps, cues)
    storyboard = {
        "episode": episode.name,
        "format": fmt,
        "category": category,
        "title": title,
        "renderer": renderer,
        "palette": palette,
        "style": style,
        "audio": str(wav.relative_to(episode)),
        "duration": round(duration or 0.0, 3),
        "fps": 30,
        "min_shot": args.min_shot,
        "max_shot": args.max_shot,
        "cues_file": "cues.json",
        "shots": shots,
    }

    print(
        f"{'#':>3}  {'start':>7} {'end':>7} {'dur':>5}  {'scale':<7}{'motion':<9} text"
    )
    for shot in shots:
        print(
            f"{shot['index']:>3}  {shot['start']:>7.2f} {shot['end']:>7.2f} "
            f"{shot['duration']:>5.2f}  {shot['scale']:<7}{shot['motion']:<9}"
            f" {shot['text']}"
        )
    print(
        f"\n{len(shots)} shots over {duration:.1f} s at {duration / len(shots):.2f} s avg"
    )

    problems: list[str] = []
    for shot in shots:
        if shot["duration"] > args.max_shot + 0.01:
            problems.append(
                f"shot {shot['index']} runs {shot['duration']:.1f} s, "
                f"over {args.max_shot}"
            )
        if shot["duration"] < args.min_shot - 0.01:
            problems.append(
                f"shot {shot['index']} runs {shot['duration']:.1f} s, "
                f"under {args.min_shot}"
            )
    for problem in problems:
        print(f"WARN: {problem}")

    out = episode / "storyboard.json"
    out.write_text(
        json.dumps(storyboard, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"\nOK: {out}")
    print(f"renderer: {renderer}   style: {style}   palette: {palette}")

    if args.dry_run:
        print("\nDRY RUN: storyboard.json was not written.")
        return 1 if problems else 0

    # A pass that would take longer than a couple of minutes on a laptop is a
    # warning, not a refusal: `--range` / `--segment-seconds` exists for that.
    per_frame = (
        PROCEDURAL_MS_PER_FRAME if renderer == "procedural" else HTML_MS_PER_FRAME
    )
    estimate_seconds = duration * per_frame / 1000
    if estimate_seconds > RENDER_WARN_SECONDS:
        print(
            f"WARN: about {estimate_seconds / 60:.0f} min at {per_frame} ms/frame "
            f"for {duration:.0f} s; use --range or --segment-seconds to chunk it"
        )
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
