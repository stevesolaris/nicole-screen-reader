import unittest
import json
from pathlib import Path

from reader_worker import PlaybackBuffer, TailTracker


class PlaybackBufferTests(unittest.TestCase):
    def test_holds_an_incomplete_sentence(self):
        buffer = PlaybackBuffer()

        self.assertEqual(buffer.add("This is still", now=1.0), "")
        self.assertEqual(buffer.text, "This is still")

    def test_releases_text_through_the_last_complete_sentence(self):
        buffer = PlaybackBuffer()

        self.assertEqual(buffer.add("First sentence. Second", now=1.0), "First sentence.")
        self.assertEqual(buffer.text, "Second")
        self.assertEqual(buffer.add("sentence!", now=1.5), "Second sentence!")

    def test_keeps_closing_quotes_with_the_sentence(self):
        buffer = PlaybackBuffer()

        self.assertEqual(buffer.add('Nicole said, "Hello there!"', now=1.0), 'Nicole said, "Hello there!"')

    def test_flushes_punctuation_free_text_after_inactivity(self):
        buffer = PlaybackBuffer(fallback_seconds=2.5)
        buffer.add("No punctuation here", now=1.0)

        self.assertEqual(buffer.flush_if_stale(now=3.49), "")
        self.assertEqual(buffer.flush_if_stale(now=3.5), "No punctuation here")
        self.assertEqual(buffer.text, "")

    def test_new_text_restarts_the_fallback_timeout(self):
        buffer = PlaybackBuffer(fallback_seconds=2.5)
        buffer.add("A slowly", now=1.0)
        buffer.add("appearing line", now=3.0)

        self.assertEqual(buffer.flush_if_stale(now=4.0), "")
        self.assertEqual(buffer.flush_if_stale(now=5.5), "A slowly appearing line")

    def test_merges_overlapping_ocr_fragments_without_repeating_words(self):
        buffer = PlaybackBuffer()

        buffer.add("The message is", now=1.0)
        buffer.add("message is still rendering", now=2.0)

        self.assertEqual(buffer.add("still rendering now.", now=3.0), "The message is still rendering now.")

    def test_repeated_fragment_does_not_restart_timeout(self):
        buffer = PlaybackBuffer(fallback_seconds=1.0)
        buffer.add("Waiting for punctuation", now=1.0)

        self.assertEqual(buffer.add("Waiting for punctuation", now=1.8), "")
        self.assertEqual(buffer.flush_if_stale(now=2.0), "Waiting for punctuation")

    def test_caps_a_runaway_buffer_at_a_word_boundary(self):
        buffer = PlaybackBuffer(max_chars=20)

        self.assertEqual(buffer.add("one two three four five six", now=1.0), "one two three four")
        self.assertEqual(buffer.text, "five six")

    def test_merges_compact_fragments_without_inserting_spaces(self):
        buffer = PlaybackBuffer()

        buffer.add("Moonlight,slipped", now=1.0)

        self.assertEqual(buffer.add(",across.City", now=2.0), "Moonlight,slipped,across.")
        self.assertEqual(buffer.text, "City")

    def test_recognises_japanese_sentence_punctuation(self):
        buffer = PlaybackBuffer()

        self.assertEqual(buffer.add("月が昇る。風が歌う", now=1.0), "月が昇る。")
        self.assertEqual(buffer.text, "風が歌う")


class TailTrackerTests(unittest.TestCase):
    def test_recorded_game_layout_sequences(self):
        fixture_path = Path(__file__).parent / "fixtures" / "game_layout_sequences.json"
        fixtures = json.loads(fixture_path.read_text(encoding="utf-8"))
        for fixture in fixtures:
            with self.subTest(layout=fixture["name"]):
                tracker = TailTracker(fixture["baseline"])
                playback = PlaybackBuffer()
                actual_tails = []
                actual_spoken = []
                for index, capture in enumerate(fixture["captures"]):
                    tail = tracker.update(capture, allow_tiny=bool(playback.text))
                    actual_tails.append(tail)
                    actual_spoken.append(playback.add(tail, now=float(index)) if tail else "")
                self.assertEqual(actual_tails, fixture["expected_tails"])
                self.assertEqual(actual_spoken, fixture["expected_spoken"])

    def test_accepts_a_long_tail_without_whitespace(self):
        tracker = TailTracker("Existing conversation anchor text")

        self.assertEqual(
            tracker.update("Existing conversation anchor text Moonlight,slipped,across."),
            "Moonlight,slipped,across.",
        )

    def test_rejected_small_tail_is_not_lost_from_the_next_scan(self):
        tracker = TailTracker("Existing conversation anchor text")

        self.assertEqual(tracker.update("Existing conversation anchor text When first"), "")
        self.assertEqual(
            tracker.update("Existing conversation anchor text When first the moon appeared"),
            "When first the moon appeared",
        )

    def test_accepts_tiny_continuations_while_a_sentence_is_pending(self):
        tracker = TailTracker("Existing conversation anchor text")
        self.assertEqual(
            tracker.update("Existing conversation anchor text A sentence begins"),
            "A sentence begins",
        )
        self.assertEqual(
            tracker.update("Existing conversation anchor text A sentence begins softly", allow_tiny=True),
            "softly",
        )

    def test_strips_a_leading_hash_artifact(self):
        tracker = TailTracker("Existing conversation anchor text")

        self.assertEqual(
            tracker.update("Existing conversation anchor text # New words arrive"),
            "New words arrive",
        )

    def test_rebaselines_after_repeated_unmatched_page_changes(self):
        tracker = TailTracker("Old page contents that no longer exist", rebaseline_after=2)

        self.assertEqual(tracker.update("Completely different page"), "")
        self.assertEqual(tracker.update("Completely different page remains"), "")
        self.assertEqual(tracker.previous, "Completely different page remains")


if __name__ == "__main__":
    unittest.main()
