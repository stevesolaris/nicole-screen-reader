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
    split_on_gaps,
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

    def test_scrolled_back_lines_with_ocr_noise_do_not_return(self):
        tracker = OcrLineTracker.from_lines(
            self.lines("I'll grab a screenshot of your screen.", "test.", "Glad the names work."), self.cfg
        )

        self.assertEqual(
            tracker.update(self.lines("Ill grab a screenshot of your screen", "Test", "“Glad the names work"), self.cfg),
            "",
        )

    def test_history_revealed_by_scrolling_up_is_not_spoken(self):
        tracker = OcrLineTracker.from_lines(self.lines("Latest reply line one", "Latest reply line two"), self.cfg)

        self.assertEqual(
            tracker.update(self.lines("An older message from yesterday", "Latest reply line one"), self.cfg), ""
        )
        # Scrolling back down again must not read the history either.
        self.assertEqual(
            tracker.update(self.lines("Latest reply line one", "Latest reply line two", "A genuinely new line"), self.cfg),
            "A genuinely new line",
        )

    def test_short_misread_lines_do_not_return(self):
        tracker = OcrLineTracker.from_lines(self.lines("What should change:"), self.cfg)

        self.assertEqual(tracker.update(self.lines("What shou1d change"), self.cfg), "")


class GapSplitTests(unittest.TestCase):
    @staticmethod
    def data(*words):
        return {
            "text": [w for w, _l, _r in words],
            "left": [l for _w, l, _r in words],
            "width": [r - l for _w, l, r in words],
            "height": [14] * len(words),
        }

    def test_side_panel_text_is_split_from_the_chat_line(self):
        data = self.data(("install.", 81, 140), ("bundle-dependencies", 700, 880))
        self.assertEqual(split_on_gaps(data, [[0, 1]]), [[0], [1]])

    def test_ordinary_word_spacing_stays_on_one_line(self):
        data = self.data(("Hello", 47, 90), ("there", 96, 140), ("Steve", 146, 190))
        self.assertEqual(split_on_gaps(data, [[0, 1, 2]]), [[0, 1, 2]])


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

    def test_rejects_claude_desktop_rows(self):
        for text in (
            "Ran a command, read screen-small.png »",
            "Edited 2 files, ran a command +51 -8 - View changes »",
            "Now working in this computer - nicole-screen-reader Save as environment",
            "Plan from before your last message",
            "© See what OCR captures on screen",
            "<2) Test. rebuild installer, put on Desktop",
        ):
            with self.subTest(text=text):
                self.assertTrue(looks_like_tool_line(text))

    def test_preserves_prose_about_plans_and_work(self):
        self.assertFalse(looks_like_tool_line("Now we plan the raid on Orgrimmar."))


class TokenCountTests(unittest.TestCase):
    def speak(self, text):
        return filter_lines([{"text": text, "italic_score": 0.0, "source": "ocr"}], {})

    def test_drops_lines_that_are_only_token_counts(self):
        for text in ("12.4k tokens", "1,234 tokens", "45678 tokens", "Tokens: 2.1k", "(3.5K tokens)"):
            with self.subTest(text=text):
                self.assertEqual(self.speak(text), "")

    def test_strips_token_count_beside_dialogue(self):
        self.assertEqual(self.speak("Hello Steve, this is Nicole. · 12.4k tokens"), "Hello Steve, this is Nicole.")

    def test_keeps_small_in_game_token_rewards(self):
        self.assertEqual(self.speak("You receive 5 tokens from the quartermaster."),
                         "You receive 5 tokens from the quartermaster.")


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
