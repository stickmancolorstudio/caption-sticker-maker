import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from caption_sticker_maker import (  # noqa: E402
    Word, ass_time, build_ass, chunk_words, words_from_srt,
    words_from_text, words_from_whisper,
)


class TestParsers(unittest.TestCase):
    def test_whisper_segment_words(self):
        data = {"segments": [{"start": 0, "end": 2, "text": "hello brave world",
                              "words": [{"word": " hello", "start": 0.0, "end": 0.5},
                                        {"word": " brave", "start": 0.5, "end": 1.2},
                                        {"word": " world", "start": 1.2, "end": 2.0}]}]}
        words = words_from_whisper(data)
        self.assertEqual([w.text for w in words], ["hello", "brave", "world"])
        self.assertEqual(words[1].start, 0.5)

    def test_whisper_without_word_timings_spreads_evenly(self):
        data = {"segments": [{"start": 1, "end": 3, "text": "two words"}]}
        words = words_from_whisper(data)
        self.assertEqual(len(words), 2)
        self.assertAlmostEqual(words[0].end, 2.0)

    def test_srt(self):
        srt = ("1\n00:00:01,000 --> 00:00:03,000\n<i>Hello</i> there friend\n\n"
               "2\n00:00:03,500 --> 00:00:04,500\nagain\n")
        words = words_from_srt(srt)
        self.assertEqual([w.text for w in words],
                         ["Hello", "there", "friend", "again"])
        self.assertAlmostEqual(words[0].start, 1.0)
        self.assertAlmostEqual(words[3].end, 4.5)

    def test_plain_text(self):
        words = words_from_text("one two three", duration=3.0)
        self.assertEqual([round(w.start) for w in words], [0, 1, 2])
        with self.assertRaises(ValueError):
            words_from_text("x", duration=0)


class TestChunking(unittest.TestCase):
    def test_max_words_and_sentence_break(self):
        words = [Word(t, i, i + 0.9) for i, t in
                 enumerate(["a", "b", "c", "d.", "e", "f", "g", "h"])]
        chunks = [[w.text for w in c] for c in chunk_words(words, max_words=3)]
        self.assertEqual(chunks, [["a", "b", "c"], ["d."], ["e", "f", "g"], ["h"]])

    def test_pause_breaks_chunk(self):
        words = [Word("wait", 0, 0.5), Word("what", 2.0, 2.5)]
        self.assertEqual(len(chunk_words(words)), 2)


class TestAssOutput(unittest.TestCase):
    def test_highlight_moves_word_by_word(self):
        words = words_from_text("raat teen baje", duration=3.0)
        ass = build_ass(words)
        dialogues = [l for l in ass.splitlines() if l.startswith("Dialogue:")]
        self.assertEqual(len(dialogues), 3)
        self.assertIn("PlayResX: 1080", ass)
        self.assertIn("PlayResY: 1920", ass)
        # First event highlights RAAT, last highlights BAJE.
        self.assertIn("\\fscx112", dialogues[0].split("RAAT")[0][-40:])
        self.assertIn("BAJE", dialogues[2])
        for line in dialogues:
            self.assertIn("RAAT", line)  # whole chunk stays on screen

    def test_presets_and_landscape(self):
        ass = build_ass(words_from_text("hi there", 2), preset="neon",
                        resolution="landscape", position="center")
        self.assertIn("PlayResX: 1920", ass)
        with self.assertRaises(ValueError):
            build_ass([], preset="nope")

    def test_ass_time(self):
        self.assertEqual(ass_time(0), "0:00:00.00")
        self.assertEqual(ass_time(3661.5), "1:01:01.50")


if __name__ == "__main__":
    unittest.main()
