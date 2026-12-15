#!/usr/bin/env python3
"""Check and repair everything bits-video needs, then report what still blocks work.

Nothing here writes outside the skill's own `.venv` or the platform cache directory.
Run it once per machine; every later run is a no-op when the machine is ready.

Usage:
  python setup.py             check, fix what it can, report the rest
  python setup.py --check     report only, change nothing
  python setup.py --no-install  report only, do not touch anything
  python setup.py --model small  download a larger whisper model
"""

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

import runtime

FFMPEG_INSTALLERS = (
    ("apt-get", ["apt-get", "install", "-y", "ffmpeg"]),
    ("dnf", ["dnf", "install", "-y", "ffmpeg"]),
    ("yum", ["yum", "install", "-y", "ffmpeg"]),
    ("pacman", ["pacman", "-S", "--noconfirm", "ffmpeg"]),
    ("apk", ["apk", "add", "ffmpeg"]),
    ("zypper", ["zypper", "install", "-y", "ffmpeg"]),
    ("brew", ["brew", "install", "ffmpeg"]),
)


def install_ffmpeg() -> bool:
    """Try the platform's package manager without ever blocking on a password."""
    for tool, command in FFMPEG_INSTALLERS:
        if not shutil.which(tool):
            continue
        if tool != "brew":
            command = ["sudo", "-n", *command]
            if not shutil.which("sudo"):
                continue
        print(f"trying: {' '.join(command)}", file=sys.stderr)
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode == 0 and runtime.ffmpeg_path() and runtime.ffprobe_path():
            return True
        print(
            f"  failed ({result.returncode}); trying the next manager", file=sys.stderr
        )
    return False


def ensure_model(model: str) -> str:
    """Download the whisper model once, so the first real episode is not blocked."""
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        return "not installed"
    try:
        WhisperModel(model, device="cpu", compute_type="int8")
        return f"ready ({model})"
    except Exception as error:  # network down, corrupt cache, disk full
        return f"download failed: {str(error)[:120]}"


def report(install: bool) -> int:
    print("bits-video readiness\n")
    problems: list[str] = []

    python_ok = sys.version_info >= (3, 10)
    print(
        f"  python      {sys.version.split()[0]}"
        f"{'' if python_ok else '  <-- needs 3.10+'}"
    )

    ffmpeg, ffprobe = runtime.ffmpeg_path(), runtime.ffprobe_path()
    if not ffmpeg or not ffprobe:
        if install and install_ffmpeg():
            ffmpeg, ffprobe = runtime.ffmpeg_path(), runtime.ffprobe_path()
        if not ffmpeg or not ffprobe:
            problems.append("ffmpeg/ffprobe missing; install ffmpeg")
    print(f"  ffmpeg      {'ok' if ffmpeg else 'MISSING'}")
    print(f"  ffprobe     {'ok' if ffprobe else 'MISSING'}")

    for module in ("PIL", "numpy"):
        try:
            __import__(module)
            print(f"  {module:<11} ok")
        except ImportError:
            print(f"  {module:<11} MISSING")
            problems.append(f"{module} missing; run setup.py without --no-install")

    try:
        import faster_whisper  # noqa: F401

        print(f"  faster-whisper ok")
        if install:
            print(f"  whisper model  {ensure_model('base')}")
    except ImportError:
        print("  faster-whisper MISSING (word-level subtitles unavailable)")
        problems.append(
            "faster-whisper missing; subtitles will fall back to sentence timing"
        )

    browser = runtime.ensure_playwright_browser(install=install)
    print(f"  browser     {browser}")
    if browser != "ready" and not browser.startswith("ready"):
        problems.append(f"browser for the seek engine: {browser}")

    node = ""
    npm = ""
    npx = ""
    try:
        result = subprocess.run(["node", "--version"], capture_output=True, text=True)
        node = result.stdout.strip() if result.returncode == 0 else ""
    except OSError:
        node = ""
    npm = shutil.which("npm") or ""
    npx = shutil.which("npx") or ""
    print(f"  node        {node or 'MISSING (remotion/command engines need it)'}")
    print(
        f"  npm/npx     {'ok' if npm and npx else 'MISSING (remotion/command engines)'}"
    )

    print()
    if problems:
        print("NOT READY")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    print("READY")
    return 0


_SETUP_REEXEC = "BITS_VIDEO_SETUP_VENV"


def _enter_venv() -> None:
    """Report from the interpreter the skill will actually run with.

    `--check` must not build or install anything, but it still has to look at
    the skill's `.venv`: importing in the system interpreter reports a missing
    faster-whisper that the venv already has, which turns a ready machine into
    a false NOT READY.
    """
    venv = runtime.VENV_PY
    if not venv.is_file() or os.environ.get(_SETUP_REEXEC):
        return
    # Compare prefixes, not executables: `.venv/bin/python` is a symlink to the
    # system interpreter, so resolved paths look identical and the re-exec would
    # be skipped while the report still imports from the system site-packages.
    if Path(sys.prefix).resolve() == venv.parent.resolve():
        return
    env = dict(os.environ, **{_SETUP_REEXEC: "1"})
    os.execve(str(venv), [str(venv), *sys.argv], env)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--check", action="store_true", help="report only")
    parser.add_argument("--no-install", action="store_true", help="never install")
    parser.add_argument(
        "--model", default="base", help="whisper model size to pre-download"
    )
    args = parser.parse_args()

    install = not (args.check or args.no_install)
    _enter_venv()
    if install:
        runtime.ensure_deps()
    return report(install)


if __name__ == "__main__":
    sys.exit(main())
