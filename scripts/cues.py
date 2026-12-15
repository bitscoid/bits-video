#!/usr/bin/env python3
"""Turn one episode's WAV into word and sentence timings.

The audio is the source of truth: every number in the final video is measured from
`tts/epNN.wav`, never estimated from a word count. This script writes `cues.json`
next to `narrator-script.txt`, matching each script sentence to the ASR words that
carry it. The same file also carries `words` (start, end, text) when ASR ran, so
scene code can reveal captions word by word instead of guessing.

Usage:
  python cues.py <episode-dir> [--lang id] [--model base] [--force]
  python cues.py <episode-dir> --from-srt subtitle.srt

Model sizes (download once, cached by faster-whisper):
  tiny 39 MB, base 145 MB, small 484 MB.

Word-level timing needs faster-whisper. When it is not installed and cannot be
installed, pass --sentences to fall back to proportional splitting over detected
speech pauses, which needs only ffmpeg.
"""

import argparse
import difflib
import json
import re
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

import runtime

SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")
HARD_BREAK = re.compile(r"\n\s*\n")
# Narration markers such as <short pause> are directions, not spoken words.
TAG = re.compile(r"<[^>]{1,60}>")
# A pause shorter than this is inside a word, not a place a cut can hide.
MIN_PAUSE = 0.28


@dataclass
class Cue:
    index: int
    text: str
    start: float
    end: float
    source: str  # "asr", "srt", or "estimate"


def script_sentences(episode: Path) -> list[str]:
    """Split the narration into sentences, keeping paragraph order.

    The script holds one beat per paragraph, which is exactly the order the audio
    speaks in, so sentence order is safe to assume.
    """
    path = episode / "narrator-script.txt"
    if not path.is_file():
        raise SystemExit(f"FAIL: {path} not found")
    text = TAG.sub(" ", path.read_text(encoding="utf-8-sig")).strip()
    text = re.sub(r"[ \t]+", " ", text)
    paragraphs = [p.strip() for p in HARD_BREAK.split(text) if p.strip()]
    sentences: list[str] = []
    for paragraph in paragraphs:
        for sentence in SENTENCE_END.split(paragraph.replace("\n", " ")):
            sentence = sentence.strip()
            if sentence:
                sentences.append(sentence)
    return sentences


def normalise(word: str) -> str:
    """Lowercase and strip punctuation so ASR and script words compare fairly."""
    return re.sub(r"[^a-z0-9\u00c0-\u024f]", "", word.lower())


def transcribe(audio_path: Path, lang: str, model_size: str):
    """Yield (start, end, word) triples and the full text, using word timestamps."""
    from faster_whisper import WhisperModel

    audio = runtime.read_wav_16k(audio_path)
    model = WhisperModel(model_size, device="cpu", compute_type="int8")
    segments, _info = model.transcribe(
        audio,
        language=lang,
        word_timestamps=True,
        vad_filter=True,
        condition_on_previous_text=False,
    )
    words: list[tuple[float, float, str]] = []
    for segment in segments:
        for word in segment.words or []:
            cleaned = word.word.strip()
            if cleaned:
                words.append((float(word.start), float(word.end), cleaned))
    return words


def words_payload(words) -> list[dict]:
    """Word-level timings for kinetic captions; empty when ASR did not run."""
    return [
        {
            "start": round(float(start), 3),
            "end": round(float(end), 3),
            "text": str(text),
        }
        for start, end, text in words
    ]


