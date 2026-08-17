import unittest
import json
from pathlib import Path

from reader_worker import HiddenReadMarker, ResponseBuffer, TailTracker, speakable_emoji


class SpeakableEmojiTests(unittest.TestCase):
    def test_replaces_emoji_with_a_natural_spoken_name(self):
        self.assertEqual(
            speakable_emoji("That worked 😂"),
            "That worked  face with tears of joy ",
        )

    def test_treats_a_joined_emoji_as_one_phrase(self):
        self.assertEqual(
            speakable_emoji("Codey 👩‍💻"),
            "Codey  woman technologist ",
        )

    def test_removes_skin_tone_and_presentation_fragments(self):
        spoken = speakable_emoji("Nice 👍🏻!")

        self.assertNotIn("variation selector", spoken)
        self.assertNotIn("skin tone", spoken)
        self.assertNotIn("serial", spoken)
        self.assertEqual(spoken, "Nice  thumbs up !")


class ResponseBufferTests(unittest.TestCase):
    def test_holds_complete_sentences_until_response_settles(self):
        buffer = ResponseBuffer(settle_seconds=3.0)

        self.assertEqual(buffer.add("First sentence. Second sentence!", now=1.0), "")
        self.assertEqual(buffer.release_if_settled(now=3.99), "")
        self.assertEqual(buffer.text, "First sentence. Second sentence!")

    def test_releases_the_entire_response_after_it_settles(self):
        buffer = ResponseBuffer(settle_seconds=3.0)

        buffer.add("First sentence.", now=1.0)
        buffer.add("Second sentence!", now=2.0)

        self.assertEqual(buffer.release_if_settled(now=4.99), "")
        self.assertEqual(
            buffer.release_if_settled(now=5.0),
            "First sentence. Second sentence!",
        )
        self.assertEqual(buffer.text, "")

    def test_new_text_restarts_the_settle_timer(self):
        buffer = ResponseBuffer(settle_seconds=3.0)
        buffer.add("A slowly", now=1.0)

        self.assertEqual(buffer.release_if_settled(now=3.9), "")
        buffer.add("appearing answer.", now=4.0)
        self.assertEqual(buffer.release_if_settled(now=6.9), "")
        self.assertEqual(buffer.release_if_settled(now=7.0), "A slowly appearing answer.")

    def test_merges_overlapping_ocr_fragments_without_repeating_words(self):
        buffer = ResponseBuffer(settle_seconds=1.0)

        buffer.add("The message is", now=1.0)
        buffer.add("message is still rendering", now=2.0)

        self.assertEqual(buffer.add("still rendering now.", now=3.0), "")
        self.assertEqual(
            buffer.release_if_settled(now=4.0),
            "The message is still rendering now.",
        )

    def test_merges_an_overlap_with_minor_ocr_wobble(self):
        buffer = ResponseBuffer(settle_seconds=1.0)

        buffer.add("I will keep the pressure steady and controlled", now=1.0)
        buffer.add("the presure steady and controlled You can tell me when", now=2.0)

        self.assertEqual(
            buffer.release_if_settled(now=3.0),
            "I will keep the pressure steady and controlled You can tell me when",
        )

    def test_does_not_merge_merely_similar_phrases(self):
        buffer = ResponseBuffer(settle_seconds=1.0)

        buffer.add("I want to inspect the hardware", now=1.0)
        buffer.add("I need to inspect the software next", now=2.0)

        self.assertEqual(
            buffer.release_if_settled(now=3.0),
            "I want to inspect the hardware I need to inspect the software next",
        )

    def test_repeated_fragment_does_not_restart_settle_timer(self):
        buffer = ResponseBuffer(settle_seconds=1.0)
        buffer.add("Waiting for punctuation", now=1.0)

        self.assertEqual(buffer.add("Waiting for punctuation", now=1.8), "")
        self.assertEqual(buffer.release_if_settled(now=2.0), "Waiting for punctuation")

    def test_releases_each_complete_response_exactly_once(self):
        buffer = ResponseBuffer(settle_seconds=1.0)

        buffer.add("The first complete response.", now=1.0)
        self.assertEqual(
            buffer.release_if_settled(now=2.0),
            "The first complete response.",
        )
        self.assertEqual(buffer.release_if_settled(now=10.0), "")

        buffer.add("The next complete response.", now=11.0)
        self.assertEqual(
            buffer.release_if_settled(now=12.0),
            "The next complete response.",
        )

    def test_merges_compact_fragments_without_inserting_spaces(self):
        buffer = ResponseBuffer(settle_seconds=1.0)

        buffer.add("Moonlight,slipped", now=1.0)

        self.assertEqual(buffer.add(",across.City", now=2.0), "")
        self.assertEqual(buffer.release_if_settled(now=3.0), "Moonlight,slipped,across.City")


