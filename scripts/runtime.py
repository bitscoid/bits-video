#!/usr/bin/env python3
"""Runtime bootstrap shared by the bits-video scripts.

Three jobs, each idempotent and quiet on success:

1. Build a skill-local virtual environment with the Python dependencies this skill
   needs (numpy, faster-whisper, and the render adapters' deps). If the running
   interpreter has none of them, create `.venv` and re-exec the caller with it.
2. Find ffmpeg and ffprobe. They are shelled out to directly, never imported, so a
   narrow PATH is handled by probing the usual install locations.
3. Locate the whisper model cache and point faster-whisper at it.

Nothing here assumes a fixed home directory or a fixed install path. Every path is
derived from `Path(__file__)` or from the platform's config directory.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
VENV = SKILL_DIR / ".venv"
VENV_PY = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
_REEXEC = "BITS_VIDEO_REEXEC"
MIN_DEPS = ("numpy",)
# Import name -> pip name, because Pillow is imported as PIL and faster-whisper as
# faster_whisper. `playwright` is the html renderer; it needs a browser download too.
PIP_NAMES = {
    "numpy": "numpy",
    "faster_whisper": "faster-whisper",
    "PIL": "Pillow",
    "playwright": "playwright",
}
OPTIONAL_DEPS = ("faster_whisper", "playwright")
RENDER_DEPS = ("PIL",)

# ffmpeg is not always on PATH when an agent shell starts. Probe the usual install
# directories so a working install is never mistaken for a missing one.
BINARY_FALLBACKS = (
    "/usr/bin",
    "/usr/local/bin",
    "/bin",
    "/snap/bin",
    "/opt/homebrew/bin",
    "/opt/local/bin",
)


def _runs(python: Path, module: str) -> bool:
    """True when `python -c 'import module'` exits 0."""
    try:
        return (
            subprocess.run(
                [str(python), "-c", f"import {module}"],
                capture_output=True,
                timeout=120,
            ).returncode
            == 0
        )
    except (OSError, subprocess.SubprocessError):
        return False


def ensure_deps(install: bool = True) -> None:
    """Make the skill's Python deps importable, re-exec'ing if we had to build a venv.

    The check is on the *running* interpreter first, so a user who already has numpy
    and faster-whisper installed pays nothing and gets no venv.
    """
    if os.environ.get(_REEXEC):
        return  # already re-exec'ed into the venv; do not loop

    # With install allowed, word-level timing is part of "ready", so all deps must
    # import. Refusing to build a venv because the system already has numpy is the
    # bug that leaves faster-whisper permanently missing on a PEP 668 machine.
    needed = MIN_DEPS + RENDER_DEPS + OPTIONAL_DEPS if install else MIN_DEPS
    if all(_runs(Path(sys.executable), m) for m in needed):
        return

    if not install:
        sys.exit(
            "FAIL: this skill needs numpy and Pillow but the current Python cannot "
            "import them.\n"
            f"Run: python {SKILL_DIR / 'scripts' / 'setup.py'}\n"
            "or pass --no-install to keep working without them."
        )

    if not VENV_PY.is_file():
        _build_venv()

    _pip_install(VENV_PY)

    os.environ[_REEXEC] = "1"
    os.execve(str(VENV_PY), [str(VENV_PY), *sys.argv], os.environ)


def _pip_install(python: Path) -> None:
    """Install every dependency into `python`, using uv when available."""
    packages = [PIP_NAMES.get(m, m) for m in MIN_DEPS + RENDER_DEPS + OPTIONAL_DEPS]
    uv = shutil.which("uv")
    if uv:
        command = [uv, "pip", "install", "--python", str(python), "--quiet", *packages]
    else:
        command = [
            str(python),
            "-m",
            "pip",
            "install",
            "--quiet",
            "--disable-pip-version-check",
            *packages,
        ]
    subprocess.run(command, check=False)


def _build_venv() -> None:
    """Create the venv, preferring uv for speed and falling back to stdlib venv."""
    import venv as _venv

    print(f"note: creating {VENV} (first run only)", file=sys.stderr)
    _venv.EnvBuilder(with_pip=True, clear=False, symlinks=os.name != "nt").create(VENV)
    _pip_install(VENV_PY)


def ffmpeg_path() -> str | None:
    """Absolute path to ffmpeg, checking PATH first then the usual install dirs."""
    if found := shutil.which("ffmpeg"):
        return found
    for directory in BINARY_FALLBACKS:
        candidate = Path(directory) / "ffmpeg"
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def ffprobe_path() -> str | None:
    """Absolute path to ffprobe, same probing strategy as ffmpeg."""
    if found := shutil.which("ffprobe"):
        return found
    for directory in BINARY_FALLBACKS:
        candidate = Path(directory) / "ffprobe"
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def require_ffmpeg() -> tuple[str, str]:
    """Return (ffmpeg, ffprobe) or exit with the install hint for the platform."""
    ffmpeg, ffprobe = ffmpeg_path(), ffprobe_path()
    if ffmpeg and ffprobe:
        return ffmpeg, ffprobe
    sys.exit(
        "FAIL: ffmpeg and ffprobe are required and were not found.\n"
        f"  ffmpeg:  {'found' if ffmpeg else 'missing'}\n"
        f"  ffprobe: {'found' if ffprobe else 'missing'}\n"
        "Run `python scripts/setup.py` to try an automatic install, or install "
        "ffmpeg yourself: apt-get install ffmpeg, dnf install ffmpeg, "
        "brew install ffmpeg."
    )


def probe_seconds(path: Path) -> float | None:
    """Real duration of a media file, or None when ffprobe cannot read it."""
    ffprobe = ffprobe_path()
    if not ffprobe:
        return None
    try:
        result = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "csv=p=0",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    try:
        return float(result.stdout.strip())
    except ValueError:
        return None


def read_wav_mono(path: Path) -> "tuple[object, int]":
    """Decode a WAV to a float32 mono numpy array plus its sample rate.

    faster-whisper 1.2.1 passes `metadata_errors=` to `av.open`, which PyAV 16 no
    longer accepts, so handing it a path raises TypeError. Handing it an array
    sidesteps that path entirely and keeps this skill independent of PyAV's version.
    """
    import wave

    import numpy as np

    with wave.open(str(path)) as wav:
        channels = wav.getnchannels()
        width = wav.getsampwidth()
        rate = wav.getframerate()
        frames = wav.readframes(wav.getnframes())

    if width != 2:
        raise SystemExit(
            f"FAIL: {path} uses {width * 8}-bit samples. bits-narasi writes 16-bit "
            "PCM WAV; re-export the audio as 16-bit."
        )

    data = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
    if channels > 1:
        data = data.reshape(-1, channels).mean(axis=1)
    return np.ascontiguousarray(data), rate


def read_wav_16k(path: Path):
    """Decode a WAV and resample to 16 kHz, the only rate Whisper accepts.

    Whisper does not resample an input array: given 24 kHz samples it treats them as
    16 kHz and every timestamp drifts by 24/16 = 1.5x. That made a 308 s episode
    report a last word at 462 s. Linear interpolation is enough here because the
    audio is speech, and it avoids a scipy dependency.
    """
    import numpy as np

    audio, rate = read_wav_mono(path)
    target = 16000
    if rate == target:
        return audio
    seconds = len(audio) / rate
    count = int(round(seconds * target))
    positions = np.linspace(0.0, len(audio) - 1, count, dtype=np.float32)
    return np.interp(positions, np.arange(len(audio), dtype=np.float32), audio).astype(
        np.float32
    )


def ensure_playwright_browser(install: bool = True) -> str:
    """Return 'ready' when a Chromium Playwright can launch, else a short status.

    The `html` renderer needs a browser binary, which `pip install playwright` does
    not fetch. Try the bundled Chromium, then a system Chrome, and only download when
    `install` is set, so a check on a ready machine never touches the network.
    """
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return "playwright not installed"

    for kwargs in ({}, {"channel": "chrome"}, {"channel": "msedge"}):
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(**kwargs)
                browser.close()
            return "ready" if not kwargs else f"ready ({kwargs['channel']})"
        except Exception:  # noqa: BLE001 - any failure means try the next launch mode
            continue

    if not install:
        return "missing (run: python -m playwright install chromium)"
    try:
        subprocess.run(
            [sys.executable, "-m", "playwright", "install", "chromium"],
            check=False,
            capture_output=True,
            timeout=600,
        )
    except (OSError, subprocess.SubprocessError) as error:
        return f"download failed: {str(error)[:80]}"

    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = p.chromium.launch()
            browser.close()
        return "ready (downloaded)"
    except Exception as error:  # noqa: BLE001
        return f"still missing: {str(error).splitlines()[0][:80]}"