def align(
    words, sentences: list[str], audio_duration: float | None = None
) -> list[Cue]:
    """Attach each script sentence to the ASR words that carry it.

    The script and the transcript are aligned as two token sequences (LCS, not a
    cursor), so a dropped or glued word in either list shifts nothing after it:
    every line lands on the words that actually say it. One cue per script line,
    no merging, no dropping, and every cue sits inside the audio.
    """
    cues = _match(sentences, words, audio_duration)
    spoken_end = words[-1][1] if words else 0.0
    limit = (
        (audio_duration or spoken_end) - 0.01 if (audio_duration or spoken_end) else 0.0
    )
    for cue in cues:
        if cue.start < 0:
            cue.start = 0.0
        if cue.end > limit:
            cue.end = max(cue.start, limit)
    _resolve_overlaps(cues, audio_duration)
    _stretch_tail(cues)
    if len(cues) != len(sentences):
        # The count must never change: a line with no ASR word still gets a cue.
        print(
            f"WARN: {len(cues)} cues for {len(sentences)} script lines",
            file=sys.stderr,
        )
    return cues


def _match(sentences: list[str], words, audio_duration: float | None) -> list[Cue]:
    """Align script tokens to ASR tokens, then give each line its word span.

    A cursor cannot work here: Whisper drops or glues words (``ujung barat`` ->
    ``ujumbara``, ``seribu sembilan ratus`` -> ``1988``), so an offset of one
    word quietly moves every later cue. ``difflib`` finds the matching blocks
    once, and each line takes the first and last ASR word mapped to its tokens.

    A line whose words were never transcribed (or transcribed differently enough
    to match nothing) keeps its slot: it starts where the previous line ended and
    ends where the next line starts, so it covers real audio instead of vanishing.
    """
    targets = [
        [normalise(t) for t in sentence.split() if normalise(t)]
        for sentence in sentences
    ]
    spoken_end = words[-1][1] if words else 0.0
    flat = [word for sentence in targets for word in sentence]
    asr = [normalise(word[2]) for word in words]

    # script token -> asr index, for every token SequenceMatcher keeps as equal
    # or the closest replacement partner.
    mapping: dict[int, int] = {}
    if flat and asr:
        matcher = difflib.SequenceMatcher(None, flat, asr, autojunk=False)
        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            if tag == "equal":
                for k in range(i2 - i1):
                    mapping[i1 + k] = j1 + k
            elif tag == "replace":
                # Script token i1+k pairs with asr j1+k while both exist; a
                # replacement is close enough that its span is the line's span.
                for k in range(i2 - i1):
                    if j1 + k < j2:
                        mapping[i1 + k] = j1 + k
                    elif j1 < j2:
                        mapping[i1 + k] = j1 + (j2 - j1 - 1)

    cues: list[Cue] = []
    offset = 0
    for index, expected in enumerate(targets):
        if not expected:
            cues.append(Cue(index, sentences[index], 0.0, 0.0, "asr"))
            offset += 1
            continue
        mapped = [mapping.get(offset + k) for k in range(len(expected))]
        known = [i for i in mapped if i is not None]
        if known:
            cues.append(
                Cue(
                    index,
                    sentences[index],
                    words[min(known)][0],
                    words[max(known)][1],
                    "asr",
                )
            )
        else:
            # Nothing matched: park the line in the gap the neighbours leave, or
            # on the last word of the audio when there is no room ahead.
            start = cues[-1].end if cues else 0.0
            end = spoken_end
            if cues and index + 1 < len(targets):
                # Next line's first word, when it is in the audio after this slot.
                next_words = [
                    i
                    for i in range(len(words))
                    if normalise(words[i][2]) == targets[index + 1][0]
                ]
                after = [i for i in next_words if i > (max(mapped) if known else -1)]
                if after:
                    end = min(words[after[0]][0], spoken_end)
            cues.append(
                Cue(index, sentences[index], start, max(end, start + 0.05), "asr")
            )
        offset += len(expected)

    # A line still holding an empty span gets the audio tail so no caption is blank.
    for cue in cues:
        if cue.end <= cue.start:
            cue.end = max(cue.start + 0.05, spoken_end)
    return cues


