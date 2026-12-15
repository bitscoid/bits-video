#!/usr/bin/env python3
"""Assert the skill still has no visual library and the contracts still hold.

Run after changing a driver, the beat planner, or the approval gate. Stdlib only
for the structural checks; `--full` renders two small synthetic episodes and needs
ffmpeg (plus Playwright for the seek engine).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
import wave
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
SCRIPTS = SKILL / "scripts"
sys.path.insert(0, str(SCRIPTS))

import beats  # noqa: E402
import check  # noqa: E402
import cues as cue_mod  # noqa: E402
import pipeline  # noqa: E402
import runtime  # noqa: E402
from drivers import common  # noqa: E402

# --- no visual library --------------------------------------------------------

BANNED = (
    "scripts/motifs.py",
    "scripts/looks.py",
    "scripts/motion_plan.py",
    "scripts/motion_renderer.py",
    "scripts/html_renderer.py",
    "scripts/plan.py",
    "scripts/render.py",
    "scripts/templates",
    "references",
)
for relative in BANNED:
    path = SKILL / relative
    assert not path.exists(), f"{relative} must not ship; it turns into a template"

for required in (
    "SKILL.md",
    "scripts/cues.py",
    "scripts/beats.py",
    "scripts/pipeline.py",
    "scripts/check.py",
    "scripts/music.py",
    "scripts/selftest.py",
    "scripts/drivers/seek.py",
    "scripts/drivers/procedural.py",
    "scripts/drivers/remotion.py",
    "scripts/drivers/command.py",
    "scripts/drivers/common.py",
):
    assert (SKILL / required).is_file(), f"missing {required}"

skill_text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
for engine in ("seek", "procedural", "remotion", "command"):
    assert f"`{engine}`" in skill_text, f"SKILL.md does not document {engine}"
assert "approval.json" in skill_text
assert "No visual library" in skill_text or "no visual library" in skill_text

# --- sizing and text ----------------------------------------------------------

assert common.FPS == 30
assert common.parse_aspect("16:9") == (1920, 1080)
assert common.parse_aspect("9:16") == (1080, 1920)
assert common.parse_aspect("1:1") == (1080, 1080)
assert common.parse_aspect("640x360") == (640, 360)
assert common.parse_aspect("16:9", draft=True) == (960, 540)
assert beats.clean("  <short pause>  halo   dunia ") == "halo dunia"

# --- beat planner -------------------------------------------------------------

cues = [
    {"start": 0.0, "end": 1.0, "text": "satu"},
    {"start": 1.5, "end": 3.0, "text": "dua"},
    {"start": 3.5, "end": 5.0, "text": "tiga"},
    {"start": 5.5, "end": 7.0, "text": "empat"},
    {"start": 7.5, "end": 9.0, "text": "lima"},
]
scenes, warnings = beats.build_scenes(10.0, cues, min_shot=2.0, max_shot=4.5)
assert scenes[0]["start"] == 0.0
assert abs(scenes[-1]["end"] - 10.0) < 1e-6
for scene in scenes:
    assert scene["end"] > scene["start"], scene
    assert scene["intent"] == ""
for index, scene in enumerate(scenes):
    boundary = scene["start"]
    if index == 0:
        continue
    # A cut must not land inside a spoken sentence.
    for cue in cues:
        assert not (cue["start"] < boundary < cue["end"]), (boundary, cue)

# --- approval gate ------------------------------------------------------------

with tempfile.TemporaryDirectory(prefix="bits-selftest-") as tmp:
    episode = Path(tmp) / "stickman" / "horror" / "uji" / "ep01"
    (episode / "video").mkdir(parents=True)
    (episode / "tts").mkdir()
    (episode / "tts" / "ep01.wav").write_bytes(b"")
    assert pipeline.resolve_episode(episode) == ("stickman", "horror", "uji")
    approved, _payload = pipeline.approval_state(episode)
    assert not approved
    (episode / "video" / "approval.json").write_text(
        json.dumps({"approved": True}), encoding="utf-8"
    )
    approved, _payload = pipeline.approval_state(episode)
    assert approved

# --- meta.json decides the frame shape ----------------------------------------

with tempfile.TemporaryDirectory(prefix="bits-selftest-") as tmp:
    episode = Path(tmp) / "stickman" / "horror" / "uji" / "ep01"
    (episode / "video").mkdir(parents=True)
    (episode / "meta.json").write_text(
        json.dumps({"mode": "short", "aspect": "9:16", "ceiling": 60}),
        encoding="utf-8",
    )
    direction = {
        "engine": "command",
        "aspect": "16:9",
        "concept": "test",
        "palette": {"bg": "#000000"},
        "caption": "word",
        "caption_style": "bottom band, one line, word pop",
        "render": {"command": ["true", "{out}"]},
    }
    board = {
        "fps": 30,
        "duration": 10.0,
        "scenes": [{"i": 0, "start": 0.0, "end": 2.0}],
    }
    problems, _warnings = pipeline.validate(episode, direction, board, [], 10.0)
    assert any("meta.json" in p for p in problems), problems
    direction["aspect"] = "9:16"
    problems, _warnings = pipeline.validate(episode, direction, board, [], 10.0)
    assert not any("meta.json" in p for p in problems), problems
    _problems, warnings = pipeline.validate(episode, direction, board, [], 75.0)
    assert any("ceiling" in w for w in warnings), warnings

# --- word timings for kinetic captions ---------------------------------------

words = [(0.0, 0.40, "Halo,"), (0.45, 0.90, "dunia.")]
# Narration markers are directions, not spoken words: the script split drops them.
markers = tempfile.TemporaryDirectory(prefix="bits-selftest-marker-")
marker_episode = Path(markers.name) / "ep01"
marker_episode.mkdir(parents=True)
(marker_episode / "narrator-script.txt").write_text(
    "Ibu tidak menjawab. <short pause> Jarumnya tetap turun naik.", encoding="utf-8"
)
assert cue_mod.script_sentences(marker_episode) == [
    "Ibu tidak menjawab.",
    "Jarumnya tetap turun naik.",
], cue_mod.script_sentences(marker_episode)
markers.cleanup()
assert len(cue_mod.align(words, ["Halo dunia."], 1.0)) == 1
assert cue_mod.words_payload(words) == [
    {"start": 0.0, "end": 0.4, "text": "Halo,"},
    {"start": 0.45, "end": 0.9, "text": "dunia."},
], cue_mod.words_payload(words)

# --- validation and sync ------------------------------------------------------

with tempfile.TemporaryDirectory(prefix="bits-selftest-") as tmp:
    episode = Path(tmp) / "stickman" / "horror" / "uji" / "ep01"
    (episode / "video").mkdir(parents=True)
    (episode / "meta.json").write_text(
        json.dumps({"mode": "short", "aspect": "1:1", "ceiling": 60}),
        encoding="utf-8",
    )
    (episode / "video" / "scene.py").write_text(
        "def render(t, width, height):\n    return None\n", encoding="utf-8"
    )
    direction = {
        "engine": "procedural",
        "aspect": "1:1",
        "concept": "a test",
        "palette": {"bg": "#000000", "fg": "#111111", "accent": "#222222"},
        "caption": "word",
        "caption_style": "bottom band, one line, word pop",
    }
    board = {
        "fps": 30,
        "duration": 10.0,
        "scenes": [
            {"i": 0, "start": 0.0, "end": 5.0, "intent": "a"},
            {"i": 1, "start": 5.0, "end": 10.0, "intent": "b"},
        ],
    }
    cues_list = [
        {"start": 0.0, "end": 5.0, "text": "a"},
        {"start": 5.0, "end": 10.0, "text": "b"},
    ]
    problems, warnings = pipeline.validate(episode, direction, board, cues_list, 10.0)
    assert not problems, problems
    assert any("approval" in warning for warning in warnings), warnings
    direction["caption"] = ""
    problems, _warnings = pipeline.validate(episode, direction, board, cues_list, 10.0)
    assert any("captions are mandatory" in p for p in problems), problems
    direction["caption"] = "word"
    problems, _warnings = pipeline.validate(episode, direction, board, [], 10.0)
    assert any("cues.json is empty" in p for p in problems), problems

    direction["engine"] = "nope"
    problems, _warnings = pipeline.validate(episode, direction, board, [], 10.0)
    assert any("engine" in problem for problem in problems)

assert pipeline.sync_problems(
    [
        {"start": 0.0, "end": 1.0},
        {"start": 0.5, "end": 2.0},
    ],
    3.0,
)
assert not pipeline.sync_problems(
    [{"start": 0.0, "end": 1.0}, {"start": 1.2, "end": 2.0}], 3.0
)

# --- pixel diff ---------------------------------------------------------------

assert check.mean_abs_diff(b"\x00\x00", b"\x00\x00") == 0.0
assert check.mean_abs_diff(b"\x00\x00", b"\x10\x10") == 16.0

# --- portability --------------------------------------------------------------

ALLOWED_PREFIXES = (
    "/usr/bin",
    "/usr/local/bin",
    "/bin",
    "/snap/bin",
    "/opt/homebrew/bin",
    "/opt/local/bin",
    "/usr/share/fonts",
    "/System/Library",
    "/Library/Fonts",
    "C:/Windows",
    "/dev/null",
)
OFFENDERS: list[str] = []
PATTERN = re.compile(r"(?<![\w-])/(?:root|home)/[\w.-]+")
for path in SKILL.rglob("*"):
    if not path.is_file() or path.suffix not in {".py", ".md", ".json", ".txt", ".yml"}:
        continue
    if ".venv" in path.parts or "__pycache__" in path.parts:
        continue
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        for match in PATTERN.finditer(line):
            if not match.group(0).startswith(ALLOWED_PREFIXES):
                OFFENDERS.append(
                    f"{path.relative_to(SKILL)}:{number}: {match.group(0)}"
                )
assert not OFFENDERS, OFFENDERS

runtime_src = (SKILL / "scripts" / "runtime.py").read_text(encoding="utf-8")
assert "Path(__file__)" in runtime_src

# --- optional end-to-end ------------------------------------------------------


def _fixture(root: Path, engine: str) -> Path:
    episode = root / "stickman" / "test" / "fixture" / "ep01"
    (episode / "video").mkdir(parents=True, exist_ok=True)
    (episode / "tts").mkdir(exist_ok=True)
    with wave.open(str(episode / "tts" / "ep01.wav"), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(44100)
        handle.writeframes(b"\x00\x00" * 44100 * 2)
    (episode / "narrator-script.txt").write_text("Uji.", encoding="utf-8")
    (episode / "meta.json").write_text(
        json.dumps({"mode": "short", "aspect": "1:1", "ceiling": 60}),
        encoding="utf-8",
    )
    (episode / "cues.json").write_text(
        json.dumps(
            {
                "duration": 2.0,
                "cues": [{"index": 0, "text": "Uji.", "start": 0.1, "end": 1.8}],
            }
        ),
        encoding="utf-8",
    )
    direction = {
        "format": "stickman",
        "category": "test",
        "aspect": "1:1",
        "engine": engine,
        "why": "selftest",
        "concept": "a moving rectangle",
        "palette": {"bg": "#101020", "fg": "#f0b040", "accent": "#f0b040"},
        "caption": "sentence",
        "caption_style": "bottom band, full sentence, soft fade",
        "assets": "none",
    }
    if engine == "seek":
        direction["seek"] = {"entry": "index.html"}
        (episode / "video" / "index.html").write_text(
            """<!doctype html><meta charset="utf-8">
