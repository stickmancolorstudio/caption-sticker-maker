#!/usr/bin/env python3
"""Turn word timings into word-by-word "sticker" captions for Shorts/Reels.

Input : Whisper-style JSON (word timestamps), an .srt file, or plain text
        spread evenly over a duration.
Output: an .ass subtitle file where a few big bold words sit on screen and
        the word being spoken pops in a highlight colour -- the caption
        style used by most viral vertical videos. Optionally burn the
        captions straight into a video with ffmpeg.

No dependencies beyond the Python standard library (ffmpeg only for --burn).

Examples:
    python3 caption_sticker_maker.py whisper.json -o captions.ass
    python3 caption_sticker_maker.py subs.srt --preset neon -o captions.ass
    python3 caption_sticker_maker.py --text "Raat teen baje school khaali tha" \
        --duration 4 -o captions.ass
    python3 caption_sticker_maker.py whisper.json --burn reel.mp4 -o reel_cap.mp4
    python3 caption_sticker_maker.py --demo
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

RESOLUTIONS = {
    "vertical": (1080, 1920),   # Shorts / Reels / TikTok
    "landscape": (1920, 1080),  # YouTube
    "square": (1080, 1080),
}

# ASS colours are &HAABBGGRR (alpha, blue, green, red).
PRESETS = {
    # name: (base colour, highlight colour, outline colour, outline width)
    "sticker": ("&H00FFFFFF", "&H0000E5FF", "&H00000000", 6),  # white -> yellow
    "neon":    ("&H00FFFFFF", "&H00FF5CFF", "&H00330033", 5),  # white -> pink
    "clean":   ("&H00FFFFFF", "&H0000C8FF", "&H00000000", 3),  # white -> orange
    "mint":    ("&H00FFFFFF", "&H0096FF00", "&H0000331A", 5),  # white -> mint
}


@dataclass
class Word:
    text: str
    start: float
    end: float


# --------------------------------------------------------------------------
# Input parsers
# --------------------------------------------------------------------------

def words_from_whisper(data: dict) -> list[Word]:
    """Accept Whisper / faster-whisper / whisper.cpp-ish JSON shapes."""
    words: list[Word] = []

    def add(raw: dict) -> None:
        text = str(raw.get("word", raw.get("text", ""))).strip()
        if not text:
            return
        start = float(raw.get("start", raw.get("from", 0.0)))
        end = float(raw.get("end", raw.get("to", start)))
        words.append(Word(text, start, max(end, start)))

    if isinstance(data.get("words"), list):
        for w in data["words"]:
            add(w)
    for segment in data.get("segments", []) or []:
        seg_words = segment.get("words")
        if seg_words:
            for w in seg_words:
                add(w)
        elif segment.get("text"):
            # No word timings: spread the segment text evenly.
            tokens = str(segment["text"]).split()
            start, end = float(segment.get("start", 0)), float(segment.get("end", 0))
            if tokens and end > start:
                step = (end - start) / len(tokens)
                for i, tok in enumerate(tokens):
                    words.append(Word(tok, start + i * step, start + (i + 1) * step))
    words.sort(key=lambda w: w.start)
    return words


_SRT_TIME = re.compile(
    r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)")


def _srt_seconds(h: str, m: str, s: str, ms: str) -> float:
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms.ljust(3, "0")[:3]) / 1000


def words_from_srt(text: str) -> list[Word]:
    """Split each SRT cue's words evenly across the cue's time span."""
    words: list[Word] = []
    for block in re.split(r"\n\s*\n", text.strip()):
        match = _SRT_TIME.search(block)
        if not match:
            continue
        start = _srt_seconds(*match.group(1, 2, 3, 4))
        end = _srt_seconds(*match.group(5, 6, 7, 8))
        body = block[match.end():]
        body = re.sub(r"<[^>]+>", "", body)  # strip <i> etc.
        tokens = body.split()
        if not tokens or end <= start:
            continue
        step = (end - start) / len(tokens)
        for i, tok in enumerate(tokens):
            words.append(Word(tok, start + i * step, start + (i + 1) * step))
    return words


def words_from_text(text: str, duration: float, start: float = 0.0) -> list[Word]:
    tokens = text.split()
    if not tokens:
        return []
    if duration <= 0:
        raise ValueError("--duration must be positive")
    step = duration / len(tokens)
    return [Word(t, start + i * step, start + (i + 1) * step)
            for i, t in enumerate(tokens)]


def load_words(path: Path) -> list[Word]:
    raw = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() == ".srt":
        return words_from_srt(raw)
    return words_from_whisper(json.loads(raw))


# --------------------------------------------------------------------------
# Chunking + ASS rendering
# --------------------------------------------------------------------------

def chunk_words(words: list[Word], max_words: int = 3,
                max_chars: int = 18, max_gap: float = 0.6) -> list[list[Word]]:
    """Group words into short on-screen chunks.

    A chunk breaks when it is full, too wide, ends a sentence, or the
    speaker pauses -- so captions never flash a half-finished phrase.
    """
    chunks: list[list[Word]] = []
    current: list[Word] = []
    for word in words:
        if current:
            gap = word.start - current[-1].end
            width = sum(len(w.text) + 1 for w in current) + len(word.text)
            if len(current) >= max_words or width > max_chars or gap > max_gap:
                chunks.append(current)
                current = []
        current.append(word)
        if word.text.endswith((".", "!", "?", "।")):
            chunks.append(current)
            current = []
    if current:
        chunks.append(current)
    return chunks


def ass_time(seconds: float) -> str:
    seconds = max(0.0, seconds)
    h = int(seconds // 3600)
    m = int(seconds % 3600 // 60)
    s = seconds % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")


def build_ass(words: list[Word], preset: str = "sticker",
              resolution: str = "vertical", font: str = "Arial Black",
              font_size: int | None = None, max_words: int = 3,
              position: str = "bottom") -> str:
    if preset not in PRESETS:
        raise ValueError(f"unknown preset {preset!r}; choose from {sorted(PRESETS)}")
    if resolution not in RESOLUTIONS:
        raise ValueError(f"unknown resolution {resolution!r}")
    width, height = RESOLUTIONS[resolution]
    base, highlight, outline, outline_w = PRESETS[preset]
    if font_size is None:
        font_size = round(height * 0.045)  # ~86px on 1080x1920
    # ASS alignment: 2 = bottom-centre, 5 = centre, 8 = top-centre.
    alignment, margin_v = {"bottom": (2, round(height * 0.16)),
                           "center": (5, 0),
                           "top": (8, round(height * 0.10))}[position]

    lines = [
        "[Script Info]",
        "Title: Word-by-word sticker captions",
        "ScriptType: v4.00+",
        f"PlayResX: {width}",
        f"PlayResY: {height}",
        "WrapStyle: 2",
        "",
        "[V4+ Styles]",
        ("Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
         "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
         "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
         "Alignment, MarginL, MarginR, MarginV, Encoding"),
        (f"Style: Sticker,{font},{font_size},{base},{highlight},{outline},"
         f"&H64000000,-1,0,0,0,100,100,0,0,1,{outline_w},2,{alignment},"
         f"40,40,{margin_v},1"),
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    # One event per word: the whole chunk is visible, the spoken word is
    # recoloured and scaled up slightly so the eye follows the voice.
    for chunk in chunk_words(words, max_words=max_words):
        for i, word in enumerate(chunk):
            parts = []
            for j, other in enumerate(chunk):
                text = _escape(other.text.upper())
                if j == i:
                    parts.append(
                        f"{{\\c{highlight}\\fscx112\\fscy112}}{text}{{\\r}}")
                else:
                    parts.append(text)
            end = word.end
            if i + 1 < len(chunk):
                end = max(end, chunk[i + 1].start)  # no flicker between words
            lines.append(
                f"Dialogue: 0,{ass_time(word.start)},{ass_time(end)},"
                f"Sticker,,0,0,0,,{' '.join(parts)}")
    return "\n".join(lines) + "\n"


def burn(video: Path, ass: Path, output: Path) -> None:
    """Burn captions into a video with ffmpeg's subtitles filter."""
    ass_arg = str(ass.resolve()).replace("\\", "/").replace(":", "\\:")
    cmd = ["ffmpeg", "-y", "-i", str(video),
           "-vf", f"subtitles='{ass_arg}'",
           "-c:a", "copy", str(output)]
    subprocess.run(cmd, check=True)


