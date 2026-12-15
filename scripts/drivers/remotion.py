#!/usr/bin/env python3
"""Remotion driver: run the episode's own Remotion project.

The episode supplies a React composition. The driver installs its npm
dependencies on first use (the operator owns the Remotion license), injects the
timeline as props, renders the requested frame range, and returns a video-only
file. `pipeline.py` muxes the WAV afterwards.

Direction fields:

    "remotion": {
      "dir": "video/remotion",
      "entry": "src/index.ts",
      "composition": "Episode",
      "props": {}
    }

The injected props always include `duration`, `fps`, `width`, `height`,
`beats`, `cues`, and `direction`, so the composition does not hardcode the
episode it is rendering.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from . import common


def _project(episode: Path, direction: dict) -> Path:
    settings = direction.get("remotion", {})
    project = (episode / settings.get("dir", "video/remotion")).resolve()
    if not project.is_dir():
        raise SystemExit(
            f"FAIL: {project} not found. The `remotion` engine needs an "
            "episode-authored Remotion project; the skill does not scaffold one."
        )
    if not (project / "package.json").is_file():
        raise SystemExit(f"FAIL: {project}/package.json not found")
    return project


def _ensure_deps(project: Path) -> None:
    binary = project / "node_modules" / ".bin" / "remotion"
    if binary.is_file():
        return
    npm = shutil.which("npm")
    if not npm:
        raise SystemExit("FAIL: npm is required to install the Remotion project")
    common.eprint(f"installing Remotion dependencies in {project}")
    common.run([npm, "install"], cwd=project, timeout=1200, label="npm install")


def _binary(project: Path) -> list[str]:
    binary = project / "node_modules" / ".bin" / "remotion"
    if binary.is_file():
        return [str(binary)]
    return ["npx", "--yes", "remotion"]


def _props(
    episode: Path,
    project: Path,
    direction: dict,
    beats: dict,
    cues: list[dict],
    width: int,
    height: int,
) -> Path:
    payload = {
        "duration": float(beats.get("duration") or 0.0),
        "fps": common.FPS,
        "width": width,
        "height": height,
        "beats": beats,
        "cues": cues,
        "direction": direction,
    }
    payload.update(direction.get("remotion", {}).get("props", {}))
    path = project / ".bits-props.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def _settings(direction: dict) -> tuple[str, str]:
    settings = direction.get("remotion", {})
    entry = str(settings.get("entry", "src/index.ts"))
    composition = settings.get("composition")
    if not composition:
        raise SystemExit("FAIL: direction.remotion.composition is required")
    return entry, str(composition)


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
    width, height = size
    project = _project(episode, direction)
    _ensure_deps(project)
    entry, composition = _settings(direction)
    props = _props(episode, project, direction, beats, cues, width, height)
    first = int(round(start * common.FPS))
    last = max(first, int(round(end * common.FPS)) - 1)
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        common.run(
            [
                *_binary(project),
                "render",
                entry,
                composition,
                str(out.resolve()),
                f"--props={props}",
                f"--frames={first}-{last}",
                "--codec=h264",
                "--crf=20",
                "--pixel-format=yuv420p",
            ],
            cwd=project,
            timeout=7200,
            label="remotion render",
        )
    finally:
        props.unlink(missing_ok=True)
    if not out.is_file():
        raise SystemExit(f"FAIL: Remotion did not write {out}")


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
    width, height = size
    project = _project(episode, direction)
    _ensure_deps(project)
    entry, composition = _settings(direction)
    props = _props(episode, project, direction, beats, cues, width, height)
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    try:
        for t in times:
            frame = int(round(t * common.FPS))
            path = out_dir / f"still-{t:07.2f}.png"
            common.run(
                [
                    *_binary(project),
                    "still",
                    entry,
                    composition,
                    str(path.resolve()),
                    f"--frame={frame}",
                    f"--props={props}",
                ],
                cwd=project,
                timeout=600,
                label="remotion still",
            )
            written.append(path)
    finally:
        props.unlink(missing_ok=True)
    return written
