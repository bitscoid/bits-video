#!/usr/bin/env python3
"""Pick a background bed, then mix it under the narration with ducking.

Order of preference:
  1. `audio/music.wav` or `audio/music.mp3` supplied by the user. Always wins.
  2. A CC0 track fetched from the Openverse API, filtered to the episode duration.
  3. A deterministic synth bed written locally with numpy. No network, no license.

A CC-BY track is never downloaded automatically: that license requires attribution
in the description people read, which is not something this script can guarantee on
the user's behalf.

Usage:
  python music.py <episode-dir> --source auto
  python music.py <episode-dir> --source local --brief "cold documentary, low strings"
  python music.py <episode-dir> --source openverse --query "ambient dark"
  python music.py <episode-dir> --source none        reburn the audio with no music
"""

import argparse
import json
import math
import random
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import runtime

OPENVERSE = "https://api.openverse.org/v1/audio/"
LICENSE_SUMMARY = "CC0 / public domain"
USER_AGENT = "bits-video/1.0 (local render helper)"

# Music direction derived from the story category. Kept short: these are search
# terms and synth parameters, not prose.
BRIEFS = {
    "horror": ("low drone, dark strings, dissonant, slow pulse", 62, "phrygian"),
    "folklore": ("gamelan tint, low drone, ritual, slow", 66, "pelog"),
    "mystery": ("rain, muted piano, unresolved, slow", 70, "aeolian"),
    "thriller": ("sub pulse, tight percussion, tense, mid", 96, "phrygian"),
    "drama": ("warm strings, restrained, slow", 68, "aeolian"),
    "history": ("low brass, archive, steady pulse, solemn", 74, "dorian"),
    "historical": ("period strings, archive, measured, old world", 70, "dorian"),
    "biography": ("gentle piano, documentary, reflective", 72, "ionian"),
    "true-crime": ("cold synth, minimal, investigative", 84, "aeolian"),
    "action": ("driving percussion, brass, urgent", 112, "minor"),
    "sci-fi": ("pads, arpeggio, synthetic, spacious", 100, "lydian"),
    "fantasy": ("harp, airy pads, wonder", 76, "ionian"),
    "kids": ("soft marimba, light, safe", 88, "ionian"),
    "comedy": ("playful pizzicato, light", 104, "ionian"),
    "motivational": ("rising strings, hopeful", 92, "ionian"),
    "inspirational": ("warm piano, choir pad, calm", 70, "ionian"),
    "romance": ("soft piano, gentle, warm", 74, "ionian"),
    "explainer": ("clean plucks, neutral, steady", 100, "dorian"),
    "audiobook": ("almost silent, airy texture", 60, "aeolian"),
    "monologue": ("room tone, quiet, human", 64, "aeolian"),
    "asmr": ("very soft texture, breath, night", 54, "aeolian"),
    "caption": ("short loop, punchy, minimal", 108, "ionian"),
    "satire": ("deadpan loop, muted brass", 100, "dorian"),
    "slice-of-life": ("soft guitar, domestic, unhurried", 78, "ionian"),
    "fable": ("wooden flute, simple, moral", 80, "dorian"),
    "mythology": ("deep drums, choir pad, ancient", 68, "phrygian"),
    "horror-comedy": ("carnival loop, off-key, playful", 108, "phrygian"),
}


def episode_duration(episode: Path) -> float:
    wav = episode / "tts" / f"{episode.name}.wav"
    if not wav.is_file():
        candidates = sorted((episode / "tts").glob("*.wav"))
        if not candidates:
            raise SystemExit(f"FAIL: no WAV in {episode / 'tts'}")
        wav = candidates[0]
    seconds = runtime.probe_seconds(wav)
    if seconds is None:
        raise SystemExit("FAIL: cannot read the WAV duration; is ffprobe installed?")
    return seconds


