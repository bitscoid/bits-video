#!/usr/bin/env python3
"""Prove the rendered episode moves, stays in sync, and is not a slideshow.

Nothing here judges taste. It measures the things a template cannot fake:

- duration and frame count against the WAV;
- an audio stream that is present;
- every scene changes in the top 62% of the frame (so a moving caption alone
  does not count as motion);
- optionally, two renders of the same two seconds are frame-identical;
- optionally, the direction is not a near-copy of a sibling episode;
- a contact sheet for the visual review.

Usage:
  python check.py <episode>
  python check.py <episode> --determinism --novelty --sheet
  python check.py <episode> --json
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import runtime
from drivers import common

import pipeline

W, H = 160, 90
CROP = "crop=iw:ih*0.62:0:0"


def _grab(video: Path, t: float, crop: bool = True) -> bytes:
    ffmpeg, _ = runtime.require_ffmpeg()
    filters = f"{CROP}," if crop else ""
    filters += f"scale={W}:{H},format=gray"
    result = subprocess.run(
        [
            ffmpeg,
            "-v",
            "error",
            "-ss",
            f"{t:.3f}",
            "-i",
            str(video),
            "-frames:v",
            "1",
            "-vf",
            filters,
            "-f",
            "rawvideo",
            "-",
        ],
        capture_output=True,
    )
    return result.stdout


def mean_abs_diff(a: bytes, b: bytes) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    return sum(abs(x - y) for x, y in zip(a, b)) / len(a)


def _luma(video: Path, t: float) -> float:
    ffmpeg, _ = runtime.require_ffmpeg()
    result = subprocess.run(
        [
            ffmpeg,
            "-v",
            "error",
            "-ss",
            f"{t:.3f}",
            "-i",
            str(video),
            "-frames:v",
            "1",
            "-vf",
            "crop=iw:ih*0.30:0:ih*0.70,scale=80:45,format=gray",
            "-f",
            "rawvideo",
            "-",
        ],
        capture_output=True,
    )
    data = result.stdout
    return sum(data) / len(data) if data else 0.0


def motion_report(
    video: Path,
    scenes: list[dict],
    threshold: float,
    window: float | None = None,
    offset: float = 0.0,
) -> tuple[list[dict], list[str]]:
    results: list[dict] = []
    failures: list[str] = []
    for scene in scenes:
        start = float(scene.get("start", 0))
        end = float(scene.get("end", 0))
        if window is not None and (end <= offset or start >= offset + window):
            continue
        duration = end - start
        if duration < 0.5:
            results.append(
                {
                    "i": scene.get("i"),
                    "start": start,
                    "end": end,
                    "diff": None,
                    "note": "too short to sample",
                }
            )
            continue
        pad = min(0.35, duration * 0.2)
        first, last = start + pad - offset, end - pad - offset
        if last - first < 0.2:
            first, last = start + 0.1 - offset, end - 0.1 - offset
        limit = (window - 0.05) if window is not None else None
        if limit is not None:
            first = max(0.0, min(first, limit))
            last = max(0.0, min(last, limit))
        if last - first < 0.1:
            results.append(
                {
                    "i": scene.get("i"),
                    "start": start,
                    "end": end,
                    "diff": None,
                    "note": "outside the proof clip",
                }
            )
            continue
        a, b = _grab(video, first), _grab(video, last)
        if not a or not b:
            failures.append(
                f"scene {scene.get('i', '?')} could not be sampled "
                f"({first:.2f}-{last:.2f} s)"
            )
            continue
        diff = mean_abs_diff(a, b)
        results.append(
            {"i": scene.get("i"), "start": start, "end": end, "diff": round(diff, 3)}
        )
        if diff < threshold:
            failures.append(
                f"scene {scene.get('i', '?')} moves too little "
                f"({diff:.3f} < {threshold:.3f}) in the top 62%"
            )
    return results, failures


def _framemd5(path: Path) -> str:
    ffmpeg, _ = runtime.require_ffmpeg()
    result = subprocess.run(
        [
            ffmpeg,
            "-v",
            "error",
            "-i",
            str(path),
            "-map",
            "0:v:0",
            "-f",
            "framemd5",
            "-",
        ],
        capture_output=True,
        text=True,
    )
    return result.stdout


def determinism_report(
    episode: Path,
    direction: dict,
    beats: dict,
    cues: list[dict],
    wav: Path,
    duration: float,
) -> tuple[bool, str]:
    if duration < 4:
        return True, "skipped (episode under 4 s)"
    start = round(duration * 0.25, 3)
    end = min(start + 2.0, duration)
    with tempfile.TemporaryDirectory(prefix="bits-check-") as tmp:
        first = Path(tmp) / "a.mp4"
        second = Path(tmp) / "b.mp4"
        for path in (first, second):
            code = pipeline.render_episode(
                episode,
                direction,
                beats,
                cues,
                wav,
                duration,
                path,
                start,
                end,
                True,
                None,
                None,
                None,
                0.0,
                True,
            )
            if code != 0:
                return False, "render failed while testing determinism"
        same = _framemd5(first) == _framemd5(second)
        return (
            same,
            f"two renders of {start:.1f}-{end:.1f} s are {'identical' if same else 'different'}",
        )


def contact_sheet(video: Path, out: Path, duration: float, count: int = 16) -> Path:
    from PIL import Image

    ffmpeg, _ = runtime.require_ffmpeg()
    with tempfile.TemporaryDirectory(prefix="bits-sheet-") as tmp:
        frames: list[Image.Image] = []
        for index in range(count):
            t = duration * (index + 0.5) / count
            path = Path(tmp) / f"{index:02d}.png"
            subprocess.run(
                [
                    ffmpeg,
                    "-v",
                    "error",
                    "-ss",
                    f"{t:.3f}",
                    "-i",
                    str(video),
                    "-frames:v",
                    "1",
                    "-vf",
                    "scale=320:-2",
                    str(path),
                ],
                check=True,
            )
            if path.is_file():
                frames.append(Image.open(path).convert("RGB"))
        if not frames:
            raise SystemExit("FAIL: could not extract frames for the contact sheet")
        width = max(image.width for image in frames)
        height = max(image.height for image in frames)
        columns = 4
        rows = (len(frames) + columns - 1) // columns
        sheet = Image.new("RGB", (columns * width, rows * height), (12, 12, 12))
        for index, image in enumerate(frames):
            sheet.paste(image, ((index % columns) * width, (index // columns) * height))
        out.parent.mkdir(parents=True, exist_ok=True)
        sheet.save(out)
    return out


def _tokens(direction: dict) -> set[str]:
    values = []
    palette = direction.get("palette", {})
    if isinstance(palette, dict):
        values.extend(str(value).lower() for value in palette.values())
    devices = direction.get("devices", [])
    if isinstance(devices, list):
        values.extend(str(value).lower() for value in devices)
    typography = direction.get("type", {})
    if isinstance(typography, dict):
        values.extend(str(value).lower() for value in typography.values())
    values.append(str(direction.get("engine", "")).lower())
    return {value for value in values if value and value not in {"none", ""}}


def novelty_report(episode: Path, direction: dict) -> list[str]:
    current = _tokens(direction)
    if len(current) < 4:
        return []
    category = episode.parent.parent
    warnings: list[str] = []
    for path in sorted(category.glob("*/ep*/video/direction.json")):
        if path == episode / "video" / "direction.json":
            continue
        try:
            other = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        other_tokens = _tokens(other)
        if not other_tokens:
            continue
        overlap = len(current & other_tokens) / max(1, len(current | other_tokens))
        if overlap > 0.7:
            warnings.append(
                f"{path.parent.parent.parent.name}/{path.parent.parent.name} is "
                f"{overlap:.0%} similar in palette/type/devices; consider a "
                "different direction"
            )
    return warnings


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("episode", type=Path)
    parser.add_argument("--video", type=Path, help="default: video/<episode>.mp4")
    parser.add_argument("--threshold", type=float, default=0.30)
    parser.add_argument(
        "--offset",
        type=float,
        default=0.0,
        help="seconds into the episode where a proof clip starts",
    )
    parser.add_argument("--determinism", action="store_true")
    parser.add_argument("--novelty", action="store_true")
    parser.add_argument(
        "--sheet", action="store_true", help="write video/contact-sheet.png"
    )
    parser.add_argument("--json", action="store_true", help="machine-readable result")
    args = parser.parse_args()

    runtime.require_ffmpeg()
    episode = args.episode.resolve()
    direction, beats, cues, wav, duration = pipeline.load_episode(episode)
    video = args.video or (episode / "video" / f"{episode.name}.mp4")
    if not video.is_file():
        raise SystemExit(f"FAIL: {video} not found")

    failures: list[str] = []
    warnings: list[str] = []
    seconds = runtime.probe_seconds(video)
    if seconds is None:
        failures.append("ffprobe cannot read the video")
        seconds = 0.0
    partial = args.video is not None and abs(seconds - duration) > 1.0
    drift = abs(seconds - duration)
    if partial:
        print(
            f"NOTE: proof clip of {seconds:.2f} s; the WAV is {duration:.2f} s. "
            "Drift, sync, and full-length frame checks are skipped."
        )
    else:
        if drift > pipeline.DRIFT_LIMIT:
            failures.append(f"duration drift {drift:.3f} s")
        failures.extend(pipeline.sync_problems(cues, duration))
    frames = common.probe_frames(video)
    expected = common.frames_for(seconds)
    if frames is not None and abs(frames - expected) > 2:
        failures.append(f"{frames} frames, expected about {expected}")
    if not common.has_audio(video):
        failures.append("no audio stream")

    scenes = beats.get("scenes", []) if isinstance(beats, dict) else []
    motion, motion_failures = motion_report(
        video,
        scenes,
        args.threshold,
        window=seconds if partial else None,
        offset=args.offset,
    )
    failures.extend(motion_failures)
    for item in motion:
        if item["diff"] is not None and item["diff"] < args.threshold * 1.5:
            warnings.append(
                f"scene {item['i']} is close to the motion floor ({item['diff']})"
            )

    if direction.get("caption") not in {None, "", "none"} and scenes:
        middle = scenes[len(scenes) // 2]
        sample_t = (float(middle.get("start", 0)) + float(middle.get("end", 0))) / 2
        luma = _luma(video, sample_t)
        if luma > 150:
            warnings.append(
                f"bottom band is bright at {sample_t:.1f} s (mean luma {luma:.0f}); "
                "check caption contrast"
            )

    deterministic = None
    if args.determinism:
        deterministic, note = determinism_report(
            episode, direction, beats, cues, wav, duration
        )
        if not deterministic:
            failures.append(f"determinism: {note}")
        else:
            print(f"determinism: {note}")

    if args.novelty:
        novelty = novelty_report(episode, direction)
        warnings.extend(novelty)

    sheet = None
    if args.sheet:
        sheet = contact_sheet(
            video, episode / "video" / "contact-sheet.png", min(duration, seconds)
        )
        print(f"sheet: {sheet}")

    result = {
        "episode": episode.name,
        "duration": round(seconds, 3),
        "wav_duration": round(duration, 3),
        "frames": frames,
        "scenes": len(scenes),
        "motion": motion,
        "determinism": deterministic,
        "failures": failures,
        "warnings": warnings,
    }
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(
            f"duration: {seconds:.2f} s   WAV: {duration:.2f} s   drift: {drift:.3f} s"
        )
        print(f"scenes: {len(scenes)}   motion floor: {args.threshold}")
        for failure in failures:
            print(f"FAIL: {failure}")
        for warning in warnings:
            print(f"WARN: {warning}")
        if not failures:
            print("OK: duration, audio, captions, and scene motion passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
