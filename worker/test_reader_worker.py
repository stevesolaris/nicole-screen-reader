import unittest
import sys

from reader_worker import (
    NativeBlockTracker,
    OcrLineTracker,
    ResponseBuffer,
    acquire_single_worker,
    filter_lines,
    looks_like_tool_line,
    speakable_emoji,
)


class EmojiTests(unittest.TestCase):
    def test_native_emoji_becomes_a_spoken_name(self):
        self.assertEqual(speakable_emoji("Ready 🚀"), "Ready  rocket ")

    def test_joined_emoji_is_named_once(self):
        self.assertEqual(speakable_emoji("Codey 👩‍💻"), "Codey  woman technologist ")


class ResponseBufferTests(unittest.TestCase):
    def test_releases_only_after_the_response_settles(self):
        buffer = ResponseBuffer(settle_seconds=2.0)
        buffer.add("First sentence.", now=1.0)
        buffer.add("Second sentence.", now=2.0)

        self.assertEqual(buffer.release_if_settled(now=3.9), "")
        self.assertEqual(
            buffer.release_if_settled(now=4.0),
            "First sentence. Second sentence.",
        )
        self.assertEqual(buffer.release_if_settled(now=10.0), "")


class WorkerOwnershipTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "Windows named mutex")
    def test_a_second_worker_cannot_acquire_the_voice(self):
        acquire_single_worker()

        with self.assertRaisesRegex(RuntimeError, "already running"):
            acquire_single_worker()


class OcrLineTrackerTests(unittest.TestCase):
    cfg = {
        "excludedTalker": "",
        "removeItalicLines": False,
        "removeBrackets": False,
        "removeMarkdownItalics": False,
        "keepQuotedOnly": False,
    }

    @staticmethod
    def lines(*texts):
        return [{"text": text, "italic_score": 0.0, "source": "ocr"} for text in texts]

    def test_consumed_lines_cannot_return_after_multiple_scrolls(self):
        first = self.lines("First line", "Second line", "Third line", "Fourth line")
        tracker = OcrLineTracker.from_lines(first, self.cfg)

        self.assertEqual(tracker.update(self.lines("Second line", "Third line", "Fourth line"), self.cfg), "")
        self.assertEqual(tracker.update(self.lines("Third line", "Fourth line"), self.cfg), "")
        self.assertEqual(tracker.update(self.lines("Fourth line"), self.cfg), "")

    def test_only_new_lines_are_spoken_below_consumed_lines(self):
        tracker = OcrLineTracker.from_lines(self.lines("Old first", "Old second"), self.cfg)

        self.assertEqual(
            tracker.update(self.lines("Old second", "Brand new first", "Brand new second"), self.cfg),
            "Brand new first Brand new second",
        )

    def test_rewrapped_consumed_text_does_not_return(self):
        tracker = OcrLineTracker.from_lines(
            self.lines("A complete sentence was already", "consumed by the reader."), self.cfg
        )

        self.assertEqual(
            tracker.update(self.lines("A complete sentence was already consumed by the reader."), self.cfg),
            "",
        )


class ToolLineTests(unittest.TestCase):
    def test_rejects_the_observed_ocr_command_fragment(self):
        self.assertTrue(looks_like_tool_line("working for 2"))

    def test_rejects_changing_work_timers(self):
        for text in (
            "Working for 6s",
            "Worked for 19 seconds",
            "Thinking 42 sec",
            "Still working for 2 min 14 sec...",
            "Working for 2m 14s",
        ):
            with self.subTest(text=text):
                self.assertTrue(looks_like_tool_line(text))

    def test_preserves_ordinary_prose(self):
        self.assertFalse(looks_like_tool_line("This sentence is working for two people."))

    def test_rejects_action_icons_misread_as_digits(self):
        self.assertTrue(looks_like_tool_line("694"))
        self.assertTrue(looks_like_tool_line("6 94"))

    def test_preserves_numbers_inside_prose(self):
        self.assertFalse(looks_like_tool_line("The total is 694 pounds."))

    def test_rejects_codex_command_status_rows(self):
        self.assertTrue(looks_like_tool_line("Ran rg -n tracker worker"))
        self.assertTrue(looks_like_tool_line("Ran git status --short; git diff --stat"))
        self.assertTrue(looks_like_tool_line("Running & '..\\.venv\\Scripts\\python.exe' -m unittest"))
        self.assertTrue(looks_like_tool_line("Edited files, ran a command"))

    def test_rejects_codex_edit_card_rows(self):
        self.assertTrue(looks_like_tool_line("Edited 2 files"))
        self.assertTrue(looks_like_tool_line("+17 -0"))
        self.assertTrue(looks_like_tool_line("worker/reader_worker.py"))

    def test_preserves_file_words_inside_prose(self):
        self.assertFalse(looks_like_tool_line("I edited 2 files for the release."))


class NativeBlockTrackerTests(unittest.TestCase):
    def setUp(self):
        self.cfg = {
            "excludedTalker": "",
            "removeItalicLines": False,
            "removeBrackets": False,
            "removeMarkdownItalics": False,
            "keepQuotedOnly": False,
        }

    @staticmethod
    def lines(*values):
        return [
            {
                "text": value,
                "italic_score": 0.0,
                "source": "native",
                "control_type": "TextControl",
            }
            for value in values
        ]

    def test_streaming_native_block_emits_only_its_suffix(self):
        tracker = NativeBlockTracker.from_lines(self.lines("Nicole starts"), self.cfg)

        self.assertEqual(
            tracker.update(self.lines("Nicole starts with exact text 🚀"), self.cfg),
            "with exact text rocket",
        )

    def test_scrolled_native_block_does_not_replay(self):
        old = self.lines("This exact response has been spoken.")
        tracker = NativeBlockTracker.from_lines(old, self.cfg)
        tracker.update(self.lines("A different response appears."), self.cfg)

        self.assertEqual(tracker.update(old, self.cfg), "")

    def test_wholly_new_native_response_is_admitted(self):
        tracker = NativeBlockTracker.from_lines(self.lines("Old response."), self.cfg)

        self.assertEqual(
            tracker.update(self.lines("A genuinely new response."), self.cfg),
            "A genuinely new response.",
        )

    def test_filter_preserves_native_emoji_name(self):
        self.assertEqual(
            filter_lines(self.lines("Complete ✅"), self.cfg),
            "Complete check mark button",
        )


if __name__ == "__main__":
    unittest.main()
