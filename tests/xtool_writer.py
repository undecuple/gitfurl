"""Test-only writer for synthetic precomp streams (see src/gitfurl/xtool.py and
docs/xtool-design.md).

Written from the design document's description of the format, not from XTool's code. The
payloads are arbitrary bytes: nothing is compressed, so a stream built here only checks the
reader's structure rules (header, records, gaps, duplicates, limits), not any codec. The later
layouts (0.8.8, 0.9.6, 0.9.8) follow the design document's own field tables: the opaque bytes
after each 0.9.6 piece header are made up here (OPAQUE).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from gitfurl import xtool


def i32(v: int) -> bytes:
    return v.to_bytes(4, "little", signed=True)


def u32(v: int) -> bytes:
    return v.to_bytes(4, "little")


def i64(v: int) -> bytes:
    return v.to_bytes(8, "little", signed=True)


# The 4 bytes after a piece header from 0.9.6: their meaning is unknown and the reader never
# checks them, so each piece gets different made-up bytes.
OPAQUE = (b"\x5a\xc3\x00\x7e", b"\x00\x00\x00\x00", b"\xff\x01\x80\x13")


def resources(items) -> bytes:
    out = [i32(len(items))]
    for name, data in items:
        n = name.encode("latin-1")
        out += [bytes([len(n)]), n, i32(len(data)), data]
    return b"".join(out)


@dataclass
class P:
    """One piece: plain bytes before it, its payload, its output size and header fields."""

    gap: bytes = b""
    payload: bytes = b"payload!"
    old_size: int = 100
    codec: int = 7
    option: int = 0
    kind: int = xtool.KIND_PLAIN
    resource: int = -1

    def header(self) -> bytes:
        if self.kind == xtool.KIND_DUPLICATED:
            return (bytes([self.kind]) + i32(0) + i32(0) + i32(0) + bytes([0])
                    + i32(self.option))
        return (bytes([self.kind]) + i32(self.old_size) + i32(len(self.payload))
                + i32(self.resource) + bytes([self.codec]) + u32(self.option & 0xFFFFFFFF))


@dataclass
class R:
    """One record: its pieces, the plain bytes after them and resources added before it."""

    pieces: list = field(default_factory=list)
    tail: bytes = b""
    added: list = field(default_factory=list)

    def encode(self, layout: xtool.Layout) -> bytes:
        out = [resources(self.added)] if layout.record_resources else []
        body = [p.payload for p in self.pieces if p.kind != xtool.KIND_DUPLICATED]
        out += [i32(len(self.pieces)), i64(sum(map(len, body)))]
        extra = layout.piece_header - xtool.PIECE_HEADER
        out += [p.header() + OPAQUE[i % len(OPAQUE)][:extra]
                for i, p in enumerate(self.pieces)]
        out += body
        for p in self.pieces:
            out += [u32(len(p.gap)), p.gap]
        out += [u32(len(self.tail)), self.tail]
        return b"".join(out)


def stream(records=(), layout: str = "0.7.9", method: str = "lz4hc:l9", depth: int = 1,
           res=(), store: int = xtool.STORE_NONE, compressed: int = 0, dups=(),
           dd_memory: int = 0, final_res=(), trailer: bytes = b"") -> bytes:
    """A whole stream: header, records, the end marker (with the resources added last). In
    the 0.9.8 layout `compressed` is the word after the magic, and with a mode other than 0
    the rest of the stream is `trailer` alone (made-up bytes standing for compressed data)."""
    lay = xtool.LAYOUTS[layout]
    m = method.encode("ascii")
    if lay.lead:
        if compressed:
            return xtool.MAGIC + i32(compressed) + trailer
        out = [xtool.MAGIC, i32(0), i32(depth), bytes([len(m)]), m, resources(res), i32(store)]
    else:
        out = [xtool.MAGIC, i32(depth), bytes([len(m)]), m, resources(res), i32(store),
               bytes([compressed])]
    if store > xtool.STORE_NONE:
        out.append(u32(len(dups)))
        out += [i32(a) + i32(b) for a, b in dups]
        if lay.dd_memory:
            out.append(i64(dd_memory))
    out += [r.encode(lay) for r in records]
    if lay.record_resources:
        out.append(resources(final_res))
    out += [i32(xtool.END), trailer]
    return b"".join(out)


def expected_output(records) -> bytes | None:
    """The stream's output when every piece is a 'none' piece (payload == output) and
    duplicates repeat earlier pieces; None when a piece is not of that kind."""
    out, done = [], []
    for r in records:
        for p in r.pieces:
            out.append(p.gap)
            if p.kind == xtool.KIND_DUPLICATED:
                out.append(done[p.option])
                done.append(b"")
            else:
                if len(p.payload) != p.old_size:
                    return None
                out.append(p.payload)
                done.append(p.payload)
        out.append(r.tail)
    return b"".join(out)


def reader(data: bytes):
    """read(n) over bytes, in pieces of at most 7 bytes (to exercise short reads)."""
    at = 0

    def read(n: int) -> bytes:
        nonlocal at
        k = min(n, 7, len(data) - at)
        out = data[at:at + k]
        at += k
        return out

    return read


def lz4hc_word(level: int = 12) -> int:
    """The 0.7.9 option word of an lz4hc piece of one block at `level`."""
    return 1 | level << 3


def lz4_group(layout: str = "0.7.9") -> int:
    """The lz4 group's index in a layout (7 in 0.7.9, 8 from 0.8.8)."""
    return xtool.LAYOUTS[layout].groups.index("lz4")


def lz4_record(parts, level: int = 12, tail: bytes = b"", codec: int = 7) -> tuple[R, bytes]:
    """A record whose pieces are real LZ4 blocks: `parts` is a list of (gap, original) where
    `original` is the decompressed piece. Each piece's output is LZ4 1.8.3's lz4hc block of
    `original` at `level` with XTool's capacity, made by gitfurl's native module, so it can
    be rebuilt exactly. Returns the record and the bytes it stands for (gaps, compressed
    pieces, tail). Needs the native module."""
    from gitfurl import _codecs

    pieces, data = [], []
    for gap, original in parts:
        block = _codecs.lz4hc_compress(original, level, _codecs.lz4f_frame_bound(len(original)))
        pieces.append(P(gap=gap, payload=original, old_size=len(block), codec=codec,
                        option=lz4hc_word(level)))
        data += [gap, block]
    data.append(tail)
    return R(pieces, tail), b"".join(data)
