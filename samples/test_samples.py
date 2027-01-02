"""End-to-end checks that the samples actually do what they show."""
import unittest

import coding_loop
import live_screen


class Samples(unittest.TestCase):
    def test_coding_loop_fixes_the_test(self):
        outcomes, source, answer = coding_loop.run()
        self.assertEqual(outcomes, ["failed", "passed"])
        self.assertEqual(source, 'def add(a, b):\n    return a + b\n')
        self.assertEqual(answer, "The test passes.")

    def test_live_talk_clicks_and_confirms(self):
        clicks, confirmed, results, said = live_screen.run()
        self.assertEqual(clicks, ["select", "confirm"])
        self.assertTrue(confirmed)
        self.assertEqual(results, ["Clicked select", "Clicked confirm"])
        self.assertEqual(said, ["The selection is confirmed."])


if __name__ == "__main__":
    unittest.main()