<style>html,body{margin:0;width:100%;height:100%;overflow:hidden;background:#101020}
#box{position:absolute;left:0;top:40%;width:30%;height:20%;background:#f0b040}</style>
<div id="box"></div>
<script>
window.DURATION = 2;
window.seek = (t) => {
  const x = (t % 2) / 2 * 70;
  document.getElementById('box').style.transform = `translateX(${x}vw)`;
};
</script>""",
            encoding="utf-8",
        )
    else:
        direction["engine"] = "procedural"
        (episode / "video" / "scene.py").write_text(
            """from PIL import Image, ImageDraw

def render(t, width, height):
    image = Image.new("RGB", (width, height), (16, 16, 32))
    draw = ImageDraw.Draw(image)
    x = int((t % 2) / 2 * width)
    draw.rectangle([x, height // 3, x + width // 4, height // 2], fill=(240, 176, 64))
    return image
""",
            encoding="utf-8",
        )
    (episode / "video" / "direction.json").write_text(
        json.dumps(direction, ensure_ascii=False), encoding="utf-8"
    )
    (episode / "video" / "beats.json").write_text(
        json.dumps(
            {
                "fps": 30,
                "duration": 2.0,
                "scenes": [
                    {
                        "i": 0,
                        "start": 0.0,
                        "end": 2.0,
                        "intent": "test",
                        "caption": "",
                        "device": "rectangle",
                        "camera": "",
                        "transition": "cut",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    return episode


def _full() -> None:
    _, _ = runtime.require_ffmpeg()
    try:
        import PIL  # noqa: F401
    except ImportError:
        print("skip: Pillow not installed")
        return
    with tempfile.TemporaryDirectory(prefix="bits-selftest-full-") as tmp:
        root = Path(tmp)
        episode = _fixture(root, "procedural")
        direction, board, cues, wav, duration = pipeline.load_episode(episode)
        out = episode / "video" / "test.mp4"
        code = pipeline.render_episode(
            episode,
            direction,
            board,
            cues,
            wav,
            duration,
            out,
            0.0,
            2.0,
            True,
            None,
            None,
            None,
            0.0,
            True,
        )
        assert code == 0, "procedural fixture failed"
        assert common.has_audio(out)
        assert abs((runtime.probe_seconds(out) or 0) - 2.0) < 0.3

        status = runtime.ensure_playwright_browser(install=False)
        if not status.startswith("ready"):
            print(f"skip seek fixture: {status}")
            return
        seek_episode = _fixture(root, "seek")
        direction, board, cues, wav, duration = pipeline.load_episode(seek_episode)
        seek_out = seek_episode / "video" / "test.mp4"
        code = pipeline.render_episode(
            seek_episode,
            direction,
            board,
            cues,
            wav,
            duration,
            seek_out,
            0.0,
            2.0,
            True,
            None,
            None,
            None,
            0.0,
            True,
        )
        assert code == 0, "seek fixture failed"
        assert common.has_audio(seek_out)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--full", action="store_true", help="render two tiny synthetic episodes"
    )
    args = parser.parse_args()
    if args.full:
        _full()
    print(
        "ok: no visual library, 4 engine contracts, pause-aware beats, "
        "approval gate, portability"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
