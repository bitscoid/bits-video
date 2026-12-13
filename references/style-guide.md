# Style guide

Each category picks a palette, a motion language, and a few rules about what may
appear on screen. The category comes from the episode's folder path, so nothing has
to be asked.

Palette names map to `PALETTES` in `scripts/render.py`. A palette is only a starting
point: the four colours that matter are `bg` (paper), `far` (distance), `fg`
(silhouette), and `accent` (the one or two things the eye should find).

## Format to renderer

| format | renderer | shots/min | palette family | why |
|---|---|---|---|---|
| `stickman` | `procedural` | 14 | silhouette | flat figures, hard cuts |
| `whiteboard` | `procedural` | 10 | paper | one drawn object per beat |
| `comic` | `procedural` | 12 | panel | strong panels, hard cuts |
| `picture-book` | `procedural` | 9 | pastel | slow, gentle, one image per beat |
| `audiobook` | `procedural` | 6 | quiet | calm type, minimal movement |
| `asmr` | `procedural` | 5 | hush | very slow, texture over content |
| `documentary` | `html` | 8 | archive | stills and b-roll, long narration |
| `explainer` | `html` | 12 | diagram | diagrams, numbers, text layout |
| `monologue` | `html` | 8 | stage | one figure plus type |
| `trailer` | `html` | 18 | kinetic | fast cuts, big type |
| `visual-novel` | `html` | 10 | nocturne | dialogue framing, choices |
| `caption` | `html` | 16 | card | one card per paragraph |

## Category to style

| slug | palette | motion | rule |
|---|---|---|---|
| `inspirational` | `warm-dawn` | slow push-in | light and sky, one person |
| `motivational` | `uphill-dawn` | rising | path, dawn, forward motion |
| `kids` | `soft-night` | gentle sway | soft shapes, nothing sharp |
| `horror` | `amber-dark` | almost still | shadow, door, one light source |
| `horror-comedy` | `amber-comic` | off-beat | the scare lands as a joke |
| `comedy` | `bright-pop` | bouncy | bold flat colour, clear beats |
| `slice-of-life` | `muted-day` | static | domestic objects, window light |
| `mystery` | `blue-rain` | drift | rain, wet surfaces, one clue |
| `thriller` | `cold-steel` | tight | hard cuts, no comfort |
| `sci-fi` | `neon-vacuum` | slow glide | invented tech, no real weapons |
| `fantasy` | `parchment` | float | invented rules, warm light |
| `folklore` | `amber-dark` | ritual pace | silhouettes, one accent colour |
| `mythology` | `stone-gold` | solemn | stone, gold, distance |
| `fable` | `ink-sage` | simple | a moral, not a lecture |
| `drama` | `window-light` | still | interiors, faces turned away |
| `action` | `dust-orange` | fast cuts | motion over detail |
| `satire` | `flat-office` | deadpan | institutions, not individuals |
| `historical` | `sepia` | steady | period detail, clearly fiction |
| `history` | `archive-sepia` | steady | documents, maps, ruins |
| `biography` | `portrait-brown` | slow | one silhouette, era objects |
| `true-crime` | `evidence-grey` | methodical | maps, timelines, no gore |
| `romance` | `golden-blur` | soft drift | two figures, distance closing |
| `explainer` | `diagram-white` | precise | one idea per beat, arrows |

## Rules that hold for every category

- **One accent colour per shot.** A second one is only allowed when it carries meaning:
  a lit window, a white helmet, a watch face.
- **The bottom band stays dark or quiet.** Subtitles sit there. Nothing important lives
  below 66% of the height.
- **A cut lands on a speech pause of at least 0.28 s.** A cut inside a word is visible.
- **Every shot moves a little.** Dust, fog drift, a slow push-in, a blinking light. A
  truly static frame reads as a slide.
- **No watermark, no end card.** The episode ends when the audio ends.

## When the user names a look

"Lebih gelap", "lebih terang", "jangan ada orang", "gaya wayang" all override the
table. Change the palette and motion, keep the rules. Say which palette you switched
to in one line.
