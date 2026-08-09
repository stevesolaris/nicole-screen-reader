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


if __name__ == "__main__":
    unittest.main()
