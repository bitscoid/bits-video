# Contributing

## Installing it

The installed skill is a copy of this repo, never a clone:

```bash
rsync -a --delete --exclude .git --exclude .venv \
  bits-video/ ~/.config/opencode/skills/bits-video/
```

Do not `git clone` into the skill directory. A leftover `.git` from an older
layout makes the tree look dirty and invites `git checkout .`, which restores
the files this repo has deleted and silently undoes the install.

## Before a pull request

```bash
python -m py_compile scripts/*.py scripts/drivers/*.py
python scripts/selftest.py
python scripts/selftest.py --full   # renders a tiny synthetic episode; needs ffmpeg
```

`selftest.py` is the gate. It asserts the skill has no visual library, the engine
contracts are intact, the beat planner cuts on pauses, the approval gate refuses a
full render, and no tracked file contains an absolute path from one machine.

## The line that must not move

The skill owns mechanics: timing, drivers, muxing, checks, approval. The episode
owns art: direction, palette, type, scene code, assets. A pull request that adds a
shared motif, palette table, shot recipe, HTML template, or example episode is
rejected even if it looks good. Those become a house style, and a house style is
what this skill exists to avoid.

## Changing a driver

Every driver keeps the same contract:

1. `render(episode, direction, beats, cues, out, start, end, size, draft)` writes a
   **video-only** MP4 for the exact span.
2. `stills(episode, direction, beats, cues, times, size, out_dir, draft)` writes PNGs.
3. A frame is a pure function of `t`; no wall-clock animation.
4. Never invent a duration. The WAV is the timeline.
5. Missing dependencies fail with the exact install command.

`pipeline.py` owns muxing and verification, never the driver.

## Adding an engine

Add a module under `scripts/drivers/`, register it in `pipeline.ENGINES`, document
its episode-side contract in `SKILL.md`, and add a `--full` selftest that renders a
two-second synthetic clip. Do not add a template for it; the episode writes its own
project.

## House style

Python 3.10+, stdlib first. Comments explain a decision or a trap, never restate the
code. A non-obvious fix leaves a short note saying what broke. No new dependency
without a reason written in the file that needs it.

## Commit messages

One line, imperative, what changed and why: `refactor: replace shot library with
agent-authored scene code`.
