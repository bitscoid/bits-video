#!/usr/bin/env python3
"""Python driver: call the episode's own `video/scene.py` for every frame.

Contract:

    def render(t: float, width: int, height: int):
        return PIL.Image.Image  # any mode; converted to RGB

The episode writes that file. The skill ships no shapes, colours, or layouts.
A frame must be a pure function of `t`; a random generator is fine only when it
is seeded from `t` or from a fixed seed.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from . import common


def _load(episode: Path):
    path = episode / "video" / "scene.py"
    if not path.is_file():
        raise SystemExit(
            f"FAIL: {path} not found. The `procedural` engine needs an episode-authored "
            "scene.py exposing render(t, width, height)."
        )
    spec = importlib.util.spec_from_file_location("bits_episode_scene", path)
    if spec is None or spec.loader is None:
        raise SystemExit(f"FAIL: cannot import {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    if not hasattr(module, "render"):
        raise SystemExit(f"FAIL: {path} has no render(t, width, height)")
    return module


def _image(module, t: float, width: int, height: int):
    from PIL import Image

    image = module.render(t, width, height)
    if not isinstance(image, Image.Image):
        raise SystemExit(
            "FAIL: scene.render() must return a PIL.Image.Image, "
            f"got {type(image).__name__}"
        )
    if image.size != (width, height):
        image = image.resize((width, height), Image.LANCZOS)
    return image.convert("RGB")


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
    module = _load(episode)
    frames = common.frames_for(end - start)

    def frames_iter():
        for index in range(frames):
            t = start + index / common.FPS
            if index and index % (common.FPS * 10) == 0:
                common.eprint(f"  {index / common.FPS:6.1f} / {end - start:.1f} s")
            yield _image(module, t, width, height).tobytes()

    common.encode_raw(frames_iter(), width, height, out, draft)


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
    module = _load(episode)
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for t in times:
        path = out_dir / f"still-{t:07.2f}.png"
        _image(module, t, width, height).save(path)
        written.append(path)
    return written
