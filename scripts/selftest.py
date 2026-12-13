#!/usr/bin/env python3
"""Assert the tables, the docs, and the portability rules still agree.

Run after changing any table. CI runs the same file. Stdlib only, so it works
before the venv exists.
"""

import re
import sys
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "scripts"))

import plan  # noqa: E402
import render  # noqa: E402

# --- tables -------------------------------------------------------------------

assert len(plan.FORMATS) == 12, len(plan.FORMATS)
assert set(plan.FORMATS) == {
    "asmr",
    "audiobook",
    "caption",
    "comic",
    "documentary",
    "explainer",
    "monologue",
    "picture-book",
    "stickman",
    "trailer",
    "visual-novel",
    "whiteboard",
}, sorted(plan.FORMATS)

assert len(plan.CATEGORY_STYLE) == 23, len(plan.CATEGORY_STYLE)
assert "history" in plan.CATEGORY_STYLE, (
    "history must be styled like any other category"
)

for fmt, (renderer, per_minute, palette) in plan.FORMATS.items():
    assert renderer in {"procedural", "html"}, (fmt, renderer)
    assert 1 <= per_minute <= 30, (fmt, per_minute)
    assert palette, fmt

# Every format on the bits-narasi side must have a renderer here, and vice versa.
NARASI_FORMATS = {
    "asmr",
    "audiobook",
    "caption",
    "comic",
    "documentary",
    "explainer",
    "monologue",
    "picture-book",
    "stickman",
    "trailer",
    "visual-novel",
    "whiteboard",
}
assert set(plan.FORMATS) == NARASI_FORMATS, {
    "missing here": sorted(NARASI_FORMATS - set(plan.FORMATS)),
    "unknown here": sorted(set(plan.FORMATS) - NARASI_FORMATS),
}

# --- docs mirror the code -----------------------------------------------------

style_doc = (SKILL / "references" / "style-guide.md").read_text(encoding="utf-8")
documented = set(re.findall(r"\| `([a-z-]+)` \|", style_doc))
documented |= set(re.findall(r"^\| `([a-z-]+)` \|", style_doc, re.MULTILINE))
missing = set(plan.CATEGORY_STYLE) - documented
assert not missing, {"categories absent from style-guide.md": sorted(missing)}

renderer_doc = (SKILL / "references" / "renderers.md").read_text(encoding="utf-8")
for renderer in {"procedural", "html"}:
    assert f"`{renderer}`" in renderer_doc, renderer
# Each format must be listed under the adapter it names, so the map and the doc
# cannot drift apart.
for fmt, (renderer, _per_minute, _palette) in plan.FORMATS.items():
    section = renderer_doc.split(f"## `{renderer}`")[-1]
    assert f"`{fmt}`" in section.split("## ")[0], {
        f"{fmt} renders with {renderer} but renderers.md does not list it there"
    }

# The browser adapter is real: the template it drives must exist and expose seek().
template = (SKILL / "scripts" / "templates" / "stage.html").read_text(encoding="utf-8")
assert "window.seek" in template, "stage.html must expose window.seek for the renderer"
for fmt in {f for f, (r, _, _) in plan.FORMATS.items() if r == "html"}:
    assert f'data-format="{fmt}"' in template, f"stage.html has no CSS for {fmt}"

# Orientation is a decision, not a guess: every format is either explicitly
# vertical or explicitly landscape.
assert render.VERTICAL_FORMATS <= set(plan.FORMATS), sorted(
    render.VERTICAL_FORMATS - set(plan.FORMATS)
)

# The render must pick a mixed track when one exists, else the raw narration.
import tempfile  # noqa: E402

with tempfile.TemporaryDirectory() as tmp:
    episode = Path(tmp) / "ep01"
    (episode / "video").mkdir(parents=True)
    (episode / "tts").mkdir()
    (episode / "tts" / "ep01.wav").write_bytes(b"")
    assert (
        render.pick_audio(episode, {"audio": "tts/ep01.wav"})
        == episode / "tts" / "ep01.wav"
    )
    (episode / "video" / "ep01.wav").write_bytes(b"")
    assert (
        render.pick_audio(episode, {"audio": "tts/ep01.wav"})
        == episode / "video" / "ep01.wav"
    )

# --- behaviour (no audio needed) ---------------------------------------------

# A caption must never be scheduled before the speech that carries it.
cues = [
    {"index": 0, "text": "a", "start": 0.0, "end": 1.0, "source": "asr"},
    {"index": 1, "text": "b", "start": 1.2, "end": 2.0, "source": "asr"},
]
assert render.sync_problems(cues, {}) == []

# Cut times are pushed into a real pause, not left mid-syllable.
gaps = [(1.9, 2.3)]
assert plan.snap(2.0, gaps) == 2.1, plan.snap(2.0, gaps)
assert plan.snap(2.05, gaps) == 2.1, plan.snap(2.05, gaps)

# Shot building never emits a sub-minimum shot in the middle of the film.
shots = plan.build(30.0, 8, gaps, cues)
for i, shot in enumerate(shots):
    if i not in (0, len(shots) - 1):
        assert shot["duration"] >= plan.MIN_SHOT - 0.01, shot

# The path contract: <format>/<category>/<title>/epNN.
import tempfile  # noqa: E402

with tempfile.TemporaryDirectory() as tmp:
    episode = Path(tmp) / "stickman" / "horror" / "zombie-di-kos" / "ep01"
    episode.mkdir(parents=True)
    assert plan.resolve(episode) == ("stickman", "horror", "zombie-di-kos")

# --- portability --------------------------------------------------------------

# The skill must work from any install path on any machine, so no tracked file may
# contain an absolute path that only exists on this one.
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

# Skill scripts must locate the skill through __file__, never a fixed directory.
runtime_src = (SKILL / "scripts" / "runtime.py").read_text(encoding="utf-8")
assert "Path(__file__)" in runtime_src

print(
    f"ok: {len(plan.FORMATS)} formats, {len(plan.CATEGORY_STYLE)} categories, "
    f"2 renderers"
)
