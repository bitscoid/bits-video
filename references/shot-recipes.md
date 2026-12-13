# Shot recipes

A shot is a time range, a scale, a motion, and a small number of objects. These recipes
are starting points; `plan.py` already assigns scale and motion, so most episodes need
no hand editing.

## Timeline rules

| Rule | Value | Why |
|---|---|---|
| Minimum shot | 2.3 s | shorter reads as a flash, not a shot |
| Maximum shot | 7.5 s | longer loses attention before the next beat |
| Target average | 3.0-4.5 s | matches the measured reference rhythm |
| Cut placement | middle of a pause >= 0.28 s | a cut inside a word is audible and ugly |
| Scale change | every cut | two wides in a row flatten the film |
| Last shot | `pull_out` | gives the ear a place to land |

## Scale

| Scale | Figure height | Use for |
|---|---|---|
| wide | 10-18% of frame height | establishing, landscape, distance, isolation |
| medium | 30-45% | action and dialogue, the workhorse |
| close | 60-75% of height, cropped | a single emotion, an object, a decision |

Never crop a close-up so tightly that the figure reads as a body without a head.

## Per-format recipes

### `stickman`

- One drawn beat per paragraph, hard cuts, no dissolves.
- Vary scale every cut: wide exterior, medium interior, close on a hand or object.
- At the tense point, insert one object shot: a helmet, a watch, a key.
- Figures are joints only. Emotion comes from posture, never from a face.

### `whiteboard`

- One object drawn per beat, as if hand-made, staying on screen until the next.
- Camera stays still. The drawing is the motion.
- A caption under the object is allowed; the bottom band stays clear for subtitles.

### `comic`

- Treat each beat as a panel: strong border, flat colour, one accent.
- Cut hard between panels. No push or zoom.
- A panel may hold two characters facing each other; keep the gap between them.

### `picture-book`

- One image per beat, held a little long, slow easing.
- Big simple shapes, one focal object, warm light.
- No sharp corners, no high contrast edges.

### `audiobook`

- Text is the image. One phrase on screen at a time, generous margins.
- A faint texture moves behind the type so the frame is not dead.
- Never show more than eight words at once.

### `asmr`

- Very slow. A shot may last the whole beat.
- Texture over content: rain on a window, fabric, steam, a dim lamp.
- No sudden volume, no sudden cut, no bright accent.

### `documentary`

- One still or b-roll clip per beat, slow drift or push.
- Caption in the lower third; the image lives above it.
- A cut may be hidden under a wide establishing shot.

### `explainer`

- One idea per beat, one diagram, arrows only when they carry meaning.
- Numbers appear as they are spoken, not before.
- Leave space: a busy explainer frame reads as static.

### `monologue`

- One figure, fixed framing, small movement.
- The type is the second character; let it react.
- Long shots are fine when the face would be doing the work.

### `trailer`

- Short, sharp beats. Cut on the pause, sometimes on the syllable.
- Big type, one word or one phrase per card.
- Build: still, faster, faster, stop. Silence before the last line is a tool.

### `visual-novel`

- Dialogue framing: a speaker on the left, a listener off-centre.
- Show who speaks with a name label above the caption, and never two labels at once.
- Choices are cards, not menus.

### `caption`

- One card per paragraph. One idea per card.
- Bold, short, centred. The card is the whole frame.

## Objects worth adding

Cheap to draw, strong in a frame: a door, a window, a lamp post, a chair, a table, a
boat, a fence, a road, a hill line, rain, fog, dust, a clock, a key, a suitcase.

Objects that cost more than they give: crowds, detailed machinery, faces, hands with
individual fingers, readable signage in a small frame.

## Checking a shot before the full render

Dump the frame, then look at it:

```bash
python scripts/render.py <episode-dir> --stills 12.5 --draft
```

Look for: a figure sunk into the ground, a caption over a bright patch, an empty frame,
a silhouette that reads as a blob. Fix the storyboard, dump again.
