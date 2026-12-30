"""Run the manuscript's text and binary examples with the actual codecs."""
from io import BytesIO
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from coordcompresscodeclm import CoordinateNode as Node, CoordinateUniverse as Table
from src.archive import compress, decompress, mix


def main():
    layers = [[Node(2, 0, 1, 1, 4)], [Node(3, 2, 2, 2, 3)]]
    ids = [0, 1] * 4
    table = Table(2, layers, minimum=True)
    assert Table(2, layers[:1]).encode(ids) == [2] * 4
    assert table.encode(ids) == [3, 3]
    assert table.decode([3, 3]) == table.decode([2] * 4) == ids
    print("ABABABAB -> C1 C1 C1 C1 -> C2 C2 -> ABABABAB")
    layers = [[Node(4, 0, 1, 1, 3), Node(5, 1, 2, 1, 3)], [Node(6, 5, 3, 2, 3)]]
    ids = [0, 1, 2, 3]
    for mode, expected in ((False, [4, 2, 3]), (True, [0, 6])):
        t = Table(4, layers, minimum=mode)
        assert t.encode(ids) == expected and t.decode(expected) == ids
    assert [len(t.encode(ids[i:])) for i in range(5)] == [2, 1, 2, 1, 0]
    print("ABCD -> AB | C | D (greedy) or A | BCD (minimum)")
    # Use an explicitly fixed probability for this range-only illustration.
    lo, hi = 0, 2**32 - 1
    for bit in [0, 1]:
        mid = lo + ((hi - lo) * 32768 >> 16)
        if bit:
            hi = mid
        else:
            lo = mid + 1
    assert (lo, hi) == (0x80000000, 0xbfffffff)
    print(f"Fixed half probabilities, bits 01 -> [{lo:08x},{hi:08x}]")
    for data, hex_body, size in [
        (b"A", "be00000000", 49),
        (b"AB" * 4, "bebb73f18382fa48", 56),
        (b"AB" * 32, "bebb73f195911c04", 56),
    ]:
        body = mix(data)
        assert body.hex() == hex_body and mix(body, decode_size=len(data)) == data
        buf, restored = BytesIO(), BytesIO()
        compress(BytesIO(data), buf)
        raw = buf.getvalue()
        assert len(raw) == size and raw[48:] == (body if len(body) < len(data) else data)
        decompress(BytesIO(raw), restored)
        assert restored.getvalue() == data
        print(f"{len(data):2} input bytes -> {hex_body} candidate -> {size} archive bytes, exact")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("run without -O so the example assertions are active")
    main()
