<div align="center">

# CoordCompressCodec

Lossless file compression with a standalone adaptive byte coder and a shared dictionary codec.

</div>

## Research paper

[**Lossless Recursive Tokenization and Adaptive Byte Coding**](docs/recursive-compression.pdf)

Moustapha Oumar · December 26, 2026 · 12 pages

[Archive results](docs/archive_results.json) · [Minimum-token byte study](results/minimum_bytes.json) · [Worked examples](scripts/paper_examples.py) · [Verify all twelve reports](https://github.com/mito0o852/CoordCompressCodecLM/blob/main/reproduction/README.md)

## Which format do I need?

| Format | What travels with the file | Use |
|---|---|---|
| [DCC2](docs/archive.md) | Header and independent blocks | Store or restore arbitrary bytes without a learned table |
| [DCC1](docs/file_format.md) | Payload plus the matching external universe | Inspect coordinate IDs and study reusable dictionaries |

DCC2 predicted raw bits and restored all nine tested files byte for byte.
It stored five development inputs in **117,727 bytes**. Choosing the smallest
of five conventional outputs per file used 173,784 bytes. Logs accounted for
89% of the difference. The remaining four files used 49,013 versus 55,182
bytes. The 65,536-byte random control grew by 48 bytes. See the
[measurements](docs/archive_results.json) and [replay instructions](docs/archive.md).

```sh
python archive.py build
python archive.py compress examples/sample_texts/access_log.txt artifacts/logs.dcc
python archive.py decompress artifacts/logs.dcc artifacts/restored.log
cmp examples/sample_texts/access_log.txt artifacts/restored.log
```

## DCC1 and shared coordinates

DCC1 converts bytes into a stream of recursive dictionary entries and
literal bytes. The original five payloads need 202,906 bytes plus 49,792
bytes for one XZ-compressed universe. Shorter symbol sequences can still
increase file size. DCC2 bypasses this stage entirely. The following
examples and diagrams describe the original dictionary workflow.

![Coordinate compression pipeline](docs/assets/coordinate_pipeline.svg)

## What It Does

The codec learns recurring byte patterns and structural fragments, then replaces
them with coordinate IDs. Each coordinate stores its exact expansion, so
decoding is lossless by construction.

```text
127.0.0.1 - - [10/Oct/2026:13:55:36 +0000] "GET /api/users HTTP/1.1" 200 512
127.0.0.1 - - [10/Oct/2026:13:55:37 +0000] "GET /api/orders HTTP/1.1" 200 768

common log structure -> coordinate symbols
```

Base IDs `0..255` are literal bytes. Coordinate IDs `256+` are learned folds.

![Coordinate universe recursion](docs/assets/coordinate_universe.svg)

## Why Coordinates Matter

Coordinate IDs are not only archive codes. They are reusable symbols with exact
meaning inside a shared universe.

| Use case | What coordinates provide |
|---|---|
| File compression | Compare symbol count and serialized payload size separately |
| Corpus compression | Shared universe amortizes dictionary cost across many files |
| LLM training | Fewer training tokens for the same original corpus |
| LLM inference | Model can emit compact coordinate tokens, then decode to text |
| Evaluation | Exact roundtrip makes quality and corruption easy to measure |

For LLM training, the idea is:

```text
training text corpus
  -> shared coordinate universe
  -> encoded coordinate-token corpus
  -> train model on fewer target tokens
  -> generate coordinate tokens
  -> decode back to normal text
```

This is the central hypothesis: if the coordinate stream is significantly
shorter while remaining learnable, training can spend fewer sequence steps on
the same underlying information. In the benchmark below, the coordinate stream
is `0.460` of the original byte length for `alice.txt` and `0.101` for
`apache_logs`. Those ratios are the first practical signal for possible LLM
training-token reduction.

This V1 repository provides the codec, universe, file format, and metrics needed
to measure that token reduction cleanly before attaching it to a model.

![Coordinate-token training for LLMs](docs/assets/llm_representation.svg)

## LLM Training Workflow

The LLM use case is not just storing files smaller. It is changing the training
sequence itself.

1. Build a coordinate universe from the training corpus.
2. Encode each training document into coordinate IDs.
3. Train the model to predict coordinate IDs instead of normal text tokens.
4. At inference time, let the model generate coordinate IDs.
5. Decode those IDs back to readable text with the same universe.

That gives a clean experiment:

```text
baseline tokens per document
vs
coordinate tokens per document
```

If the coordinate corpus is `50%` of the original token count, the model sees a
shorter sequence for the same source data. The open research question is whether
the coordinate stream remains easy enough for the model to learn. This repo
focuses on the codec side of that experiment: exact encoding, exact decoding,
token-count measurement, and reproducible compression benchmarks.

Useful LLM-facing metrics:

| Metric | Meaning |
|---|---|
| coordinate token ratio | coordinate tokens divided by baseline model tokens |
| exact roundtrip | decoded training sample equals original sample |
| universe size | number of coordinate IDs added to the model vocabulary |
| bytes per generated token | how much decoded text each generated coordinate token carries |
| prediction | validation loss in bits per prepared byte under the stated budget |

## System Architecture

The implementation is deliberately small. Each module has one responsibility:

| Module | Responsibility |
|---|---|
| `src/tokenizer.py` | Convert bytes to base IDs and back |
| `src/selector.py` | Find profitable coordinate candidates |
| `src/builder.py` | Build layered coordinate universes |
| `src/universe.py` | Encode/decode coordinate layers and serialize universes |
| `src/codec.py` | Public `DcEncoder` and `DcDecoder` API |
| `src/file_format.py` | DCC1 payload format, checksums, varints, wrappers |
| `src/benchmark.py` | Evaluate compression and roundtrip behavior |

The codec has two shared objects:

```text
CoordinateUniverse
  stores exact coordinate definitions

EncodedPayload
  stores the encoded symbol stream plus checksum metadata
```

As long as encoder and decoder use the same `CoordinateUniverse`, the process is
deterministic and lossless.

## Install

No runtime dependencies are required beyond Python 3.10+.

```bash
python -m unittest discover -s tests
```

## Python API

```python
from src import BuilderConfig, DcDecoder, DcEncoder, UniverseBuilder

text = """\
127.0.0.1 - - [10/Oct/2026:13:55:36 +0000] "GET /api/users HTTP/1.1" 200 512
127.0.0.1 - - [10/Oct/2026:13:55:37 +0000] "GET /api/orders HTTP/1.1" 200 768
127.0.0.1 - - [10/Oct/2026:13:55:38 +0000] "POST /api/orders HTTP/1.1" 201 128
127.0.0.1 - - [10/Oct/2026:13:55:39 +0000] "GET /api/users HTTP/1.1" 200 512
"""

config = BuilderConfig(max_layers=2, max_nodes_per_layer=256, max_ngram=16)
universe, report = UniverseBuilder(config).fit_text(text)

encoder = DcEncoder(universe)
payload = encoder.encode(text)

print(payload.preview())
# C267 B55 B46 B48 B46 B48 B46 C270 B45 B32 B45 B32 C257 ...

print(round(payload.symbol_ratio, 3))
# 0.186

decoder = DcDecoder(universe)
restored = decoder.decode(payload)

assert restored == text
```

## CLI Usage

Build a coordinate universe:

```bash
python build_universe.py \
  --input sample.txt \
  --out artifacts/universe.json
```

Encode a file:

```bash
python encode.py \
  --input sample.txt \
  --universe artifacts/universe.json \
  --out artifacts/sample.dcc
```

Decode a file:

```bash
python decode.py \
  --input artifacts/sample.dcc \
  --universe artifacts/universe.json \
  --out artifacts/restored.txt
```

Benchmark:

```bash
python benchmark.py \
  --input sample.txt data.json logs.txt \
  --save-universe artifacts/universe.json
```

## Original DCC1 benchmark

This benchmark uses the sample files in this workspace and a shared coordinate
universe:

```bash
python benchmark.py \
  --input ../sample_data/alice.txt ../sample_data/apache_logs ../sample_data/posts.json ../sample_data/iris.csv ../sample_data/flights.csv \
  --save-universe artifacts/sample_universe.json \
  --max-layers 2 \
  --max-nodes-per-layer 12000 \
  --max-ngram 12 \
  --min-count 3 \
  --active-min-count 2
```

| file | before bytes | after symbols | symbol ratio | payload bytes | payload ratio | best std ratio | roundtrip |
|---|---:|---:|---:|---:|---:|---:|---|
| alice.txt | 174,314 | 80,263 | 0.460 | 56,012 | 0.321 | 0.281 | yes |
| apache_logs | 2,368,364 | 239,931 | 0.101 | 138,157 | 0.058 | 0.055 | yes |
| posts.json | 27,520 | 11,678 | 0.424 | 6,681 | 0.243 | 0.184 | yes |
| iris.csv | 3,858 | 1,853 | 0.480 | 1,028 | 0.266 | 0.172 | yes |
| flights.csv | 2,350 | 1,584 | 0.674 | 1,028 | 0.437 | 0.263 | yes |

`best std ratio` is the best result among zlib, lzma, and bz2 on the original
bytes. `payload ratio` is the DCC1 payload size using the shared universe.

## Repository Structure

```text
src/
  codec.py        public encoder/decoder API
  universe.py     coordinate nodes, layered encode/decode, serialization
  builder.py      recursive universe construction
  selector.py     candidate scoring and selection
  tokenizer.py    byte-preserving tokenizer
  file_format.py  DCC1 payload format
  metrics.py      benchmark table helpers
  benchmark.py    benchmark library helpers

build_universe.py
encode.py
decode.py
benchmark.py

docs/
tests/
examples/
```

## Scope of the comparison

The DCC1 benchmark fits the table to the input files themselves. Its ratios
exclude the table. The DCC2 study measures serialized archives, reports
additional checks and includes all headers. Neither study measures training
speed or the quality of language-model predictions.

## License

CoordCompressCodec is released under the
[CoordCompressCodec Non-Commercial License](LICENSE).

Non-commercial use is permitted. Commercial use requires prior written
permission from Moustapha Oumar.