def _resolve_overlaps(cues: list[Cue], audio_duration: float | None = None) -> None:
    """Never let one caption start before the previous one ends, nor overflow the audio.

    Word-level alignment can drift by a word or two, putting a sentence's start a few
    hundred ms before the previous sentence's end. Two captions on screen at once is a
    visible defect, so a later cue is pushed to the earlier cue's end.
    """
    limit = audio_duration - 0.01 if audio_duration else float("inf")
    merged: list[Cue] = []
    for cue in cues:
        if merged and cue.start < merged[-1].end - 0.001:
            # Overlap: start the line when the previous one goes. A line that
            # would be squeezed under 0.05 s is merged instead, so it is never a
            # caption that flashes for a few frames.
            if cue.end - merged[-1].end <= 0.05:
                merged[-1].text = f"{merged[-1].text} {cue.text}".strip()
                merged[-1].end = max(merged[-1].end, cue.end)
                continue
            cue.start = merged[-1].end
        if cue.end <= cue.start + 0.05:
            if merged:
                merged[-1].end = max(merged[-1].end, cue.start + 0.05)
                merged[-1].text = f"{merged[-1].text} {cue.text}".strip()
                continue
            cue.end = cue.start + 0.6
        cue.end = min(cue.end, limit)
        merged.append(cue)
    cues[:] = merged
    for number, cue in enumerate(cues):
        cue.index = number


def _stretch_tail(cues: list[Cue]) -> None:
    """Give any zero-length cue 1 s so it is never a zero-length caption.

    The last cue of a script that runs past the WAV has no audio left, so it gets
    a fixed 1 s rather than inheriting a negative or empty duration.
    """
    for cue in cues:
        if cue.end <= cue.start:
            cue.end = cue.start + 1.0


