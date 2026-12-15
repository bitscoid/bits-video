#!/usr/bin/env python3
"""Command driver: let the episode call any renderer that fits the piece.

This is the escape hatch for Hyperframes, ffmpeg filter graphs, an After Effects
export, or a tool that does not exist yet. The episode names the command; the
skill only runs it and verifies the result.

Direction fields:

    "render": {
      "cwd": "video",
      "command": ["npx", "hyperframes", "render", ".", "--out", "{out}"],
      "still_command": ["...", "{out}"]
    }

Placeholders: {episode} {out} {start} {end} {duration} {width} {height}
{fps} {draft} {time} {frame}. `still_command` gets {time} and {frame}; the
others are also available. Commands must write the file named by `{out}`.
"""

from __future__ import annotations

import shlex
import subprocess
import tempfile
from pathlib import Path

import runtime
from . import common


def _expand(spec: dict, key: str, values: dict) -> list[str]:
    command = spec.get(key)
    if not command:
        raise SystemExit(f"FAIL: direction.render.{key} is required for this command")
    if isinstance(command, str):
        command = shlex.split(command)
    return [str(part).format(**values) for part in command]


def _base_values(
    episode: Path,
    out: Path,
    start: float,
    end: float,
    size: tuple[int, int],
    draft: bool,
) -> dict:
    return {
        "episode": str(episode.resolve()),
        "out": str(out.resolve()),
        "start": f"{start:.3f}",
        "end": f"{end:.3f}",
        "duration": f"{end - start:.3f}",
        "width": size[0],
        "height": size[1],
        "fps": common.FPS,
        "draft": "1" if draft else "0",
    }


def _cwd(episode: Path, spec: dict) -> Path:
    cwd = (episode / spec.get("cwd", "video")).resolve()
    if not cwd.is_dir():
        raise SystemExit(f"FAIL: render cwd {cwd} not found")
    return cwd


def render(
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
    spec = direction.get("render", {})
    values = _base_values(episode, out, start, end, size, draft)
    command = _expand(spec, "command", values)
    out.parent.mkdir(parents=True, exist_ok=True)
    common.run(command, cwd=_cwd(episode, spec), timeout=7200, label="command render")
    if not out.is_file():
        raise SystemExit(
            f"FAIL: render.command finished but did not write {out}. "
            "Use {out} in the command."
        )


def stills(
    episode: Path,
    direction: dict,
    beats: dict,
    cues: list[dict],
    times: list[float],
    size: tuple[int, int],
    out_dir: Path,
    draft: bool,
) -> list[Path]:
    spec = direction.get("render", {})
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    if not spec.get("still_command"):
        # No dedicated still command: render a quarter second around each time
        # and pull one frame out. Slower, but every command engine can proof.
        duration = float(beats.get("duration") or 0.0)
        if duration <= 0:
            raise SystemExit("FAIL: beats.duration is missing")
        ffmpeg, _ = runtime.require_ffmpeg()
        with tempfile.TemporaryDirectory(prefix="bits-command-still-") as tmp:
            for t in times:
                start = max(0.0, min(t, duration - 0.25))
                end = min(duration, start + 0.25)
                clip = Path(tmp) / f"still-{t:07.2f}.mp4"
                render(episode, direction, beats, cues, clip, start, end, size, draft)
                path = out_dir / f"still-{t:07.2f}.png"
                result = subprocess.run(
                    [
                        ffmpeg,
                        "-y",
                        "-v",
                        "error",
                        "-ss",
                        "0",
                        "-i",
                        str(clip),
                        "-frames:v",
                        "1",
                        str(path),
                    ],
                    capture_output=True,
                )
                if result.returncode != 0 or not path.is_file():
                    raise SystemExit(f"FAIL: could not extract a still at {t:.2f} s")
                written.append(path)
        return written

    for t in times:
        path = out_dir / f"still-{t:07.2f}.png"
        values = _base_values(
            episode,
            path,
            t,
            min(t + 1.0, float(beats.get("duration") or t + 1.0)),
            size,
            draft,
        )
        values["time"] = f"{t:.3f}"
        values["frame"] = int(round(t * common.FPS))
        command = _expand(spec, "still_command", values)
        common.run(command, cwd=_cwd(episode, spec), timeout=600, label="command still")
        if not path.is_file():
            raise SystemExit(
                f"FAIL: render.still_command finished but did not write {path}"
            )
        written.append(path)
    return written
