"""Self-contained DCC2 archives with independently coded 4 MiB blocks."""

from __future__ import annotations

from hashlib import sha256
from pathlib import Path
import struct
import subprocess
from typing import BinaryIO

MAGIC = b"DCC2"
BLOCK = 4 << 20
HEADER = struct.Struct(">4sQ32s")
LENGTH = struct.Struct(">I")
CODER = Path(__file__).resolve().parents[1] / "artifacts" / "mix"


def mix(data: bytes, *, decode_size: int | None = None, coder: Path = CODER) -> bytes:
    """Run the deterministic native range coder on a single block."""
    size = len(data) if decode_size is None else decode_size
    if not 0 <= size <= BLOCK:
        raise ValueError("Invalid DCC2 block size")
    mode = "encode" if decode_size is None else "decode"
    try:
        run = subprocess.run([str(coder), mode, str(size)], input=data, capture_output=True)
    except FileNotFoundError as exc:
        raise RuntimeError("Build the codec first with 'python archive.py build'") from exc
    if run.returncode:
        raise ValueError(f"Range coder failed: {run.stderr.decode(errors='replace').strip()}")
    if decode_size is not None and len(run.stdout) != size:
        raise ValueError("Range decoder returned an incorrect length")
    return run.stdout


def compress(source: BinaryIO, destination: BinaryIO, *, coder: Path = CODER) -> None:
    """Write a self-contained archive to a fresh, seekable destination."""
    digest = sha256()
    size = 0
    start = destination.tell()
    destination.write(bytes(HEADER.size))
    while block := _read(source, BLOCK, allow_eof=True):
        digest.update(block)
        size += len(block)
        encoded = mix(block, coder=coder)
        body = encoded if len(encoded) < len(block) else block
        destination.write(LENGTH.pack(len(body)))
        destination.write(body)
    end = destination.tell()
    destination.seek(start)
    destination.write(HEADER.pack(MAGIC, size, digest.digest()))
    destination.seek(end)


def _read(source: BinaryIO, count: int, *, allow_eof: bool = False) -> bytes:
    """A short read on a stream need not be the end of a block."""
    data = source.read(count)
    if len(data) == count or (allow_eof and not data):
        return data
    buffer = bytearray(data)
    while len(buffer) < count:
        more = source.read(count - len(buffer))
        if not more:
            if allow_eof:
                break
            raise ValueError("Truncated DCC2 archive")
        buffer.extend(more)
    return bytes(buffer)


def decompress(
    source: BinaryIO, destination: BinaryIO, *, coder: Path = CODER, max_bytes: int | None = None
) -> None:
    """Decode to a temporary destination. Only use its contents after success."""
    magic, remaining, expected = HEADER.unpack(_read(source, HEADER.size))
    if magic != MAGIC:
        raise ValueError("Expected a DCC2 archive")
    if max_bytes is not None and remaining > max_bytes:
        raise ValueError("DCC2 output exceeds requested limit")
    digest = sha256()
    while remaining:
        raw_size = min(BLOCK, remaining)
        (size,) = LENGTH.unpack(_read(source, LENGTH.size))
        if size > raw_size or (size != raw_size and size < 4):
            raise ValueError("Invalid DCC2 body length")
        body = _read(source, size)
        block = body if size == raw_size else mix(body, decode_size=raw_size, coder=coder)
        digest.update(block)
        destination.write(block)
        remaining -= raw_size
    if source.read(1):
        raise ValueError("Trailing bytes after DCC2 archive")
    if digest.digest() != expected:
        raise ValueError("DCC2 checksum mismatch")
