"""Train minimum-token coordinates over literal bytes and write DCC1 files.

The model-facing pair table is exported to a standard DCC1 universe so the
unchanged DCC1 decoder can read the resulting symbols. Pass --train to keep
discovery files separate from encoding files. Run from the parent of the two repositories with the LM package installed.
"""

from __future__ import annotations

import argparse
from hashlib import sha256
import json
import lzma
from pathlib import Path

from src import CoordinateNode, CoordinateUniverse, DcDecoder
from src.codec import payload_from_symbols
from src.file_format import pack_payload, unpack_payload
from coordcompresscodeclm import CoordinateUniverse as PairTable, MinimumBuilder


def export(table: PairTable) -> CoordinateUniverse:
    if table.base_vocab_size != 256:
        raise ValueError("DCC1 requires byte literals")
    return CoordinateUniverse(
        [
            [
                CoordinateNode(node.token_id, (node.left_id, node.right_id), node.layer, node.frequency)
                for node in layer
            ]
            for layer in table.layers
        ]
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input",
        nargs="+",
        type=Path,
        default=[
            Path("sample_data") / name
            for name in ("alice.txt", "apache_logs", "posts.json", "iris.csv", "flights.csv")
        ],
    )
    builds = parser.add_mutually_exclusive_group()
    builds.add_argument("--train", nargs="+", type=Path, help="Fit only on these files.")
    builds.add_argument("--table", type=Path, help="Reuse a previously fitted pair table.")
    parser.add_argument("--nodes", type=int, default=4674)
    parser.add_argument("--work", type=Path, default=Path(".cache/lossless/byte_table"))
    parser.add_argument("--output", type=Path, default=Path("artifacts/minimum_bytes.json"))
    parser.add_argument("--mix", action="store_true", help="Also test the optional native mix wrapper.")
    args = parser.parse_args()
    args.work.mkdir(parents=True, exist_ok=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    table_path = args.table or args.work / "pairs.json"
    if not args.table:
        sources = [path.read_bytes() for path in (args.train or args.input)]
        table = MinimumBuilder(max_nodes=args.nodes, min_count=3, selection_min_count=0).fit(
            sources, base_vocab_size=256
        )
        table.save(table_path)
    table = PairTable.load(table_path)
    path = args.work / "universe.json"
    export(table).save(path)
    universe = CoordinateUniverse.load(path)
    report = {
        "fit": "saved table" if args.table else [str(p) for p in (args.train or args.input)],
        "nodes": universe.node_count,
        "layers": universe.layer_count,
        "fingerprint": universe.fingerprint(),
        "universe_json_bytes": path.stat().st_size,
        "xz_json_bytes": len(lzma.compress(path.read_bytes(), preset=9)),
        "files": [],
    }
    wrappers = ["best", "mix"] if args.mix else ["best"]
    for i, source in enumerate(args.input):
        data = source.read_bytes()
        payload = payload_from_symbols(table.encode(data), original=data)
        row = {
            "file": str(source),
            "bytes": len(data),
            "sha256": sha256(data).hexdigest(),
            "symbols": payload.symbol_count,
        }
        for wrapper in wrappers:
            archive = args.work / f"{i:03}_{source.name}.{wrapper}.dcc"
            archive.write_bytes(pack_payload(payload, universe=universe, wrapper=wrapper))
            parsed = unpack_payload(archive.read_bytes(), universe=universe)
            if parsed != payload or DcDecoder(universe).decode_to_bytes(parsed) != data:
                raise RuntimeError(f"lossless check failed for {source}, {wrapper}")
            row[wrapper] = archive.stat().st_size
        row["exact"] = True
        report["files"].append(row)
        print(row, flush=True)
    report["totals"] = {
        k: sum(row[k] for row in report["files"]) for k in ("bytes", "symbols", *wrappers)
    }
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