DEMO_TEXT = "Raat teen baje school bilkul khaali tha. Phir ghanti khud baj gayi!"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Word-by-word sticker captions (.ass) for Shorts/Reels "
                    "from Whisper JSON, SRT, or plain text.")
    parser.add_argument("input", nargs="?", type=Path,
                        help="Whisper JSON or .srt file with word timings")
    parser.add_argument("-o", "--output", type=Path, default=Path("captions.ass"),
                        help="output .ass file (or .mp4 with --burn)")
    parser.add_argument("--text", help="plain text instead of a timing file")
    parser.add_argument("--duration", type=float, default=0.0,
                        help="seconds to spread --text over")
    parser.add_argument("--preset", choices=sorted(PRESETS), default="sticker")
    parser.add_argument("--resolution", choices=sorted(RESOLUTIONS),
                        default="vertical")
    parser.add_argument("--font", default="Arial Black")
    parser.add_argument("--font-size", type=int)
    parser.add_argument("--max-words", type=int, default=3,
                        help="words on screen at once (default 3)")
    parser.add_argument("--position", choices=["bottom", "center", "top"],
                        default="bottom")
    parser.add_argument("--burn", type=Path, metavar="VIDEO",
                        help="burn captions into this video (needs ffmpeg); "
                             "-o is then the output video")
    parser.add_argument("--demo", action="store_true",
                        help="write demo.ass from a built-in sample line")
    args = parser.parse_args(argv)

    if args.demo:
        words = words_from_text(DEMO_TEXT, duration=5.0)
        out = Path("demo.ass")
        out.write_text(build_ass(words, preset=args.preset,
                                 resolution=args.resolution), encoding="utf-8")
        print(f"Wrote {out} ({len(words)} words). "
              f"Try: ffmpeg -i reel.mp4 -vf subtitles=demo.ass out.mp4")
        return 0

    if args.text:
        if args.duration <= 0:
            parser.error("--text needs --duration (seconds)")
        words = words_from_text(args.text, args.duration)
    elif args.input:
        words = load_words(args.input)
    else:
        parser.error("give an input file, --text, or --demo")

    if not words:
        print("No words with timings found in the input.", file=sys.stderr)
        return 1

    ass_text = build_ass(words, preset=args.preset, resolution=args.resolution,
                         font=args.font, font_size=args.font_size,
                         max_words=args.max_words, position=args.position)
    if args.burn:
        ass_path = args.output.with_suffix(".ass")
        ass_path.write_text(ass_text, encoding="utf-8")
        burn(args.burn, ass_path, args.output)
        print(f"Burned captions into {args.output} (subtitle file: {ass_path})")
    else:
        args.output.write_text(ass_text, encoding="utf-8")
        print(f"Wrote {args.output}: {len(words)} words, "
              f"{len(chunk_words(words, max_words=args.max_words))} caption chunks.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
