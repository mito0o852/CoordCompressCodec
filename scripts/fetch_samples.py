"""Opt-in download of the five text inputs. Accept only matches to the paper hashes."""

from hashlib import sha256
import json
from pathlib import Path
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
SOURCES = {
    "alice.txt": "https://www.gutenberg.org/cache/epub/11/pg11.txt",
    "apache_logs": (
        "https://raw.githubusercontent.com/elastic/examples/"
        "79848a10658bd8a272ea24dab36f75cfd92ed0cf/Common%20Data%20Formats/apache_logs/apache_logs"
    ),
    "posts.json": "https://jsonplaceholder.typicode.com/posts",
    "iris.csv": "https://raw.githubusercontent.com/mwaskom/seaborn-data/71e2436a092d714350de0fc409ca8a8714e7e78f/iris.csv",
    "flights.csv": "https://raw.githubusercontent.com/mwaskom/seaborn-data/71e2436a092d714350de0fc409ca8a8714e7e78f/flights.csv",
}


def match_local_version(name, data):
    """Account for two differences between upstream files and the recorded inputs."""
    if name == "alice.txt" and not data.startswith(b"\xef\xbb\xbf"):
        return b"\xef\xbb\xbf" + data
    if name == "apache_logs":
        # The recorded fixture has beta-version markers in these user agents.
        before = b"rv:1.9.2) Gecko/20091014 Firefox/3.6 "
        after = b"rv:1.9.2b1) Gecko/20091014 Firefox/3.6b1 "
        return data.replace(before, after)
    return data


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT.parent / "sample_data")
    parser.add_argument("--only", choices=SOURCES, nargs="+", default=list(SOURCES))
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    report = json.loads((ROOT / "docs/archive_results.json").read_text(encoding="utf-8"))
    records = {row["name"]: row for row in report["published"]}
    for name in args.only:
        path = args.out / name
        expected = records[name]
        existing = path.exists()
        if existing:
            data = path.read_bytes()
        else:
            print("Fetching", SOURCES[name], flush=True)
            with urllib.request.urlopen(SOURCES[name], timeout=60) as source:
                data = source.read(expected["bytes"] + 4096)
            if sha256(data).hexdigest() != expected["sha256"]:
                data = match_local_version(name, data)
        if len(data) != expected["bytes"] or sha256(data).hexdigest() != expected["sha256"]:
            raise SystemExit(f"Input differs from the study: {name}. No data written for this file.")
        if not existing:
            with path.open("xb") as file:
                file.write(data)
        print("Verified", name, len(data), "bytes", flush=True)


if __name__ == "__main__":
    main()
