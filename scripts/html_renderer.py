#!/usr/bin/env python3
"""Render a storyboard through a headless browser instead of drawing in Python.

The browser wins where text layout and DOM compositing matter: multi-column
diagrams, lowercase/uppercase display type, real border radii, layered gradients.
It loses on cold start, so it is only used for the formats that need it.

The template is one file: `templates/stage.html`. It holds the CSS for every
`html` format and a `seek(t)` function that positions the frame for absolute time
`t`. Nothing animates in real time, so two runs produce identical frames.

Usage is internal; `render.py` calls `render_range()`.
"""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import runtime

TEMPLATE = Path(__file__).resolve().parent / "templates" / "stage.html"
FPS = 30


def _playwright():
    """Return the sync playwright entry point, naming the install command when absent."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        sys.exit(
            "FAIL: the `html` renderer needs playwright.\n"
            "  pip install playwright && python -m playwright install chromium\n"
            "or re-run `python scripts/setup.py` to install it automatically."
        )
    return sync_playwright


def _browser(sync_playwright):
    """Launch a browser, trying the bundled Chromium then a system Chrome."""
    errors = []
    args = ["--disable-gpu", "--no-sandbox", "--disable-dev-shm-usage"]
    for kwargs in (
        {"args": args},
        {"channel": "chrome", "args": args},
        {"channel": "msedge", "args": args},
    ):
        try:
            return sync_playwright.chromium.launch(**kwargs)
        except Exception as error:  # noqa: BLE001 - any launch failure means try the next
            name = kwargs.get("channel", "bundled")
            errors.append(f"{name}: {str(error).splitlines()[0]}")
    sys.exit(
        "FAIL: no browser could be launched for the `html` renderer.\n"
        "  python -m playwright install chromium\n"
        + "\n".join(f"  tried {line}" for line in errors)
    )


def build_page(
    board: dict, cues: list[dict], size: tuple[int, int], palette: dict, start: float
) -> str:
    """Inline the storyboard, cues, and palette into the template."""
    data = {
        "format": board.get("format", "caption"),
        "category": board.get("category", "neutral"),
        "style": board.get("style", "neutral"),
        "size": {"w": size[0], "h": size[1]},
        "palette": {key: _hex(value) for key, value in palette.items()},
        "shots": [
            {
                "start": shot["start"],
                "end": shot["end"],
                "duration": shot.get("duration", shot["end"] - shot["start"]),
                "scale": shot.get("scale", "wide"),
                "motion": shot.get("motion", "static"),
                "text": shot.get("text", ""),
            }
            for shot in board["shots"]
        ],
        "cues": [
            {
                "index": c["index"],
                "text": c["text"],
                "start": c["start"],
                "end": c["end"],
            }
            for c in cues
        ],
        "start": start,
    }
    source = TEMPLATE.read_text(encoding="utf-8")
    return source.replace("__DATA__", json.dumps(data, ensure_ascii=False))


def _hex(rgb) -> str:
    """RGB tuple to #rrggbb, so the template can use it in CSS."""
    if isinstance(rgb, str):
        return rgb
    return "#%02x%02x%02x" % tuple(int(c) for c in rgb[:3])


def render_stills(
    board: dict,
    cues: list[dict],
    times: list[float],
    size: tuple[int, int],
    palette: dict,
    out_dir: Path,
) -> list[Path]:
    """Screenshot individual times to PNG, for the pre-render review step."""
    width, height = size
    out_dir.mkdir(parents=True, exist_ok=True)
    html = build_page(board, cues, (width, height), palette, 0.0)
    written: list[Path] = []
    sync_playwright = _playwright()
    with tempfile.TemporaryDirectory(prefix="bits-video-html-") as tmp:
        page_path = Path(tmp) / "stage.html"
        page_path.write_text(html, encoding="utf-8")
        with sync_playwright() as playwright:
            browser = _browser(playwright)
            try:
                page = browser.new_page(
                    viewport={"width": width, "height": height}, device_scale_factor=1
                )
                page.goto(page_path.as_uri())
                page.wait_for_function(
                    "typeof window.seek === 'function'", timeout=15000
                )
                for t in times:
                    page.evaluate("t => window.seek(t)", t)
                    path = out_dir / f"still-{t:07.2f}.png"
                    page.screenshot(path=str(path))
                    written.append(path)
            finally:
                browser.close()
    return written


def render_range(
    board: dict,
    cues: list[dict],
    audio: Path,
    out: Path,
    size: tuple[int, int],
    palette: dict,
    start: float,
    end: float,
    draft: bool,
) -> int:
    """Render [start, end) to `out`, with `audio` muxed in and trimmed to the range."""
    ffmpeg, _ = runtime.require_ffmpeg()
    width, height = size
    if draft:
        width, height = (width // 2 // 2) * 2, (height // 2 // 2) * 2

    frames = max(1, int(round((end - start) * FPS)))
    html = build_page(board, cues, (width, height), palette, start)
    out.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="bits-video-html-") as tmp:
        page_path = Path(tmp) / "stage.html"
        page_path.write_text(html, encoding="utf-8")

        command = [
            ffmpeg,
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
            "-ss",
            f"{start:.3f}",
            "-t",
            f"{end - start:.3f}",
            "-i",
            str(audio),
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
        encoder = subprocess.Popen(command, stdin=subprocess.PIPE)

        sync_playwright = _playwright()
        try:
            with sync_playwright() as playwright:
                browser = _browser(playwright)
                try:
                    page = browser.new_page(
                        viewport={"width": width, "height": height},
                        device_scale_factor=1,
                    )
                    page.goto(page_path.as_uri())
                    page.wait_for_function(
                        "typeof window.seek === 'function'", timeout=15000
                    )
                    screenshot = page.screenshot
                    for index in range(frames):
                        t = start + index / FPS
                        page.evaluate("t => window.seek(t)", t)
                        encoder.stdin.write(screenshot(type="jpeg", quality=92))
                        if index and index % (FPS * 10) == 0:
                            print(
                                f"  {index / FPS:6.1f} / {end - start:.1f} s",
                                file=sys.stderr,
                            )
                finally:
                    browser.close()
        except BrokenPipeError:
            pass
        finally:
            encoder.stdin.close()
            code = encoder.wait()

    if code != 0:
        raise SystemExit(f"FAIL: ffmpeg exited {code}")
    return 0