class HiddenReadMarkerTests(unittest.TestCase):
    def test_marks_a_spoken_screen_occurrence_as_read(self):
        marker = HiddenReadMarker()
        response = "A complete response ready for Nicole."
        snapshot = f"Steve: Continue. Codey: {response}"

        self.assertFalse(marker.is_read(response, snapshot))
        marker.mark_read(response, snapshot)
        self.assertTrue(marker.is_read(response, snapshot))

    def test_whitespace_and_case_wobble_do_not_replay_an_occurrence(self):
        marker = HiddenReadMarker()
        marker.mark_read("Hello there, Steve.", "Codey: Hello there, Steve.")

        self.assertTrue(
            marker.is_read("  HELLO  there, Steve. ", "Codey:  hello there, Steve.")
        )

    def test_same_words_cannot_reenter_after_a_screen_state_change(self):
        marker = HiddenReadMarker()
        response = "Yes, that worked."
        marker.mark_read(response, f"First prompt. Codey: {response}")

        marker.observe("The reply has now left the capture area.")

        self.assertTrue(
            marker.is_read(response, f"Different prompt. Codey: {response}")
        )

    def test_spoken_text_stays_read_when_other_screen_text_changes(self):
        marker = HiddenReadMarker()
        response = "Nicole must speak this response once."
        marker.mark_read(response, f"Status: generating. Codey: {response}")

        self.assertTrue(
            marker.is_read(response, f"Status: complete. Codey: {response}")
        )

    def test_spoken_text_remains_consumed_after_it_leaves_the_screen(self):
        marker = HiddenReadMarker()
        response = "An identical reply may be spoken in a later conversation."
        marker.mark_read(response, f"First turn. Codey: {response}")
        marker.observe("A different page with no previous reply.")

        self.assertTrue(marker.is_read(response, f"Later turn. Codey: {response}"))

    def test_minor_ocr_wobble_cannot_reenter_consumed_text(self):
        marker = HiddenReadMarker()
        marker.mark_read(
            "The scanner reads this complete response only once.",
            "Initial screen",
        )

        self.assertTrue(
            marker.is_read(
                "The scanner reads this complete reponse only once.",
                "Changed screen",
            )
        )

    def test_read_history_is_bounded(self):
        marker = HiddenReadMarker(max_entries=2)
        marker.mark_read("One", "Screen one")
        marker.mark_read("Two", "Screen two")
        marker.mark_read("Three", "Screen three")

        self.assertFalse(marker.is_read("One", "Screen one"))
        self.assertTrue(marker.is_read("Two", "Screen two"))
        self.assertTrue(marker.is_read("Three", "Screen three"))


class TailTrackerTests(unittest.TestCase):
    def test_recorded_game_layout_sequences(self):
        fixture_path = Path(__file__).parent / "fixtures" / "game_layout_sequences.json"
        fixtures = json.loads(fixture_path.read_text(encoding="utf-8"))
        for fixture in fixtures:
            with self.subTest(layout=fixture["name"]):
                tracker = TailTracker(fixture["baseline"])
                playback = ResponseBuffer(settle_seconds=1.0)
                actual_tails = []
                actual_spoken = []
                for index, capture in enumerate(fixture["captures"]):
                    tail = tracker.update(capture, allow_tiny=bool(playback.text))
                    actual_tails.append(tail)
                    actual_spoken.append(playback.add(tail, now=float(index)) if tail else "")
                self.assertEqual(actual_tails, fixture["expected_tails"])
                self.assertEqual(actual_spoken, [""] * len(fixture["captures"]))
                expected_response = " ".join(
                    part for part in fixture["expected_spoken"] if part
                )
                self.assertEqual(
                    playback.release_if_settled(now=float(len(fixture["captures"]))),
                    expected_response,
                )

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
