#!/usr/bin/env python3
"""Mechanics shared by every render driver.

Sizing, encoding, muxing, probing. Nothing here knows what a story looks like:
the episode's own code decides that. Keeping these helpers free of art is what
lets one episode use SVG, the next a generated still, and the next a Python
drawing function, without a shared visual language.

Every driver produces a **video-only** MP4. `pipeline.py` always muxes the WAV
afterwards, so the audio is never invented by a driver.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Iterable

import runtime

FPS = 30
ASPECTS = {
    "16:9": (1920, 1080),
    "9:16": (1080, 1920),
    "1:1": (1080, 1080),
    "4:5": (1080, 1350),
    "21:9": (2560, 1080),
}


def parse_aspect(aspect: str, draft: bool = False) -> tuple[int, int]:
    """Turn an aspect string into pixels. `WxH` is accepted for anything else."""
    value = str(aspect or "").strip().lower()
    if value in ASPECTS:
        width, height = ASPECTS[value]
    elif "x" in value:
        try:
            width, height = (int(part) for part in value.split("x", 1))
        except ValueError:
            raise SystemExit(f"FAIL: aspect {aspect!r} is not WxH")
    else:
        raise SystemExit(
            f"FAIL: aspect {aspect!r} is not one of {', '.join(ASPECTS)} or WxH"
        )
    if width < 16 or height < 16:
        raise SystemExit(f"FAIL: aspect {aspect!r} is too small")
    if draft:
        width, height = max(2, (width // 2 // 2) * 2), max(2, (height // 2 // 2) * 2)
    return width, height


def frames_for(seconds: float) -> int:
    """The exact frame count for a span, so a re-render cannot drift by a frame."""
    return max(1, int(round(seconds * FPS)))


def _ffmpeg() -> str:
    ffmpeg, _ = runtime.require_ffmpeg()
    return ffmpeg


def encode_raw(
    frames: Iterable[bytes],
    width: int,
    height: int,
    out: Path,
    draft: bool = False,
) -> None:
    """Pipe raw RGB24 frames into H.264. Used by Python drawing engines."""
    out.parent.mkdir(parents=True, exist_ok=True)
    command = [
        _ffmpeg(),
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
        "-an",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "20" if not draft else "28",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(out),
    ]
    process = subprocess.Popen(command, stdin=subprocess.PIPE)
    try:
        for frame in frames:
            process.stdin.write(frame)
    except BrokenPipeError:
        pass
    finally:
        process.stdin.close()
        code = process.wait()
    if code != 0:
        raise SystemExit(f"FAIL: ffmpeg exited {code} while encoding {out}")


def encode_jpeg(
    frames: Iterable[bytes],
    out: Path,
    draft: bool = False,
) -> None:
    """Pipe JPEG screenshots into H.264. Used by browser engines."""
    out.parent.mkdir(parents=True, exist_ok=True)
    command = [
        _ffmpeg(),
        "-y",
        "-v",
        "error",
        "-f",
        "image2pipe",
        "-vcodec",
        "mjpeg",
        "-framerate",
        str(FPS),
        "-i",
        "-",
        "-an",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "20" if not draft else "28",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(out),
    ]
    process = subprocess.Popen(command, stdin=subprocess.PIPE)
    try:
        for frame in frames:
            process.stdin.write(frame)
    except BrokenPipeError:
        pass
    finally:
        process.stdin.close()
        code = process.wait()
    if code != 0:
        raise SystemExit(f"FAIL: ffmpeg exited {code} while encoding {out}")


def mux_audio(
    video: Path, audio: Path, out: Path, start: float, duration: float
) -> None:
    """Replace the video's audio with the episode WAV, trimmed to the span.

    The driver may have produced silence, a scratch track, or no audio at all.
    This is the only place that decides what the viewer hears.
    """
    out.parent.mkdir(parents=True, exist_ok=True)
    command = [
        _ffmpeg(),
        "-y",
        "-v",
        "error",
        "-i",
        str(video),
        "-ss",
        f"{start:.3f}",
        "-t",
        f"{duration:.3f}",
        "-i",
        str(audio),
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-b:a",
        "160k",
        "-shortest",
        "-movflags",
        "+faststart",
        str(out),
    ]
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode != 0:
        raise SystemExit(
            "FAIL: ffmpeg could not mux the audio\n" + (result.stderr or "").strip()
        )


def join_video(parts: list[Path], out: Path) -> None:
    """Concatenate chunks rendered by the same driver and settings."""
    if not parts:
        raise SystemExit("FAIL: no rendered segments to join")
    if len(parts) == 1:
        parts[0].replace(out)
        return
    ffmpeg = _ffmpeg()
    list_file = out.with_name(f"{out.stem}.parts.txt")
    list_file.write_text(
        "".join(f"file '{path.resolve()}'\n" for path in parts), encoding="utf-8"
    )
    result = subprocess.run(
        [
            ffmpeg,
            "-y",
            "-v",
            "error",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(list_file),
            "-c",
            "copy",
            "-movflags",
            "+faststart",
            str(out),
        ],
        capture_output=True,
        text=True,
    )
    list_file.unlink(missing_ok=True)
    if result.returncode != 0:
        raise SystemExit(
            "FAIL: ffmpeg could not join the segments\n" + (result.stderr or "").strip()
        )
    for part in parts:
        part.unlink(missing_ok=True)


def probe_frames(path: Path) -> int | None:
    """Frame count from the container, when the encoder wrote it."""
    ffprobe = runtime.ffprobe_path()
    if not ffprobe:
        return None
    try:
        result = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=nb_frames",
                "-of",
                "csv=p=0",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    value = result.stdout.strip()
    return int(value) if value.isdigit() else None


def has_audio(path: Path) -> bool:
    ffprobe = runtime.ffprobe_path()
    if not ffprobe:
        return False
    try:
        result = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-select_streams",
                "a:0",
                "-show_entries",
                "stream=index",
                "-of",
                "csv=p=0",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return bool(result.stdout.strip())


def run(
    command: list[str],
    cwd: Path | None = None,
    timeout: float = 3600.0,
    label: str = "render",
) -> None:
    """Run an external renderer and surface its stderr instead of a bare code."""
    try:
        result = subprocess.run(
            command,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except FileNotFoundError:
        raise SystemExit(f"FAIL: {label}: command not found: {command[0]}")
    except subprocess.TimeoutExpired:
        raise SystemExit(f"FAIL: {label} exceeded {timeout:.0f} s")
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip().splitlines()
        tail = "\n".join(detail[-12:]) if detail else "no output"
        raise SystemExit(f"FAIL: {label} exited {result.returncode}\n{tail}")


def relative(path: Path, base: Path) -> str:
    try:
        return str(path.resolve().relative_to(base.resolve()))
    except ValueError:
        return str(path)


def eprint(*args) -> None:
    print(*args, file=sys.stderr)