def local_bed(duration: float, brief: str, bpm: int, mode: str, out: Path) -> Path:
    """Synthesise a deterministic bed. Same brief and duration give the same audio."""
    import wave

    import numpy as np

    sample_rate = 44100
    seed = abs(hash((brief, bpm, mode))) % (2**32)
    rng = random.Random(seed)

    scales = {
        "aeolian": [0, 2, 3, 5, 7, 8, 10],
        "dorian": [0, 2, 3, 5, 7, 9, 10],
        "phrygian": [0, 1, 3, 5, 7, 8, 10],
        "lydian": [0, 2, 4, 6, 7, 9, 11],
        "ionian": [0, 2, 4, 5, 7, 9, 11],
        "minor": [0, 2, 3, 5, 7, 8, 10],
        "pelog": [0, 1, 3, 7, 8],
    }
    scale = scales.get(mode, scales["aeolian"])
    root = rng.choice([110.0, 123.47, 130.81, 146.83, 164.81])
    total = int(duration * sample_rate)
    audio = np.zeros(total, dtype=np.float32)

    beat = 60.0 / bpm
    bar = beat * 4
    bars = max(1, int(math.ceil(duration / bar)))
    progression = [0, 5, 3, 4, 0, 2, 6, 4]

    for index in range(bars):
        degree = progression[index % len(progression)] % len(scale)
        base = root * (2 ** (scale[degree] / 12.0))
        start = int(index * bar * sample_rate)
        length = int(bar * sample_rate)
        if start >= total:
            break
        length = min(length, total - start)
        t = np.arange(length) / sample_rate
        tone = np.zeros(length, dtype=np.float32)
        for harmonic, gain in ((1, 0.55), (2, 0.25), (3, 0.12)):
            tone += gain * np.sin(2 * math.pi * base * harmonic * t)
        envelope = np.minimum(1.0, t / 0.6) * np.exp(-t / (bar * 0.8))
        audio[start : start + length] += (tone * envelope).astype(np.float32) * 0.28

        for _ in range(2):
            note_start = start + int(rng.uniform(0, max(0.0, length - 1)))
            note_len = min(int(beat * 2 * sample_rate), total - note_start)
            if note_len <= 0:
                continue
            nt = np.arange(note_len) / sample_rate
            freq = root * (2 ** (rng.choice(scale) / 12.0)) * 2
            pluck = np.sin(2 * math.pi * freq * nt) * np.exp(-nt / 0.9)
            audio[note_start : note_start + note_len] += pluck.astype(np.float32) * 0.10

    fade = min(int(2.0 * sample_rate), total // 4)
    if fade:
        audio[:fade] *= np.linspace(0.0, 1.0, fade, dtype=np.float32)
        audio[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)

    peak = float(np.max(np.abs(audio))) or 1.0
    pcm = (audio / peak * 0.7 * 32767).astype(np.int16)

    out.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes(pcm.tobytes())
    return out


def fetch_openverse(query: str, duration: float, out: Path) -> tuple[Path, dict] | None:
    """Find and download the longest CC0 track that covers the episode."""
    params = urllib.parse.urlencode(
        {
            "q": query,
            "license": "cc0,pdm",
            "page_size": 20,
            "length": "long",
        }
    )
    request = urllib.request.Request(
        f"{OPENVERSE}?{params}", headers={"User-Agent": USER_AGENT}
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            payload = json.load(response)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
        print(
            f"note: Openverse unreachable ({error}); using the local bed",
            file=sys.stderr,
        )
        return None

    for result in payload.get("results", []):
        seconds = (result.get("duration") or 0) / 1000
        url = result.get("url")
        if not url or seconds < duration * 0.9:
            continue
        try:
            download = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(download, timeout=60) as response:
                data = response.read()
        except (urllib.error.URLError, TimeoutError):
            continue
        if len(data) < 50_000:
            continue
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(data)
        return out, {
            "title": result.get("title", ""),
            "creator": result.get("creator", ""),
            "license": result.get("license", "cc0"),
            "source": result.get("foreign_landing_url") or url,
        }
    return None


def mix(episode: Path, bed: Path, out: Path, duck: bool = True) -> int:
    """Burn the bed under the narration, ducked and mastered to -14 LUFS."""
    ffmpeg, _ = runtime.require_ffmpeg()
    wav = episode / "tts" / f"{episode.name}.wav"
    if not wav.is_file():
        candidates = sorted((episode / "tts").glob("*.wav"))
        if not candidates:
            raise SystemExit(f"FAIL: no WAV in {episode / 'tts'}")
        wav = candidates[0]

    filters = "[0:a]aformat=channel_layouts=stereo[narr]"
    filters += ";[1:a]aformat=channel_layouts=stereo,volume=0.22[bed]"
    if duck:
        filters += (
            ";[bed][narr]sidechaincompress=threshold=0.02:ratio=7:"
            "attack=25:release=450[bedduck]"
        )
        filters += ";[narr][bedduck]amix=inputs=2:duration=first:normalize=0[mixed]"
    else:
        filters += ";[narr][bed]amix=inputs=2:duration=first:normalize=0[mixed]"
    filters += ";[mixed]loudnorm=I=-14:TP=-1.5:LRA=11[out]"

    out.parent.mkdir(parents=True, exist_ok=True)
    command = [
        ffmpeg,
        "-y",
        "-v",
        "error",
        "-i",
        str(wav),
        "-stream_loop",
        "-1",
        "-i",
        str(bed),
        "-filter_complex",
        filters,
        "-map",
        "[out]",
        "-c:a",
        "pcm_s16le",
        str(out),
    ]
    if subprocess.run(command, capture_output=True).returncode != 0:
        raise SystemExit("FAIL: ffmpeg could not mix the audio")
    print(f"OK: {out}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("episode", type=Path)
    parser.add_argument(
        "--source", choices=["auto", "local", "openverse", "none"], default="auto"
    )
    parser.add_argument("--query", help="Openverse search terms")
    parser.add_argument("--brief", help="local synth description")
    parser.add_argument(
        "--no-duck", action="store_true", help="mix without a compressor"
    )
    parser.add_argument("--no-install", action="store_true")
    args = parser.parse_args()

    if not args.no_install:
        runtime.ensure_deps(install=False)
    runtime.require_ffmpeg()

    episode = args.episode.resolve()
    work = episode / "video"
    direction = (
        json.loads((work / "direction.json").read_text(encoding="utf-8"))
        if (work / "direction.json").is_file()
        else {}
    )
    category = direction.get("category") or (
        episode.parts[-3] if len(episode.parts) >= 3 else "neutral"
    )
    duration = episode_duration(episode)

    final = work / f"{episode.name}.wav"

    if args.source == "none":
        return _passthrough(episode, final)

    user_bed = next(
        (p for p in (episode / "audio").glob("music.*") if p.is_file()), None
    )
    if user_bed and args.source in {"auto", "local"}:
        print(f"music: user file {user_bed.name}")
        return mix(episode, user_bed, final, duck=not args.no_duck)

    brief, bpm, mode = BRIEFS.get(category, ("neutral texture, slow", 72, "aeolian"))
    if args.brief:
        brief = args.brief

    if args.source in {"auto", "openverse"}:
        query = args.query or brief.split(",")[0].strip()
        found = fetch_openverse(query, duration, work / "music-source.mp3")
        if found:
            path, credit = found
            credits = work / "credits.txt"
            credits.write_text(
                f"music: {credit['title']}\nby: {credit['creator']}\n"
                f"license: {credit['license']} (attribution not required)\n"
                f"source: {credit['source']}\n",
                encoding="utf-8",
            )
            print(
                f"music: {credit['title']} by {credit['creator']} "
                f"({LICENSE_SUMMARY}); credit in {credits}"
            )
            return mix(episode, path, final, duck=not args.no_duck)
        if args.source == "openverse":
            print("note: no CC0 track found; using the local bed", file=sys.stderr)

    bed = local_bed(duration, brief, bpm, mode, work / "music-bed.wav")
    print(f"music: local bed ({brief})")
    return mix(episode, bed, final, duck=not args.no_duck)


def _passthrough(episode: Path, out: Path) -> int:
    """Normalise the narration alone, for episodes that should have no music."""
    ffmpeg, _ = runtime.require_ffmpeg()
    wav = episode / "tts" / f"{episode.name}.wav"
    if not wav.is_file():
        candidates = sorted((episode / "tts").glob("*.wav"))
        if not candidates:
            raise SystemExit(f"FAIL: no WAV in {episode / 'tts'}")
        wav = candidates[0]
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-v",
            "error",
            "-i",
            str(wav),
            "-af",
            "loudnorm=I=-14:TP=-1.5:LRA=11",
            "-c:a",
            "pcm_s16le",
            str(out),
        ],
        check=True,
    )
    print(f"OK: {out} (narration only, -14 LUFS)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
