#!/usr/bin/env python3
"""Render one episode from the art its agent wrote, then prove it matches the WAV.

This is the production entry point. It knows nothing about a story's look: it
loads `video/direction.json`, `video/beats.json`, and `cues.json`, dispatches to
the engine named in the direction, muxes the WAV, and verifies duration, frame
count, and audio.

Usage:
  python pipeline.py <episode> --plan
  python pipeline.py <episode> --stills 2,8,15 --draft
  python pipeline.py <episode> --range 20 30 --out preview.mp4
  python pipeline.py <episode> --out ep01/video/ep01.mp4

A full render is refused until `video/approval.json` says the direction and the
proof stills were approved by the user. `--force` exists for tests, not for
skipping the conversation.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import runtime
from drivers import command, common, procedural, remotion, seek

ENGINES = {
    "seek": seek,
    "procedural": procedural,
    "remotion": remotion,
    "command": command,
}
FPS = 30
DRIFT_LIMIT = 0.3
CAPTIONS = {"word", "sentence"}


def load_json(path: Path, default=None):
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise SystemExit(f"FAIL: {path} is not valid JSON: {error}")


def wav_path(episode: Path) -> Path:
    wav = episode / "tts" / f"{episode.name}.wav"
    if wav.is_file():
        return wav
    candidates = sorted((episode / "tts").glob("*.wav"))
    if not candidates:
        raise SystemExit(f"FAIL: no WAV in {episode / 'tts'}")
    return candidates[0]


def pick_audio(episode: Path) -> Path:
    """Prefer the mixed track from music.py, else the raw narration."""
    mixed = episode / "video" / f"{episode.name}.wav"
    return mixed if mixed.is_file() else wav_path(episode)


def resolve_episode(episode: Path) -> tuple[str, str, str]:
    """Read <format>/<category>/<title>/epNN from the path, best effort."""
    parts = episode.resolve().parts
    if len(parts) >= 4 and re.fullmatch(r"ep\d+", parts[-1]):
        return parts[-4], parts[-3], parts[-2]
    return "", "", episode.name


def load_episode(episode: Path):
    direction = load_json(episode / "video" / "direction.json", {}) or {}
    beats = load_json(episode / "video" / "beats.json", {}) or {}
    cues_payload = load_json(episode / "cues.json", {}) or {}
    cues = cues_payload.get("cues", []) if isinstance(cues_payload, dict) else []
    wav = wav_path(episode)
    duration = runtime.probe_seconds(wav)
    if duration is None:
        duration = float(beats.get("duration") or cues_payload.get("duration") or 0.0)
    if duration <= 0:
        raise SystemExit(f"FAIL: cannot read the duration of {wav}")
    return direction, beats, cues, wav, float(duration)


def sync_problems(cues: list[dict], duration: float) -> list[str]:
    """A caption must never start before the audio that carries it."""
    problems: list[str] = []
    previous_end = -1.0
    for index, cue in enumerate(cues):
        start = float(cue.get("start", 0.0))
        end = float(cue.get("end", 0.0))
        if start < -0.001:
            problems.append(f"cue {index} starts before zero")
        if end <= start:
            problems.append(f"cue {index} has no duration")
        if end > duration + 0.05:
            problems.append(f"cue {index} ends past the audio")
        if start < previous_end - 0.001:
            problems.append(f"cue {index} overlaps the previous cue")
        previous_end = max(previous_end, end)
    return problems


def approval_state(episode: Path) -> tuple[bool, dict]:
    payload = load_json(episode / "video" / "approval.json", {}) or {}
    return bool(payload.get("approved")), payload


def orientation(size: tuple[int, int]) -> str:
    width, height = size
    if width > height:
        return "landscape"
    if height > width:
        return "portrait"
    return "square"


def validate(
    episode: Path, direction: dict, beats: dict, cues: list[dict], duration: float
) -> tuple[list[str], list[str]]:
    problems: list[str] = []
    warnings: list[str] = []

    if not direction:
        problems.append("video/direction.json is missing")
    engine = direction.get("engine")
    if engine not in ENGINES:
        problems.append(
            f"direction.engine is {engine!r}; expected one of {', '.join(ENGINES)}"
        )
    aspect = direction.get("aspect")
    aspect_size = None
    if not aspect:
        problems.append("direction.aspect is missing")
    else:
        try:
            aspect_size = common.parse_aspect(aspect)
        except SystemExit as error:
            problems.append(str(error).replace("FAIL: ", ""))

    # bits-narasi writes meta.json beside the script. When it is there, the frame
    # shape is already decided; the video stage only fills in the pixels.
    meta = load_json(episode / "meta.json", {}) or {}
    meta_aspect = meta.get("aspect")
    if not meta_aspect:
        problems.append(
            "meta.json is missing or has no aspect; every episode folder must "
            "carry meta.json written by bits-narasi"
        )
    ceiling = meta.get("ceiling")
    if isinstance(ceiling, (int, float)) and duration > ceiling + 0.5:
        warnings.append(
            f"the WAV runs {duration:.2f} s, past meta.json ceiling {ceiling} s; "
            "ask bits-narasi to split the episode"
        )
    if meta_aspect and aspect_size:
        try:
            expected = common.parse_aspect(meta_aspect)
        except SystemExit:
            warnings.append(f"meta.json aspect {meta_aspect!r} is not a usable ratio")
        else:
            if orientation(aspect_size) != orientation(expected):
                problems.append(
                    f"direction.aspect {aspect!r} is {orientation(aspect_size)} but "
                    f"meta.json says {meta_aspect!r} ({orientation(expected)}); "
                    "the episode folder decides the frame shape"
                )
            elif aspect_size != expected:
                warnings.append(
                    f"direction.aspect {aspect!r} differs from meta.json "
                    f"{meta_aspect!r}"
                )
    if not direction.get("concept"):
        warnings.append("direction.concept is empty; the visual idea is undocumented")
    if not direction.get("palette"):
        warnings.append("direction.palette is empty")
    caption = direction.get("caption")
    if caption not in CAPTIONS:
        problems.append(
            f"direction.caption is {caption!r}; captions are mandatory "
            "(word or sentence)"
        )
    if not direction.get("caption_style"):
        warnings.append(
            "direction.caption_style is empty; the caption look is undocumented"
        )

    path_format, path_category, _ = resolve_episode(episode)
    for key, expected in (("format", path_format), ("category", path_category)):
        recorded = direction.get(key)
        if recorded and expected and recorded != expected:
            warnings.append(
                f"direction.{key} is {recorded!r} but the path says {expected!r}"
            )

    if engine == "seek":
        entry = episode / "video" / direction.get("seek", {}).get("entry", "index.html")
        if not entry.is_file():
            problems.append(f"seek entry {entry} is missing")
    elif engine == "procedural":
        if not (episode / "video" / "scene.py").is_file():
            problems.append("video/scene.py is missing for the procedural engine")
    elif engine == "remotion":
        settings = direction.get("remotion", {})
        if not settings.get("composition"):
            problems.append("direction.remotion.composition is missing")
        project = episode / settings.get("dir", "video/remotion")
        if not (project / "package.json").is_file():
            problems.append(f"{project}/package.json is missing")
    elif engine == "command":
        if not direction.get("render", {}).get("command"):
            problems.append("direction.render.command is missing")

    scenes = beats.get("scenes", []) if isinstance(beats, dict) else []
    if not scenes:
        problems.append("video/beats.json has no scenes; run beats.py first")
    else:
        previous_end = 0.0
        for scene in scenes:
            start = float(scene.get("start", -1))
            end = float(scene.get("end", -1))
            if start < -0.001 or end > duration + 0.05:
                problems.append(
                    f"scene {scene.get('i', '?')} is outside the WAV "
                    f"({start:.2f}-{end:.2f})"
                )
            if end <= start:
                problems.append(f"scene {scene.get('i', '?')} has no duration")
            if start < previous_end - 0.001:
                problems.append(f"scene {scene.get('i', '?')} overlaps the previous")
            if abs(start - previous_end) > 0.05:
                warnings.append(
                    f"scene {scene.get('i', '?')} starts {start - previous_end:.2f} s "
                    "after the previous scene"
                )
            if not scene.get("intent"):
                warnings.append(f"scene {scene.get('i', '?')} has no intent")
            previous_end = max(previous_end, end)
        if abs(previous_end - duration) > 0.1:
            problems.append(
                f"scenes end at {previous_end:.2f} s, the WAV is {duration:.2f} s"
            )
    if beats.get("duration") is None:
        problems.append("beats.duration is missing; rerun beats.py")
    elif abs(float(beats["duration"]) - duration) > 0.1:
        problems.append(
            f"beats.duration is {float(beats['duration']):.2f} s, "
            f"the WAV is {duration:.2f} s"
        )
    if cues:
        problems.extend(sync_problems(cues, duration))
    else:
        problems.append("cues.json is empty; captions are mandatory and must be timed")

    if not approval_state(episode)[0]:
        warnings.append("video/approval.json is missing; full render will be refused")
    return problems, warnings


def _render_span(
    engine: str,
    episode: Path,
    direction: dict,
    beats: dict,
    cues: list[dict],
    out: Path,
    start: float,
    end: float,
    size: tuple[int, int],
    draft: bool,
) -> None:
    driver = ENGINES[engine]
    driver.render(episode, direction, beats, cues, out, start, end, size, draft)


def render_episode(
    episode: Path,
    direction: dict,
    beats: dict,
    cues: list[dict],
    wav: Path,
    duration: float,
    out: Path,
    start: float,
    end: float,
    draft: bool,
    engine_override: str | None,
    size_override: str | None,
    audio_override: Path | None,
    segment_seconds: float,
    force: bool,
) -> int:
    engine = engine_override or direction.get("engine")
    if engine not in ENGINES:
        raise SystemExit(
            f"FAIL: no engine selected. direction.engine is {engine!r}; "
            f"expected one of {', '.join(ENGINES)}"
        )
    size = common.parse_aspect(size_override or direction.get("aspect"), draft)
    start = max(0.0, start)
    end = min(duration, end)
    target = end - start
    if target <= 0:
        raise SystemExit("FAIL: empty render range")
    full = start <= 0.001 and abs(end - duration) <= 0.5
    if full and not draft and not force:
        approved, payload = approval_state(episode)
        if not approved:
            raise SystemExit(
                "FAIL: a full render needs video/approval.json with "
                '{"approved": true}. Show the direction and three stills to the '
                "user first, then write it. Use --force only for tests."
            )

    audio = audio_override or pick_audio(episode)
    if not audio.is_file():
        raise SystemExit(f"FAIL: audio {audio} not found")

    out.parent.mkdir(parents=True, exist_ok=True)
    video_only = out.with_name(f"{out.stem}.video.mp4")
    try:
        if segment_seconds and target > segment_seconds:
            parts: list[Path] = []
            cursor = start
            while cursor < end - 1e-6:
                high = min(cursor + segment_seconds, end)
                part = out.with_name(f"{out.stem}.part{len(parts) + 1:02d}.video.mp4")
                print(f"segment {cursor:.1f}-{high:.1f} s")
                _render_span(
                    engine,
                    episode,
                    direction,
                    beats,
                    cues,
                    part,
                    cursor,
                    high,
                    size,
                    draft,
                )
                parts.append(part)
                cursor = high
            common.join_video(parts, video_only)
        else:
            _render_span(
                engine,
                episode,
                direction,
                beats,
                cues,
                video_only,
                start,
                end,
                size,
                draft,
            )
        common.mux_audio(video_only, audio, out, start, target)
    finally:
        video_only.unlink(missing_ok=True)

    problems: list[str] = []
    seconds = runtime.probe_seconds(out)
    if seconds is None:
        problems.append("ffprobe cannot read the rendered file")
        seconds = 0.0
    drift = abs(seconds - target)
    if drift > DRIFT_LIMIT:
        problems.append(f"duration drift {drift:.3f} s exceeds {DRIFT_LIMIT} s")
    frames = common.probe_frames(out)
    expected = common.frames_for(target)
    if frames is not None and abs(frames - expected) > 2:
        problems.append(f"{frames} frames, expected {expected}")
    if not common.has_audio(out):
        problems.append("the rendered file has no audio stream")
    if full:
        problems.extend(sync_problems(cues, duration))

    print(f"video: {seconds:.2f} s   target: {target:.2f} s   drift: {drift:.3f} s")
    if frames is not None:
        print(f"frames: {frames}   expected: {expected}")
    if problems:
        for problem in problems:
            print(f"FAIL: {problem}")
        return 1
    print(f"OK: {out}  ({engine} engine)")
    print("verdict: duration and audio match the WAV")
    return 0


def stills_episode(
    episode: Path,
    direction: dict,
    beats: dict,
    cues: list[dict],
    times: list[float],
    size_override: str | None,
    draft: bool,
) -> int:
    engine = direction.get("engine")
    if engine not in ENGINES:
        raise SystemExit(
            f"FAIL: direction.engine is {engine!r}; expected one of {', '.join(ENGINES)}"
        )
    size = common.parse_aspect(size_override or direction.get("aspect"), draft)
    out_dir = episode / "video" / "stills"
    paths = ENGINES[engine].stills(
        episode, direction, beats, cues, times, size, out_dir, draft
    )
    for path in paths:
        print(f"OK: {path}")
    print(f"\n{len(paths)} stills in {out_dir}. Open them before a full render.")
    return 0


def plan(
    episode: Path, direction: dict, beats: dict, cues: list[dict], duration: float
) -> int:
    fmt, category, title = resolve_episode(episode)
    engine = direction.get("engine", "?")
    approved, payload = approval_state(episode)
    print(f"episode: {title}   format: {fmt or '?'}   category: {category or '?'}")
    meta = load_json(episode / "meta.json", {}) or {}
    if meta:
        print(
            f"meta: mode {meta.get('mode', '?')}   aspect {meta.get('aspect', '?')}   "
            f"ceiling {meta.get('ceiling', '?')} s"
        )
    print(f"duration: {duration:.2f} s   aspect: {direction.get('aspect', '?')}")
    print(f"engine: {engine}   approved: {'yes' if approved else 'no'}")
    if direction.get("why"):
        print(f"why: {direction['why']}")
    scenes = beats.get("scenes", []) if isinstance(beats, dict) else []
    print(f"scenes: {len(scenes)}   cues: {len(cues)}")
    print()
    for scene in scenes:
        text = str(scene.get("caption") or scene.get("intent") or "")[:70]
        print(
            f"{scene.get('i', '?'):3}  {float(scene.get('start', 0)):7.2f}  "
            f"{float(scene.get('end', 0)):7.2f}  "
            f"{float(scene.get('end', 0)) - float(scene.get('start', 0)):5.2f}  {text}"
        )
    problems, warnings = validate(episode, direction, beats, cues, duration)
    print()
    for warning in warnings:
        print(f"WARN: {warning}")
    for problem in problems:
        print(f"FAIL: {problem}")
    if not problems:
        print("OK: direction, beats, and cues are consistent")
    return 1 if problems else 0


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
    parser.add_argument("--size", help="aspect override, e.g. 16:9 or 1080x1920")
    parser.add_argument(
        "--range",
        nargs=2,
        type=float,
        metavar=("START", "END"),
        help="render only this slice, for proof clips",
    )
    parser.add_argument(
        "--engine",
        choices=["auto", *ENGINES],
        default="auto",
        help="override the engine recorded in direction.json",
    )
    parser.add_argument(
        "--audio", type=Path, help="audio to mux; defaults to mixed WAV"
    )
    parser.add_argument(
        "--segment-seconds",
        type=float,
        default=0.0,
        help="render at most this many seconds per pass, then join; 0 is one pass",
    )
    parser.add_argument("--force", action="store_true", help="bypass the approval gate")
    parser.add_argument("--no-install", action="store_true")
    args = parser.parse_args()

    if not args.no_install:
        runtime.ensure_deps(install=False)
    runtime.require_ffmpeg()

    episode = args.episode.resolve()
    direction, beats, cues, wav, duration = load_episode(episode)
    engine_override = None if args.engine == "auto" else args.engine

    if args.plan:
        return plan(episode, direction, beats, cues, duration)

    if not direction:
        raise SystemExit(
            f"FAIL: {episode / 'video' / 'direction.json'} is missing. "
            "Write the episode's visual direction first; the skill has no template."
        )
    if not beats:
        raise SystemExit(
            f"FAIL: {episode / 'video' / 'beats.json'} is missing. "
            f"Run: python scripts/beats.py {episode}"
        )

    problems, warnings = validate(episode, direction, beats, cues, duration)
    for warning in warnings[:10]:
        print(f"WARN: {warning}")
    if len(warnings) > 10:
        print(f"WARN: ... {len(warnings) - 10} more warnings")
    if problems:
        for problem in problems:
            print(f"FAIL: {problem}")
        raise SystemExit(
            "FAIL: direction, beats, or cues are inconsistent; nothing was rendered"
        )

    if args.stills:
        times = [float(value) for value in args.stills.split(",") if value.strip()]
        return stills_episode(
            episode, direction, beats, cues, times, args.size, args.draft
        )

    start, end = args.range if args.range else (0.0, duration)
    if args.out:
        out = args.out
    elif args.range:
        out = episode / "video" / f"preview-{start:.0f}-{end:.0f}.mp4"
    else:
        out = episode / "video" / f"{episode.name}.mp4"

    return render_episode(
        episode,
        direction,
        beats,
        cues,
        wav,
        duration,
        out,
        start,
        end,
        args.draft,
        engine_override,
        args.size,
        args.audio,
        args.segment_seconds,
        args.force,
    )


if __name__ == "__main__":
    sys.exit(main())
