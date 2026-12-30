"""Regression tests for the standalone archive and the coordinate wrapper."""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from src import CoordinateUniverse, DcDecoder, DcEncoder, UniverseBuilder
from src.archive import HEADER, LENGTH, compress, decompress, mix
from src.file_format import pack_payload, unpack_payload

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("c++"), "DCC2 requires a C++17 compiler")
class ArchiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.coder = Path(tmp.name) / "mix"
        subprocess.run(
            ["c++", "-std=c++17", "-O2", str(ROOT / "native/mix.cpp"), "-o", str(cls.coder)], check=True
        )

    def encode(self, data):
        dest = BytesIO()
        compress(BytesIO(data), dest, coder=self.coder)
        return dest.getvalue()

    def decode(self, data, **kwargs):
        dest = BytesIO()
        decompress(BytesIO(data), dest, coder=self.coder, **kwargs)
        return dest.getvalue()

    def test_roundtrip_and_expansion_bound(self):
        rng = random.Random(13)
        for data in (
            b"",
            b"\0",
            b"\xff" * 4,
            b"abc" * 200,
            bytes(range(256)) * 7,
            b"\r\n\xff\x00\xfe\t" * 500,
            "مرحبا\nhello\r\n".encode() * 123,
            rng.randbytes(65535),
            rng.randbytes(65536),
            b"abcd" * 131072,
        ):
            with self.subTest(size=len(data)):
                frame = self.encode(data)
                self.assertEqual(data, self.decode(frame))
                self.assertLessEqual(len(frame), len(data) + HEADER.size + LENGTH.size)

    def test_golden_vector(self):
        # Stable across compiler optimizations. Protect the existing bitstream.
        frame = self.encode("مرحبا\nhello\r\n".encode() * 123)
        self.assertEqual(
            sha256(frame).hexdigest(), "5743a81065f766bd327a0198e84415c8374b45f639f2c5ccc3d5ab7a012ccafb"
        )

    def test_mixed_blocks_and_limit(self):
        data = random.Random(20).randbytes(1024) + b"A" * 1024 + b"!"
        with patch("src.archive.BLOCK", 1024):
            frame = self.encode(data)
            self.assertEqual(self.decode(frame), data)
            with self.assertRaises(ValueError):
                self.decode(frame, max_bytes=len(data) - 1)

    def test_short_reads_are_not_block_boundaries(self):
        class ShortReads(BytesIO):
            def read(self, n):
                return super().read(min(n, 17))

        data = b"short reads\r\n" * 150
        dst = BytesIO()
        compress(ShortReads(data), dst, coder=self.coder)
        self.assertEqual(dst.getvalue(), self.encode(data))
        restored = BytesIO()
        decompress(ShortReads(dst.getvalue()), restored, coder=self.coder)
        self.assertEqual(restored.getvalue(), data)

    def test_corruption(self):
        frame = self.encode(b"aaa" * 100)
        for bad in (
            frame[:-1],
            frame[:22],
            frame + b"z",
            b"XYZ" + frame[3:],
            frame[:13] + bytes([frame[13] ^ 1]) + frame[14:],
            frame[:44] + bytes(4) + frame[48:],
            frame[:-1] + bytes([frame[-1] ^ 1]),
        ):
            with self.assertRaises(ValueError):
                self.decode(bad)
        for bad_body in (frame[48:-1], frame[48:] + b"\x00"):
            with self.assertRaises(ValueError):
                mix(bad_body, coder=self.coder, decode_size=300)

    def test_shared_universe_extension(self):
        data = b"key:value,field,other\n" * 100
        universe, _ = UniverseBuilder().fit_bytes([data])
        payload = DcEncoder(universe).encode_bytes(data)
        # Supply the temporary test executable to both library paths.
        with patch(
            "src.archive.mix",
            side_effect=lambda data, **kw: mix(
                data, coder=self.coder, decode_size=kw.get("decode_size")
            ),
        ):
            frame = pack_payload(payload, universe=universe, wrapper="mix")
            parsed = unpack_payload(frame, universe=universe)
            self.assertEqual(parsed, payload)
            self.assertEqual(DcDecoder(universe).decode_to_bytes(parsed), data)
            with self.assertRaises(ValueError):
                unpack_payload(frame, universe=CoordinateUniverse.empty())

    def test_failed_cli_decode_preserves_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, dest = Path(tmp) / "bad.dcc", Path(tmp) / "out"
            source.write_bytes(self.encode(b"abc")[:-1])
            dest.write_bytes(b"already here")
            proc = subprocess.run(
                [sys.executable, "archive.py", "decompress", source, dest], cwd=ROOT, capture_output=True
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertEqual(dest.read_bytes(), b"already here")
