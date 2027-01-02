"""The installed package with a library in which the message "have a fault" has one."""
import unittest

import brainshard
from test_package import says


class Fault(unittest.TestCase):
    def test_one_conversation(self):
        """A fault comes while another conversation is in the middle of its turn, which goes on to its end."""

        def service(path, body):
            if "Still there?" not in body and "To B" in body:
                with self.assertRaises(brainshard.Fault):
                    a.ask("have a fault")
            return 200, [says("Hi")]

        log = []
        a = brainshard.Agent(model="m", instructions="You are A.", log=log, service=service)
        b = brainshard.Agent(model="m", instructions="You are B.", service=service)
        self.assertEqual(b.ask("To B"), "Hi")
        self.assertEqual(b.ask("Still there?"), "Hi")
        with self.assertRaisesRegex(brainshard.Error, "closed"):
            a.ask("Hello")
        self.assertEqual(brainshard.Agent(model="m", instructions="", log=log, service=service).ask("Hello"), "Hi")
        self.assertIn("You are A.", log[1])


if __name__ == "__main__":
    unittest.main()
