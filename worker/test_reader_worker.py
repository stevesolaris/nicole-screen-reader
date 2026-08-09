import unittest

from reader_worker import PlaybackBuffer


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


if __name__ == "__main__":
    unittest.main()
