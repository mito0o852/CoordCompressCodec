"""Build the range coder or compress and restore files without a shared universe."""

from __future__ import annotations

import argparse
from pathlib import Path
import subprocess
import tempfile

from src.archive import CODER, compress, decompress


def build() -> None:
    source = Path(__file__).resolve().parent / "native" / "mix.cpp"
    CODER.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=CODER.parent) as directory:
        target = Path(directory) / "mix"
        subprocess.run(["c++", "-O3", "-std=c++17", str(source), "-o", str(target)], check=True)
        target.replace(CODER)
    print(f"Built {CODER}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="mode", required=True)
    commands.add_parser("build", help="Compile the C++17 coder once.")
    for mode in ("compress", "decompress"):
        command = commands.add_parser(mode)
        command.add_argument("source", type=Path)
        command.add_argument("destination", type=Path)
        if mode == "decompress":
            command.add_argument("--max-bytes", type=int, help="Limit the restored size.")
    args = parser.parse_args()
    if args.mode == "build":
        build()
        return
    if args.source.resolve() == args.destination.resolve():
        parser.error("Choose a different destination to preserve the source")
    args.destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.TemporaryDirectory(dir=args.destination.parent) as directory:
            target = Path(directory) / "output"
            with args.source.open("rb") as src, target.open("wb") as dst:
                if args.mode == "compress":
                    compress(src, dst)
                else:
                    decompress(src, dst, max_bytes=args.max_bytes)
            target.replace(args.destination)
    except (OSError, ValueError, RuntimeError) as exc:
        parser.error(str(exc))
    print(f"{args.source.stat().st_size:,} -> {args.destination.stat().st_size:,} bytes")


if __name__ == "__main__":
    main()
