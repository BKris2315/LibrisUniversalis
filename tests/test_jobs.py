import time
import unittest

from libris import jobs


def blocking(progress):
    progress("ready")
    time.sleep(20)


class ProcessTests(unittest.TestCase):
    def test_cancel_during_blocking_call(self):
        messages = []
        then = time.monotonic()
        with self.assertRaises(InterruptedError):
            jobs.run(
                jobs.Work(blocking, report=True),
                messages.append,
                lambda: bool(messages),
            )
        self.assertEqual(messages, ["ready"])
        self.assertLess(time.monotonic() - then, 10)

    def test_result(self):
        self.assertEqual(jobs.run(jobs.Work(sum, [1, 2]), print, lambda: False), 3)
