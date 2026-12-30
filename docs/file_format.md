# DCC1 File Format

DCC1 stores an encoded coordinate stream. It does not store the coordinate
universe itself. Decoding requires the matching universe JSON file.

```text
4 bytes   magic: DCC1
4 bytes   big-endian JSON header length
N bytes   JSON header
M bytes   encoded varint body, optionally wrapped
```

Header fields:

```json
{
  "version": 1,
  "wrapper": "zlib",
  "original_size": 1234,
  "checksum": "...sha256...",
  "symbol_count": 567,
  "universe_hash": "...sha256..."
}
```

Wrappers:

- `none`
- `zlib`
- `lzma`
- `bz2`
- `mix` (optional, requires the new native helper)
- `best` (encoder setting)

`best` retains its original choices of `none`, `zlib`, `lzma` and `bz2`.
The decoder reads the selected wrapper from the header. The optional `mix`
extension stores a complete [DCC2 frame](archive.md) around the varints.
It still requires the same shared universe. Older readers can decode archives
written with `best` and cannot read `mix`.

For a standalone file use `archive.py compress` to encode the original bytes
directly into a [DCC2 archive](archive.md).
