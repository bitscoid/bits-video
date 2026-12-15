#!/usr/bin/env python3
"""Build a skeleton beat sheet whose cuts land in real speech pauses.

This script decides *when* a cut can happen, never *what* is on screen. It reads
`cues.json` (or silence detection when cues are absent), splits the WAV duration
into scenes at pauses, and writes `video/beats.json`. The agent then edits every
scene's intent, device, camera, transition, and caption.

Usage:
  python beats.py <episode-dir> [--min-shot 2.0] [--max-shot 6.0]
  python beats.py <episode-dir> --target 80 --force
  python beats.py <episode-dir> --dry-run

A cut is placed at the midpoint of a silence of at least `--min-pause` seconds.
If no pause exists inside the allowed window, the script cuts at the ideal time
and prints a warning; the agent can move it after reading the script.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

import runtime

FPS = 30
MIN_PAUSE = 0.28
TAG = re.compile(r"<[^>]{1,60}>")


def clean(text: str) -> str:
    """Drop ASR markers such as <short pause> and collapse whitespace."""
    return re.sub(r"\s+", " ", TAG.sub(" ", str(text or ""))).strip()


def wav_path(episode: Path) -> Path:
    wav = episode / "tts" / f"{episode.name}.wav"
    if wav.is_file():
        return wav
    candidates = sorted((episode / "tts").glob("*.wav"))
    if not candidates:
        raise SystemExit(f"FAIL: no WAV in {episode / 'tts'}")
    return candidates[0]


def slice_text(cue: dict, start: float, end: float) -> str:
    """The words of one cue that fall inside a scene, cut at word boundaries.

    Cues are sentence-level, so a long sentence can span several scenes. Slicing
    by time gives each scene its own words instead of repeating the whole sentence
    in every cut. The agent rewrites these anyway; this is only a first draft.
    """
    words = clean(cue.get("text", "")).split()
    low = float(cue.get("start", 0.0))
    high = float(cue.get("end", 0.0))
    if not words or high <= low:
        return ""
    left = max(start, low)
    right = min(end, high)
    if right <= left:
        return ""
    first = int(round(len(words) * (left - low) / (high - low)))
    last = int(round(len(words) * (right - low) / (high - low)))
    return " ".join(words[first:last])


def pause_candidates(cues: list[dict], min_pause: float) -> list[float]:
    """Midpoints of gaps between sentences, where a cut is invisible."""
    out: list[float] = []
    for previous, current in zip(cues, cues[1:]):
        gap = float(current["start"]) - float(previous["end"])
        if gap >= min_pause:
            out.append(round((float(previous["end"]) + float(current["start"])) / 2, 3))
    return out


def silence_candidates(wav: Path, min_pause: float) -> list[float]:
    """Midpoints of ffmpeg-detected silences, used when cues.json is absent."""
    ffmpeg = runtime.ffmpeg_path() or "ffmpeg"
    result = subprocess.run(
        [
            ffmpeg,
            "-hide_banner",
            "-i",
            str(wav),
            "-af",
            f"silencedetect=noise=-38dB:d={min_pause}",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
    )
    starts = [float(x) for x in re.findall(r"silence_start: ([0-9.]+)", result.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end: ([0-9.]+)", result.stderr)]
    return [round((start + end) / 2, 3) for start, end in zip(starts, ends)]


def build_scenes(
    duration: float,
    cues: list[dict],
    min_shot: float = 2.0,
    max_shot: float = 6.0,
    target: int = 0,
    candidates: list[float] | None = None,
) -> tuple[list[dict], list[str]]:
    """Split [0, duration] at pause candidates, respecting the shot bounds."""
    if duration <= 0:
        raise SystemExit("FAIL: duration must be positive")
    min_shot = max(0.5, float(min_shot))
    max_shot = max(min_shot + 0.2, float(max_shot))
    if target and target > 0:
        average = min(max(duration / target, min_shot), max_shot)
    else:
        average = (min_shot + max_shot) / 2
    pauses = sorted(
        candidates if candidates is not None else pause_candidates(cues, MIN_PAUSE)
    )
    cuts: list[float] = []
    warnings: list[str] = []
    cursor = 0.0

    while duration - cursor > max_shot:
        ideal = cursor + average
        window = [p for p in pauses if cursor + min_shot <= p <= cursor + max_shot]
        if window:
            cut = min(window, key=lambda p: abs(p - ideal))
        else:
            cut = min(max(ideal, cursor + min_shot), duration - 0.5)
            warnings.append(
                f"no pause in {cursor + min_shot:.2f}-{cursor + max_shot:.2f} s; "
                f"cut at {cut:.2f} s"
            )
        if cut >= duration - 0.5:
            break
        cuts.append(round(cut, 3))
        cursor = cut

    boundaries = [0.0, *cuts, round(duration, 3)]
    if len(boundaries) > 2 and boundaries[-1] - boundaries[-2] < min_shot:
        boundaries.pop(-2)

    scenes: list[dict] = []
    for index, (start, end) in enumerate(zip(boundaries, boundaries[1:])):
        parts = [
            slice_text(cue, start, end)
            for cue in cues
            if float(cue["start"]) < end and float(cue["end"]) > start
        ]
        text = clean(" ".join(part for part in parts if part))
        scenes.append(
            {
                "i": index,
                "start": round(start, 3),
                "end": round(end, 3),
                "intent": "",
                "caption": text,
                "device": "",
                "camera": "",
                "transition": "",
            }
        )
    return scenes, warnings


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("episode", type=Path, help="episode folder holding tts/*.wav")
    parser.add_argument("--min-shot", type=float, default=2.0)
    parser.add_argument("--max-shot", type=float, default=6.0)
    parser.add_argument(
        "--target", type=int, default=0, help="aim for this many scenes; 0 = natural"
    )
    parser.add_argument("--min-pause", type=float, default=MIN_PAUSE)
    parser.add_argument("--force", action="store_true", help="overwrite beats.json")
    parser.add_argument("--dry-run", action="store_true", help="print, write nothing")
    parser.add_argument("--no-install", action="store_true")
    args = parser.parse_args()

    if not args.no_install:
        runtime.ensure_deps(install=False)
    runtime.require_ffmpeg()

    episode = args.episode.resolve()
    wav = wav_path(episode)
    duration = runtime.probe_seconds(wav)
    if duration is None:
        raise SystemExit(f"FAIL: cannot read the duration of {wav}")

    cues_path = episode / "cues.json"
    cues: list[dict] = []
    source = "silence"
    candidates: list[float] = []
    if cues_path.is_file():
        payload = json.loads(cues_path.read_text(encoding="utf-8"))
        cues = payload.get("cues", [])
        source = "cues"
        candidates = [
            p for p in pause_candidates(cues, args.min_pause) if p < duration - 0.5
        ]
    if not candidates:
        candidates = [
            p for p in silence_candidates(wav, args.min_pause) if p < duration - 0.5
        ]
        source = "silence"

    scenes, warnings = build_scenes(
        duration,
        cues,
        args.min_shot,
        args.max_shot,
        args.target,
        candidates,
    )
    out = episode / "video" / "beats.json"
    payload = {
        "fps": FPS,
        "duration": round(duration, 3),
        "source": source,
        "scenes": scenes,
        "notes": (
            "Skeleton. Edit every scene's intent, device, camera, transition, "
            "and caption. Cuts may be moved if the script asks for a different rhythm."
        ),
    }

    print(f"episode: {episode.name}")
    print(f"duration: {duration:.1f} s   scenes: {len(scenes)}   cuts from: {source}")
    print()
    for scene in scenes:
        text = scene["caption"][:70]
        print(
            f"{scene['i']:3d}  {scene['start']:7.2f}  {scene['end']:7.2f}  "
            f"{scene['end'] - scene['start']:5.2f}  {text}"
        )
    for warning in warnings:
        print(f"WARN: {warning}")

    if args.dry_run:
        return 0
    if out.is_file() and not args.force:
        print(f"\nnote: {out} exists; pass --force to replace it")
        return 0
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"\nOK: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
