#!/usr/bin/env python3
"""Browser driver: load the episode's own page, seek it, screenshot frames.

The episode supplies `video/index.html` (or another entry named in
`direction.seek.entry`). The page must define:

    window.DURATION = <seconds>
    window.seek = (t) => { ... }   // every visual state is a pure function of t

No wall-clock animation is allowed. CSS animations, `requestAnimationFrame`
loops, `Date.now()` and GSAP tickers all make two renders of the same `t`
differ, so the driver refuses a page with running CSS animations and asks for a
`seek(t)` implementation instead.

The driver serves `video/` over a local HTTP server so ES modules, fonts, and
relative assets load the same way they would in a browser. Nothing is fetched
from the network.
"""

from __future__ import annotations

import contextlib
import functools
import http.server
import threading
import urllib.parse
from pathlib import Path

from . import common


class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):  # noqa: D401 - silence per-frame requests
        return


@contextlib.contextmanager
def _serve(root: Path):
    handler = functools.partial(_Quiet, directory=str(root))
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}/"
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


def _playwright():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise SystemExit(
            "FAIL: the `seek` engine needs playwright.\n"
            "  python scripts/setup.py\n"
            "or: pip install playwright && python -m playwright install chromium"
        )
    return sync_playwright


def _browser(playwright):
    args = ["--disable-gpu", "--no-sandbox", "--disable-dev-shm-usage"]
    errors = []
    for kwargs in (
        {"args": args},
        {"channel": "chrome", "args": args},
        {"channel": "msedge", "args": args},
    ):
        try:
            return playwright.chromium.launch(**kwargs)
        except Exception as error:  # noqa: BLE001 - try the next launch mode
            name = kwargs.get("channel", "bundled")
            errors.append(f"{name}: {str(error).splitlines()[0]}")
    raise SystemExit(
        "FAIL: no browser could be launched for the `seek` engine.\n"
        "  python -m playwright install chromium\n"
        + "\n".join(f"  tried {line}" for line in errors)
    )


def _entry(episode: Path, direction: dict) -> tuple[Path, str]:
    root = episode / "video"
    entry = str(direction.get("seek", {}).get("entry", "index.html"))
    path = (root / entry).resolve()
    if root.resolve() not in path.parents and path != root.resolve():
        raise SystemExit(f"FAIL: seek entry {entry!r} leaves video/")
    if not path.is_file():
        raise SystemExit(
            f"FAIL: {path} not found. The episode must author its own page; "
            "the skill does not ship a template."
        )
    return root, entry


def _open(page, base: str, entry: str, duration: float) -> None:
    page.goto(base + urllib.parse.quote(entry), wait_until="load", timeout=30000)
    page.wait_for_function("() => typeof window.seek === 'function'", timeout=30000)
    page.evaluate(
        """async () => {
            if (window.__ready) await window.__ready;
            if (document.fonts && document.fonts.ready) await document.fonts.ready;
            const images = Array.from(document.images || []);
            await Promise.all(images.map(img => img.decode ? img.decode().catch(() => {}) : Promise.resolve()));
        }"""
    )
    declared = page.evaluate("() => window.DURATION")
    if not isinstance(declared, (int, float)):
        raise SystemExit(
            "FAIL: the page must define window.DURATION (seconds) before seek()"
        )
    if abs(float(declared) - duration) > 0.5:
        raise SystemExit(
            f"FAIL: window.DURATION is {float(declared):.2f} s, "
            f"the WAV is {duration:.2f} s. The WAV is the source of truth."
        )
    running = page.evaluate(
        """() => document.getAnimations
            ? document.getAnimations().filter(a => a.playState === 'running').length
            : 0"""
    )
    if running:
        raise SystemExit(
            f"FAIL: {running} CSS animation(s) are running. The page must be a pure "
            "function of seek(t): remove @keyframes/transitions that use wall time."
        )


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
    duration = float(beats.get("duration") or 0.0)
    root, entry = _entry(episode, direction)
    frames = common.frames_for(end - start)
    sync_playwright = _playwright()

    with _serve(root) as base:
        with sync_playwright() as playwright:
            browser = _browser(playwright)
            try:
                page = browser.new_page(
                    viewport={"width": width, "height": height},
                    device_scale_factor=1,
                )
                errors: list[str] = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                _open(page, base, entry, duration)

                def frames_iter():
                    for index in range(frames):
                        t = start + index / common.FPS
                        page.evaluate("t => window.seek(t)", t)
                        if errors:
                            raise SystemExit(
                                "FAIL: page error during seek: " + errors[-1]
                            )
                        if index and index % (common.FPS * 10) == 0:
                            common.eprint(
                                f"  {index / common.FPS:6.1f} / {end - start:.1f} s"
                            )
                        yield page.screenshot(type="jpeg", quality=92)

                common.encode_jpeg(frames_iter(), out, draft)
            finally:
                browser.close()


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
    duration = float(beats.get("duration") or 0.0)
    root, entry = _entry(episode, direction)
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    sync_playwright = _playwright()

    with _serve(root) as base:
        with sync_playwright() as playwright:
            browser = _browser(playwright)
            try:
                page = browser.new_page(
                    viewport={"width": width, "height": height},
                    device_scale_factor=1,
                )
                _open(page, base, entry, duration)
                for t in times:
                    page.evaluate("t => window.seek(t)", t)
                    path = out_dir / f"still-{t:07.2f}.png"
                    page.screenshot(path=str(path), type="png")
                    written.append(path)
            finally:
                browser.close()
    return written
