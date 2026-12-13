# Contributing

## Before a pull request

```bash
python -m py_compile scripts/*.py
python scripts/selftest.py
```

`selftest.py` is the gate. It asserts the format table, the category table, the
renderer map, the doc tables that mirror them, the shot planner behaviour, and the
portability rule (no tracked file may contain an absolute path from one machine).
CI runs the same file, so a green local run means a green CI run.

## Changing a table

`scripts/plan.py` holds `FORMATS` and `CATEGORY_STYLE`. They must stay in step with
`bits-narasi`'s `check_script.py`: 12 formats, 23 categories. When `bits-narasi` adds
one, add it here and to `references/style-guide.md` in the same pull request, or
`selftest.py` fails on purpose.

## Changing a renderer

Each adapter must keep the contract in `references/renderers.md`: accept
`storyboard.json` and `cues.json`, produce frames for an exact time range, honour
`--draft` and `--range`, never invent a duration, and fail with the install command
when its dependency is missing. `render.py` owns verification, not the adapter.

## Adding a format to the browser adapter

1. Add the CSS block keyed by `.stage[data-format="<slug>"]` in
   `scripts/templates/stage.html`.
2. Add the case in `contentFor()`.
3. Point the format at `html` in `plan.py`.
4. Run `selftest.py`: it fails until the template has a block for every `html` format.

## House style

Python 3.9+, stdlib first, no new dependency without a reason written in the file
that needs it. Comments explain a decision or a trap, never restate the code. Every
non-obvious fix leaves a short note saying what broke, so the next person does not
relearn it.

## Commit messages

One line, imperative, what changed and why: `fix: resample WAV to 16 kHz before ASR`.
