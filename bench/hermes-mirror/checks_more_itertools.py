"""Hidden checks for positive chunked_even sizes and unchanged iteration."""

import itertools
import unittest

from more_itertools import chunked_even


class TestChunkedEven(unittest.TestCase):
    def test_invalid_sizes_do_not_consume(self):
        for n in (0, -1, -3):
            for values in ([], [1, 2, 3]):
                it = iter(values)
                with self.subTest(n=n, values=values):
                    with self.assertRaises(ValueError):
                        list(chunked_even(it, n))
                    self.assertEqual(list(it), values)

    def test_valid_sizes_and_streaming(self):
        self.assertEqual(list(chunked_even(range(7), 3)), [[0, 1, 2], [3, 4], [5, 6]])
        self.assertEqual(list(chunked_even([], 1)), [])
        self.assertEqual(list(chunked_even([1, 2], 1)), [[1], [2]])
        self.assertEqual(list(itertools.islice(chunked_even(itertools.count(), 2), 3)), [[0, 1], [2, 3], [4, 5]])
