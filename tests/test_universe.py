from __future__ import annotations

import tempfile
from pathlib import Path
import unittest

from src import CoordinateNode, CoordinateUniverse, UniverseBuilder


class UniverseTests(unittest.TestCase):
    def test_expansions_must_use_bytes_or_earlier_layers(self) -> None:
        first = CoordinateNode(256, (65, 66), 1, 2)
        for child in (-1, 256, 258, 999):
            with self.subTest(child=child), self.assertRaisesRegex(ValueError, "earlier layer"):
                CoordinateUniverse([
                    [first, CoordinateNode(257, (child, 67), 1, 1)],
                    [CoordinateNode(258, (256, 68), 2, 1)],
                ])

    def test_save_load_keeps_encoding(self) -> None:
        text = b"alpha beta alpha beta alpha beta\n"
        universe, _ = UniverseBuilder().fit_bytes([text])

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "universe.json"
            universe.save(path)
            loaded = CoordinateUniverse.load(path)

        self.assertEqual(loaded.fingerprint(), universe.fingerprint())
        self.assertEqual(loaded.decode(loaded.encode(list(text))), list(text))

    def test_empty_universe_is_passthrough(self) -> None:
        universe = CoordinateUniverse.empty()
        tokens = [1, 2, 3, 255]
        self.assertEqual(universe.encode(tokens), tokens)
        self.assertEqual(universe.decode(tokens), tokens)


if __name__ == "__main__":
    unittest.main()
