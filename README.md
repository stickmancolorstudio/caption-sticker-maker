# Caption Sticker Maker

Turn word timings into **word-by-word "sticker" captions** for YouTube Shorts,
Instagram Reels and TikTok — a few big bold words on screen, with the word
being spoken popping in a highlight colour. That caption style keeps viewers
watching, and this tool makes it from files you already have.

No dependencies beyond Python 3.10+ (ffmpeg only if you burn captions in).

## What it takes in

| Input | How |
|---|---|
| Whisper JSON with word timestamps | `whisper audio.mp3 --word_timestamps True --output_format json` |
| An `.srt` subtitle file | words are spread evenly across each cue |
| Plain text + duration | for scripted voice-overs where you know the length |

## Quick start

```bash
# From Whisper word timings
python3 caption_sticker_maker.py whisper.json -o captions.ass

# From an SRT file, neon style
python3 caption_sticker_maker.py subs.srt --preset neon -o captions.ass

# From plain text (spread over 4 seconds)
python3 caption_sticker_maker.py --text "Raat teen baje school khaali tha" \
    --duration 4 -o captions.ass

# Burn captions straight into the video (needs ffmpeg)
python3 caption_sticker_maker.py whisper.json --burn reel.mp4 -o reel_captioned.mp4

# No input handy? Generate a sample
python3 caption_sticker_maker.py --demo
```

Then either burn the `.ass` file yourself —

```bash
ffmpeg -i reel.mp4 -vf subtitles=captions.ass -c:a copy reel_captioned.mp4
```

— or open it in any editor that reads ASS subtitles (CapCut desktop, Premiere
via plugin, mpv/VLC for preview).

## Options

- `--preset sticker|neon|clean|mint` — highlight colour scheme (default `sticker`: white words, yellow highlight, thick black outline)
- `--resolution vertical|landscape|square` — 1080×1920 (default), 1920×1080, 1080×1080
- `--max-words 3` — words on screen at once; chunks also break at sentence ends and pauses
- `--position bottom|center|top` — caption placement (default `bottom`, above the Reels/Shorts UI)
- `--font "Arial Black"` / `--font-size 90` — any font installed on your system

## How it works

Words are grouped into short chunks (max 3 words by default, breaking early at
punctuation or a pause in speech). For every word, one ASS dialogue event shows
the whole chunk with the spoken word recoloured and scaled up 12%, so the
highlight follows the voice with no flicker between words.

## Example

`examples/whisper_sample.json` is a small Whisper-style file you can try:

```bash
python3 caption_sticker_maker.py examples/whisper_sample.json -o captions.ass
```

## Tests

```bash
python3 -m unittest discover -s tests -v
```

## License

MIT — see [LICENSE](LICENSE). Made by Stickman Color Studio.
