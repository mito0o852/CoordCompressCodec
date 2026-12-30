"""Replay the published files, measure side data and verify serialized archives."""

from __future__ import annotations

import argparse
import bz2
from hashlib import sha256
from io import BytesIO
import json
import lzma
from pathlib import Path
import platform
import random
import shutil
import subprocess
from time import perf_counter
import zlib

from src import BuilderConfig, CoordinateUniverse, DcDecoder, DcEncoder, UniverseBuilder
from src.archive import compress, decompress
from src.file_format import pack_payload, unpack_payload

PUBLISHED = {
    "alice.txt": 56012,
    "apache_logs": 138157,
    "posts.json": 6681,
    "iris.csv": 1028,
    "flights.csv": 1028,
}
OPTIONAL = {"brotli": ["-q", "11", "-c"], "zstd": ["--ultra", "-22", "-q", "-c"]}


def standard_sizes(data: bytes) -> dict[str, int]:
    sizes = {}
    for name, body, restore in (
        ("zlib", zlib.compress(data, 9), zlib.decompress),
        ("lzma", lzma.compress(data, preset=9), lzma.decompress),
        ("bz2", bz2.compress(data, 9), bz2.decompress),
    ):
        if restore(body) != data:
            raise RuntimeError(f"{name} mismatch")
        sizes[name] = len(body)
    for name, args in OPTIONAL.items():
        if shutil.which(name):
            body = subprocess.check_output([name, *args], input=data)
            if subprocess.check_output([name, "-dc"], input=body) != data:
                raise RuntimeError(f"{name} mismatch")
            sizes[name] = len(body)
    return sizes


def measure(name: str, data: bytes, directory: Path, universe: CoordinateUniverse | None) -> dict:
    row = {"name": name, "bytes": len(data), "sha256": sha256(data).hexdigest()}
    row["standard"] = standard_sizes(data)
    if universe is not None:
        payload = DcEncoder(universe).encode_bytes(data)
        row["symbols"] = payload.symbol_count
        for key, wrapper in (("dcc1", "best"), ("dcc1_mix", "mix")):
            archive = pack_payload(payload, universe=universe, wrapper=wrapper)
            parsed = unpack_payload(archive, universe=universe)
            if parsed != payload or DcDecoder(universe).decode_to_bytes(parsed) != data:
                raise RuntimeError(f"{key} mismatch on {name}")
            row[key] = len(archive)
        if row["dcc1"] != PUBLISHED[name]:
            raise RuntimeError(f"published bytes mismatch on {name}")

    path = directory / (name + ".dcc")
    start = perf_counter()
    with path.open("wb") as dst:
        compress(BytesIO(data), dst)
    row["encode_seconds"] = perf_counter() - start
    row["dcc2"] = path.stat().st_size
    row["archive_sha256"] = sha256(path.read_bytes()).hexdigest()
    result = BytesIO()
    start = perf_counter()
    with path.open("rb") as src:
        decompress(src, result, max_bytes=len(data))
    row["decode_seconds"] = perf_counter() - start
    if result.getvalue() != data:
        raise RuntimeError(f"DCC2 mismatch on {name}")
    row["exact"] = True
    print(name, len(data), row["dcc2"], row["standard"], flush=True)
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=Path, default=Path("../sample_data"))
    parser.add_argument("--shard", type=Path, help="Include the next 1,000 raw TinyStories rows.")
    parser.add_argument("--work", type=Path, default=Path("artifacts/validation"))
    parser.add_argument("--output", type=Path, default=Path("docs/archive_results.json"))
    parser.add_argument(
        "--skip-images", action="store_true",
        help="Omit the two local image fixtures when reproducing the text benchmark.",
    )
    args = parser.parse_args()
    args.work.mkdir(parents=True, exist_ok=True)
    args.output.parent.mkdir(exist_ok=True, parents=True)
    original = {name: (args.samples / name).read_bytes() for name in PUBLISHED}
    config = BuilderConfig(
        max_layers=2, max_nodes_per_layer=12000, max_ngram=12, min_count=3, active_min_count=2
    )
    universe, _ = UniverseBuilder(config).fit_bytes(list(original.values()))
    path = args.work / "universe.json"
    universe.save(path)
    universe = CoordinateUniverse.load(path)
    report = {
        "versions": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "zlib": zlib.ZLIB_RUNTIME_VERSION,
            "compiler": subprocess.check_output(["c++", "--version"], text=True).splitlines()[0],
            **{
                tool: subprocess.check_output([tool, "--version"], text=True).strip()
                for tool in OPTIONAL
                if shutil.which(tool)
            },
        },
        "native_sha256": sha256(Path("native/mix.cpp").read_bytes()).hexdigest(),
        "dcc1_universe": {
            "nodes": universe.node_count,
            "fingerprint": universe.fingerprint(),
            "builder": vars(config),
            "json_bytes": path.stat().st_size,
            "xz_json_bytes": len(lzma.compress(path.read_bytes(), preset=9)),
        },
        "published": [measure(name, data, args.work, universe) for name, data in original.items()],
    }
    rows = report["published"]
    totals = {k: sum(row[k] for row in rows) for k in ("bytes", "dcc1", "dcc1_mix", "dcc2")}
    totals["best_original_three_per_file"] = sum(
        min(row["standard"][k] for k in ("zlib", "lzma", "bz2")) for row in rows
    )
    totals["best_available_per_file"] = sum(min(row["standard"].values()) for row in rows)
    report["totals"] = totals

    extra = {} if args.skip_images else {
        name: (args.samples / name).read_bytes()
        for name in ("example_png.png", "example_jpg_low_quality.jpg")
    }
    extra["random_seed_31"] = random.Random(31).randbytes(65536)
    if args.shard:
        import pyarrow.parquet as pq

        report["shard_sha256"] = sha256(args.shard.read_bytes()).hexdigest()
        rows = pq.ParquetFile(args.shard).read_row_group(100)["text"].to_pylist()
        extra["tinystories_100000_101000"] = b"\n".join(text.encode("utf-8") for text in rows)
    report["additional"] = [measure(name, data, args.work, None) for name, data in extra.items()]
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(totals)


if __name__ == "__main__":
    main()