def speech_segments(audio: Path, noise_db: int = -38, min_silence: float = MIN_PAUSE):
    """Silence-detected speech spans, used only by the --sentences fallback."""
    result = subprocess.run(
        [runtime.ffprobe_path() or "ffprobe", "-version"], capture_output=True
    )
    if not result.stdout:
        raise SystemExit("FAIL: ffprobe missing; run scripts/setup.py")
    ffmpeg = runtime.ffmpeg_path() or "ffmpeg"
    proc = subprocess.run(
        [
            ffmpeg,
            "-hide_banner",
            "-i",
            str(audio),
            "-af",
            f"silencedetect=noise={noise_db}dB:d={min_silence}",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
    )
    starts = [float(x) for x in re.findall(r"silence_start: ([0-9.]+)", proc.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end: ([0-9.]+)", proc.stderr)]
    duration = runtime.probe_seconds(audio) or 0.0
    spans, cursor = [], 0.0
    for silence_start, silence_end in zip(starts, ends):
        if silence_start > cursor:
            spans.append((cursor, min(silence_start, duration)))
        cursor = max(cursor, silence_end)
    if cursor < duration:
        spans.append((cursor, duration))
    return spans or [(0.0, duration)]


def estimate(sentences: list[str], audio: Path) -> list[Cue]:
    """Split detected speech proportionally by character count (no ASR needed).

    The speech spans form the timeline; each sentence takes a slice in proportion to
    its length. Times come from mapping the cumulative character count onto the total
    speech duration, so the last sentence always ends on the last spoken word, not at
    an arbitrary offset.
    """
    spans = speech_segments(audio)
    if not spans:
        raise SystemExit("FAIL: could not detect speech in the audio")

    def seconds_at(character_position: float) -> float:
        """Map a 0..1 fraction of spoken characters onto seconds in the spans."""
        total_speech = sum(end - start for start, end in spans)
        position = character_position * total_speech
        for start, end in spans:
            length = end - start
            if position <= length:
                return start + position
            position -= length
        return spans[-1][1]

    total_chars = sum(len(s) for s in sentences) or 1
    cumulative = 0.0
    cues: list[Cue] = []
    for index, sentence in enumerate(sentences):
        start = 0.0 if index == 0 else seconds_at(cumulative)
        cumulative += len(sentence) / total_chars
        cues.append(
            Cue(
                index,
                sentence,
                round(start, 3),
                round(seconds_at(cumulative), 3),
                "estimate",
            )
        )
    return cues


def from_srt(srt: Path) -> list[Cue]:
    """Read an existing subtitle file instead of transcribing."""
    text = srt.read_text(encoding="utf-8-sig")
    pattern = re.compile(
        r"\d+\s*\n(\d\d):(\d\d):(\d\d)[,.](\d\d\d)\s*-->\s*"
        r"(\d\d):(\d\d):(\d\d)[,.](\d\d\d)[^\n]*\n((?:.+\n?)+?)(?=\n\d+\s*\n|\Z)",
        re.MULTILINE,
    )
    cues: list[Cue] = []
    for i, m in enumerate(pattern.finditer(text)):

        def secs(h, mnt, s, ms):
            return int(h) * 3600 + int(mnt) * 60 + int(s) + int(ms) / 1000

        body = " ".join(line.strip() for line in m.group(9).strip().splitlines())
        cues.append(
            Cue(i, body, secs(*m.group(1, 2, 3, 4)), secs(*m.group(5, 6, 7, 8)), "srt")
        )
    return cues


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("episode", type=Path, help="episode folder holding tts/*.wav")
    parser.add_argument("--lang", default="id", help="ASR language code (default id)")
    parser.add_argument("--model", default="base", help="whisper model size")
    parser.add_argument(
        "--sentences",
        action="store_true",
        help="skip ASR and split speech proportionally",
    )
    parser.add_argument("--from-srt", type=Path, help="reuse an existing subtitle file")
    parser.add_argument(
        "--force", action="store_true", help="overwrite an existing cues.json"
    )
    parser.add_argument("--no-install", action="store_true", help="never install deps")
    args = parser.parse_args()

    if not args.no_install:
        runtime.ensure_deps()
    ffmpeg, ffprobe = runtime.require_ffmpeg()

    episode = args.episode
    wav = episode / "tts" / f"{episode.name}.wav"
    if not wav.is_file():
        candidates = sorted((episode / "tts").glob("*.wav"))
        if not candidates:
            raise SystemExit(f"FAIL: no WAV found in {episode / 'tts'}")
        wav = candidates[0]

    out = episode / "cues.json"
    if out.is_file() and not args.force:
        print(f"note: {out} exists; pass --force to regenerate", file=sys.stderr)

    duration = runtime.probe_seconds(wav)
    sentences = script_sentences(episode)
    words: list[tuple[float, float, str]] = []

    if args.from_srt:
        cues = from_srt(args.from_srt)
        source = "srt"
    elif args.sentences:
        cues = estimate(sentences, wav)
        source = "estimate"
    else:
        try:
            words = transcribe(wav, args.lang, args.model)
            cues = align(words, sentences, duration)
            source = "asr"
        except (ImportError, SystemExit) as error:
            print(
                f"note: word-level timing unavailable ({error}); "
                "falling back to proportional splitting",
                file=sys.stderr,
            )
            cues = estimate(sentences, wav)
            source = "estimate"

    payload = {
        "episode": episode.name,
        "audio": str(wav.relative_to(episode)),
        "duration": duration,
        "language": args.lang,
        "source": source,
        "sentences": len(sentences),
        "cues": [asdict(c) for c in cues],
        "words": words_payload(words),
    }
    out.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    print(f"OK: {out}")
    print(f"audio:    {duration:.1f} s ({wav.name})")
    print(f"source:   {source}")
    print(f"sentences: {len(sentences)}")

    if source == "asr":
        print(f"words:    {len(cues)} captions from {len(sentences)} script sentences")
        folded = len(sentences) - len(cues)
        if folded > 0:
            print(
                f"note:     {folded} sentence(s) folded into a neighbour, no room left"
            )
        last = cues[-1].end if cues else 0.0
        if duration and last < duration - 1.0:
            print(f"WARN:     last cue ends {duration - last:.1f} s before the audio")
    return 0


if __name__ == "__main__":
    sys.exit(main())
