import unittest
from importlib.util import find_spec

from libris import higgs


@unittest.skipUnless(find_spec("torch"), "PyTorch is not installed")
class DelayTests(unittest.TestCase):
    def test_each_book_starts_one_frame_later(self):
        import torch

        codes = torch.arange(5 * higgs.BOOKS).reshape(5, higgs.BOOKS)
        rows = higgs.delay(codes)
        self.assertEqual(rows.shape, (5 + higgs.BOOKS - 1, higgs.BOOKS))
        for book in range(higgs.BOOKS):
            self.assertEqual(
                rows[:, book].tolist(),
                [higgs.BEGIN] * book
                + codes[:, book].tolist()
                + [higgs.END] * (higgs.BOOKS - 1 - book),
            )
        self.assertTrue(torch.equal(higgs.undelay(rows), codes))
