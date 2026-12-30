# DCC2 lossless archive

DCC2 stores bytes directly. The predictor builds its statistics from the decoded
prefix of each block, so a recipient needs the decoder and the archive only.
For a stream of reusable coordinate IDs, keep using DCC1 with a shared universe.

## Try it

Run these commands inside `CoordCompressCodec`. Python 3.10+ and a C++17 compiler
called `c++` are sufficient on the tested macOS setup. The build is local to
`artifacts/mix`. Run it again after changing the native source.

```sh
python archive.py build
python archive.py compress examples/sample_texts/access_log.txt artifacts/logs.dcc
python archive.py decompress artifacts/logs.dcc artifacts/restored.log
cmp examples/sample_texts/access_log.txt artifacts/restored.log
python -m unittest discover -s tests -v
```

To rerun the five text comparisons, install Brotli and Zstandard command-line
tools, then run the following commands from this repository. The download is
optional. It writes the five hash-checked text inputs to a sibling directory
named `sample_data` and leaves existing files alone.

```sh
python scripts/fetch_samples.py
python benchmark_archive.py --skip-images --output artifacts/text-results.json
```

The input sources are [Project Gutenberg](https://www.gutenberg.org/ebooks/11),
[Elastic](https://github.com/elastic/examples/tree/79848a10658bd8a272ea24dab36f75cfd92ed0cf/Common%20Data%20Formats/apache_logs),
[JSONPlaceholder](https://jsonplaceholder.typicode.com/) and
[seaborn-data](https://github.com/mwaskom/seaborn-data/tree/71e2436a092d714350de0fc409ca8a8714e7e78f).
The script restores the UTF-8 byte-order mark for Alice and two beta-version
markers in the same 22 log rows as in the original sample. The saved
SHA-256 values determine whether to accept the resulting bytes.

On macOS, if the compiler cannot find `<algorithm>`, run the following
in the same shell before building or testing.

```sh
export SDKROOT="$(xcrun --show-sdk-path)"
export CPLUS_INCLUDE_PATH="$SDKROOT/usr/include/c++/v1"
```

The CLI writes into a temporary file and replaces the destination only after a
successful run. Use `decompress --max-bytes N` to limit output. The library
functions `src.compress(source, destination)` and `src.decompress(source, destination)`
operate on binary streams. Compression needs a fresh seekable destination.
A library caller should discard partial output on failure.

The quick check uses the small example included with this repository.
The full benchmark uses separate inputs. See the
[reproduction guide](https://github.com/mito0o852/CoordCompressCodecLM/blob/main/reproduction/README.md)
for input hashes, the optional TinyStories shard and the macOS SDK setup.
The [archive report](archive_results.json) and [minimum-token byte report](../results/minimum_bytes.json)
contain the published measurements.

## Mechanism

At each bit position the model estimates log odds from 28 contexts. These include
suffixes of 0 to 48 bytes, word histories, digit patterns, sparse byte histories
and fields separated by common delimiters. It also tests whether a prior suffix
points to a matching continuation. Six sets of integer weights combine these
predictions. The observed bit updates the counters and weights.

The decoder starts each block in exactly the same state and updates it after
every decoded bit. At each step it therefore computes the same probability
and interval split as the encoder. Hash collisions and poor predictions can
cost space. The range code still identifies the original bit. The implementation
uses fixed integer tables and arithmetic throughout. See [the reference
implementation](../native/mix.cpp) and [the golden vector](../tests/test_archive.py).

## Layout

All integers are unsigned, big-endian.

| Field | Size | Meaning |
|---|---:|---|
| Magic | 4 | ASCII `DCC2` |
| Original length | 8 | Sum of decoded block sizes |
| SHA-256 | 32 | Digest of all original bytes |
| Repeated body length | 4 | Length of the following block body |
| Block body | variable | Literal bytes or a range stream |

The next decoded length is the lesser of 4 MiB and the number of bytes remaining.
An equal body length means literal storage. A smaller length means range coding,
including a four-byte termination value. Larger bodies, invalid termination,
truncation, wrong checksums and trailing bytes are rejected. Empty files have
only the 44-byte header. Expansion is bounded by 44 bytes plus four bytes per
nonempty block. SHA-256 detects corruption and does not authenticate the sender.

## Results

Each input was encoded independently. The DCC1 columns omit the shared
dictionary. DCC2 includes every header and needs no external dictionary. Each
row was decoded from its serialized archive and compared byte for byte.

| Input | Original | DCC1 | DCC1 with mix | DCC2 | Smallest conventional result |
|---|---:|---:|---:|---:|---:|
| alice.txt | 174,314 | 56,012 | 52,223 | 43,369 | 49,017 |
| apache_logs | 2,368,364 | 138,157 | 124,056 | 68,714 | 118,602 |
| posts.json | 27,520 | 6,681 | 6,651 | 4,837 | 5,077 |
| iris.csv | 3,858 | 1,028 | 824 | 459 | 632 |
| flights.csv | 2,350 | 1,028 | 792 | 348 | 456 |
| **Total** | **2,576,406** | **202,906** | **184,546** | **117,727** | **173,784** |

The original five files served as development data. Logs account for 91.9% of
the original bytes. The original universe was fitted to those same files.
Its 4,674 nodes cost 1,116,795 bytes in the original JSON or 49,792 bytes in XZ.
DCC2 saves 42.0% compared to the old payloads alone and 53.4% compared to those
payloads plus one XZ-compressed dictionary.

The conventional column selects the smallest result separately for each file
from zlib 9, LZMA/XZ 9, bzip2 9, Brotli 11 and Zstandard 22. The original three
alone total 184,632 bytes. The benchmark uses the two extra CLIs when available.
The optional `--shard` argument takes the project's first TinyStories training
Parquet shard and requires PyArrow. Results include hashes, exact counts and
timings in [archive_results.json](archive_results.json).

### Additional checks after choosing the model

| Input | Original | DCC2 | Smallest conventional result |
|---|---:|---:|---:|
| TinyStories rows 100,000–100,999, zero-based | 790,714 | 150,748 | 167,548 |
| PNG | 12,270 | 11,612 | 11,613 |
| JPEG | 8,693 | 6,539 | 6,688 |
| Pseudorandom bytes, seed 31 | 65,536 | 65,584 | 65,540 |

The story input is the unmodified UTF-8 text of 1,000 rows joined with a single
LF between rows. The PNG and JPEG checks compare the original file bytes,
including metadata. The random block used literal storage. A separate 4 MiB
block plus 64 KiB of random bytes exercised a block reset and a literal tail.

The command-line decoder also restored all nine saved archives. A second
native build with undefined-behavior and bounds checks agreed with the
optimized build. Guard Malloc exercised both directions on 13 input sizes
around the model's memory thresholds. AddressSanitizer could not initialize
on this machine, so there is no AddressSanitizer result.

### Cost

This is a research compressor optimized for size. On the local Apple Silicon
machine the 2.37 MB log took about 4.8 s to encode and 4.3 s to decode during
the benchmark. The largest model allocates about 132 MiB of tables. A fresh
helper process starts per block. Timings include process startup and are single
runs on a shared machine. The older DCC1 wrappers still work without a compiler.
