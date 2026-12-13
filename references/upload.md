# Upload metadata per episode

`bits-video` stops at a finished MP4. This file is what the operator fills in per
episode before uploading; the skill never uploads anything.

Fill it from facts measured during the run, not guesses.

```
title:        <title-slug> — epNN
description:  <one or two sentences from the script, no spoiler of the ending>
tags:         <3-6 lowercase tags, Indonesian or English as the platform prefers>
category:     <the category slug, e.g. history>
language:     id
thumbnail:    <frame time to use, e.g. 12.5 s>
notes:        <any correction the viewer needs>
```

Rules:

- The title and description come from `narrator-script.txt`. If the script has no
  title, the folder `title-slug` is the title, and that is written in the reply.
- Never invent facts for the description. If the script is thin, say less, not more.
- The thumbnail frame must be chosen after `--stills` looks clean. Copy one still if
  the platform accepts an uploaded image.
- Credit music here when `video/credits.txt` names a track: the platform description
  is where an attribution requirement actually has to live.
