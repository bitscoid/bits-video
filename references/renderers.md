# Renderers

Two adapters ship today. Each one owns one way of producing frames, and the format
table in `scripts/plan.py` decides which one an episode uses. Adding a third adapter
means adding a row to `FORMATS` and a file here, nothing else.

`--renderer auto` is the default: it reads the format and picks. An explicit
`--renderer` always wins, because taste sometimes beats the map.

## `procedural` (default)

Draws frames in Python with Pillow and pipes raw RGB to ffmpeg.

| Attribute | Value |
|---|---|
| Needs | Pillow, numpy, ffmpeg |
| Browser | none |
| Determinism | full: a frame is a pure function of `t` and the storyboard |
| Speed | ~2-5 ms per frame at 1080x1920 with a few shapes |
| Strength | silhouettes, flat colour, paper textures, simple figures, kinetic type blocks |
| Weakness | no complex typography layout, no DOM, no web fonts |

Formats on this adapter: `stickman`, `whiteboard`, `comic`, `picture-book`,
`audiobook`, `asmr`.

Why: these formats either have a hard `visual` rule (a drawable object per beat) or
almost no visual demand at all. Both cases are cheaper in pure Python than in a
browser, and neither needs text layout beyond one centred caption.

## `html`

Writes an HTML composition with a CSS/GSAP timeline and renders it with a headless
browser.

| Attribute | Value |
|---|---|
| Needs | node, a Chromium the adapter can launch, ffmpeg |
| Browser | required |
| Determinism | high: the timeline is seeked frame by frame, not played in real time |
| Speed | slower cold start, faster for text-heavy layouts |
| Strength | real typography, multi-column layouts, diagrams, photo b-roll, transitions |
| Weakness | needs a working browser; harder to debug than a Python frame function |

Formats on this adapter: `documentary`, `explainer`, `monologue`, `trailer`,
`visual-novel`, `caption`.

Why: these either carry a lot of text (`caption`, `trailer`, `explainer`) or need
real stills and compositing (`documentary`, `monologue`), where the browser's layout
engine does work that would be painful to reimplement.

## Not shipped, on purpose

- **Canvas inside Chromium.** A JavaScript frame engine is a third mental model for
  the same result `procedural` already produces. Add it only if a format needs
  particle or physics work that Pillow cannot do.
- **Remotion.** Licensed per company size: free for individuals and teams of three or
  fewer, then $0.01 per render or $25 per seat. A skill that may be installed by a
  larger team cannot make it the default. It is a valid override if the user already
  has a license: swap the `html` adapter for it, since both produce frames from a
  timed component tree.

## The contract every adapter must honour

1. Given `storyboard.json` and `cues.json`, produce frames for an exact time range.
2. Never invent a duration. The timeline comes from the WAV.
3. Accept `--draft` and `--range START END`.
4. Write the file, then return; verification happens in `render.py`, not in the adapter.
5. Report a clear error when its dependency is missing, naming the command that
   installs it.

`selftest.py` fails when a format names an adapter that this file does not document.
