"""Read-only reader for the precomp stream: the container that XTool's precompressor writes
(gitfurl calls the stage that reads it "precomp"; see docs/xtool-design.md).

The stream holds the original data with some compressed pieces replaced by their decompressed
form. This module reads its structure: the stream header, each record's piece headers and
the plain data between the pieces. `lz4_rebuild` compresses one lz4 piece's payload again
with LZ4 1.8.3 (the native module's vendored C library), the call XTool makes to restore it.
Nothing here runs a program or writes a file.

Written by gitfurl from the format as read in XTool's MIT-licensed source (version 0.7.9,
commit 9a1d5faf; earlier versions where they differ). No XTool code is copied; the design
document cites the source lines each rule comes from. The later layouts ("0.8.8", "0.9.6",
"0.9.8") come from black-box runs of the closed releases 0.7.9 to 0.9.9 on synthetic input
(docs/xtool-design.md, "Later layouts"); `Reader(read, AUTO)` tells them apart.

Names inside the stream (its method text, resource names) are the archive's own text: they
are kept here for classification only and never shown. Errors carry gitfurl's own wording.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, replace

try:
    from gitfurl import _codecs
except ImportError:  # pragma: no cover - depends on the installation
    _codecs = None

MAGIC = b"XTL0"  # the stream's first 4 bytes (0x304C5458 little-endian)
# Nothing in the stream names the version that wrote it (docs/xtool-design.md, "Version
# drift"). So the reader accepts only the fields, codec groups, piece kinds and option bits
# of the layouts it implements, and refuses anything else before decoding it, with
# NOT_READ and a short reason: a later version may have changed the layout.
NOT_READ = "a precomp stream gitfurl does not read: "
END = -(1 << 31)  # the piece count that ends the records
PIECE_HEADER = 18  # kind u8, old i32, new i32, resource i32, codec u8, option i32
# (0.9.6 and later: 4 more bytes after the option, read as opaque and never checked)

KIND_PLAIN = 0
KIND_EXTENDED = 1  # the payload ends with extra data and its length (i32)
KIND_NESTED = 2  # the payload is itself a sequence of records, one level deeper
KIND_DUPLICATED = 4  # no payload: the output of an earlier piece is repeated
_KINDS = frozenset((KIND_PLAIN, KIND_EXTENDED, KIND_NESTED, KIND_DUPLICATED))
_KIND_NAMES = {KIND_PLAIN: "normal", KIND_EXTENDED: "extended", KIND_NESTED: "nested",
               KIND_DUPLICATED: "duplicate"}

STORE_NONE = -2  # no deduplication list
STORE_LIST = -1  # deduplication list, no inner srep pass
MAX_DEPTH = 10

# Caps (a stream over any of them is refused, not read)
MAX_RESOURCES = 256  # resources in the header and in all records together
MAX_RESOURCE_BYTES = 64 << 20  # their total size
MAX_PIECES = 1 << 20  # pieces in one record
MAX_RECORD = 1 << 30  # payload bytes of one record
MAX_GAP = (1 << 32) - 1  # plain bytes before a piece (a u32 in the format)
MAX_DUPLICATES = 1 << 24  # entries of the deduplication list


class XtoolError(ValueError):
    """The precomp stream is damaged, or larger than gitfurl reads."""


class Unsupported(XtoolError):
    """The precomp stream uses a form this reader does not handle."""


def not_read(why: str) -> XtoolError:
    """The refusal for a field outside the layouts gitfurl reads (see NOT_READ)."""
    return XtoolError(NOT_READ + why)


@dataclass(frozen=True)
class Layout:
    """One version family of the format. Nothing in the stream names its version."""

    name: str
    record_resources: bool  # each record starts with the resources added since the last
    dd_memory: bool  # the deduplication list is followed by its memory size (i64)
    groups: tuple[str, ...]  # gitfurl's name for each codec group, by the header's index
    lz4_bits: str  # "a" (0.6.9 to 0.7.3) or "b" (0.7.9 and later): the lz4 group's option bits
    piece_header: int = PIECE_HEADER  # bytes of one piece header (22 from 0.9.6)
    lead: bool = False  # a compression mode (i32) follows the magic, and the header has no
    # compression byte of its own (0.9.8 and later)


_GROUPS_12 = ("config", "config", "database", "plugin", "program", "crypto", "zlib", "lz4",
              "lzo", "zstd", "closed", "media")
# From 0.8.8 one group more sits below zlib, so zlib is 7 and lz4 8. Which group was added,
# and the names of the others, were not observed: they are "unmapped" (refused as a codec
# gitfurl does not handle). 15 groups at least: the 14 of 0.7.9 and the added one.
_GROUPS_LATER = ("unmapped",) * 7 + ("zlib", "lz4") + ("unmapped",) * 6
LAYOUTS = {
    "0.7.9": Layout("0.7.9", True, True, _GROUPS_12 + ("dstorage", "none"), "b"),
    "0.8.8": Layout("0.8.8", True, True, _GROUPS_LATER, "b"),
    "0.9.6": Layout("0.9.6", True, True, _GROUPS_LATER, "b", 22),
    "0.9.8": Layout("0.9.8", True, True, _GROUPS_LATER, "b", 22, True),
    "0.7.0": Layout("0.7.0", True, False, _GROUPS_12, "a"),
    "0.6.9": Layout("0.6.9", False, False, _GROUPS_12, "a"),
}
# Reader(read, AUTO): the layout is found from the stream (0.7.9, 0.8.8, 0.9.6 or 0.9.8;
# see Reader). The older layouts are only read when named.
AUTO = "auto"
_AUTO_NO_LEAD = ("0.7.9", "0.8.8", "0.9.6")  # in this order: the first that fits is kept
LZ4_VARIANTS = ("lz4", "lz4hc", "lz4f")
# The lz4 option bits no layout uses: "b" uses bits 0-27 and 31, "a" bits 0-21 and 31
_LZ4_RESERVED = {"b": 0x70000000, "a": 0x7FC00000}


@dataclass(frozen=True)
class Lz4Option:
    """The lz4 group's option word, decoded."""

    variant: str  # "lz4", "lz4hc" or "lz4f"
    level: int  # lz4hc and lz4f
    acceleration: int  # lz4
    block: int  # lz4, lz4hc: split size in KiB (0: one block); lz4f: block size id
    dependent: bool  # lz4f: linked blocks
    patched: bool  # the output is the recompressed data with a patch applied


def lz4_option(option: int, bits: str) -> Lz4Option:
    """Decode the lz4 group's option word for a layout's bit order. Raises XtoolError (with
    NOT_READ) for a variant number outside the three or a bit the order does not use."""
    o = option & 0xFFFFFFFF

    def get(at: int, n: int) -> int:
        return (o >> at) & ((1 << n) - 1)

    if bits == "b":
        v, level, accel, dep, block = get(0, 3), get(3, 4), get(7, 7), get(14, 1), get(15, 13)
        if v == 2:
            block += 4
    else:
        v, level, accel, dep = get(0, 5), get(5, 7), get(15, 7), get(14, 1)
        block = get(12, 2) + 4 if v == 2 else 0
    if v >= len(LZ4_VARIANTS):
        raise not_read("an lz4 piece of an unknown variant")
    if o & _LZ4_RESERVED[bits]:
        raise not_read("an lz4 piece with option bits gitfurl does not know")
    return Lz4Option(LZ4_VARIANTS[v], level, accel, block, bool(dep), bool(get(31, 1)))


def lz4_available() -> bool:
    """True when the native module (with LZ4 1.8.3) can be imported."""
    return _codecs is not None and hasattr(_codecs, "lz4hc_compress")


def lz4_rebuild(payload: bytes, opt: Lz4Option) -> bytes:
    """The piece's original bytes, compressed again from its payload as XTool 0.7.9 restores
    an lz4 or lz4hc piece of one block: `LZ4_compress_HC(level)` or
    `LZ4_compress_fast(acceleration)` with the capacity `LZ4F_compressFrameBound(size, NULL)`
    (PrecompLZ4.pas, LZ4Restore). Split blocks, lz4f frames and patched pieces raise
    Unsupported. The caller checks the result against the piece's recorded size."""
    if not lz4_available():
        raise Unsupported("the native module with LZ4 is not built")
    if opt.patched or opt.block or opt.variant == "lz4f":
        raise Unsupported("an lz4 piece in a form gitfurl does not rebuild yet")
    bound = _codecs.lz4f_frame_bound(len(payload))
    try:
        if opt.variant == "lz4hc":
            return _codecs.lz4hc_compress(payload, opt.level, bound)
        # 0.9.9 writes acceleration 0 for the default; LZ4 treats anything below 1 as 1
        return _codecs.lz4_compress_fast(payload, max(1, opt.acceleration), bound)
    except _codecs.Lz4Error as exc:
        raise XtoolError(f"an lz4 piece that cannot be rebuilt ({exc})") from None


@dataclass(frozen=True)
class Header:
    depth: int  # levels of nesting the writer used (1: none)
    method: str  # the writer's codec list: the archive's text, never shown
    resources: tuple[tuple[str, int], ...]  # (name, size): names are never shown
    store: int  # STORE_NONE, STORE_LIST, or 0..9 (an inner srep pass: not handled)
    compressed: int  # 0: records follow; 1 or 2: compressed again (not handled)
    duplicates: tuple[tuple[int, int], ...] = ()  # (piece index, later copies)
    dd_memory: int | None = None
    layout: str = "0.7.9"  # the layout read (with AUTO: 0.9.8, or 0.7.9 until a record with
    # pieces tells 0.7.9, 0.8.8 and 0.9.6 apart)

    def codec_names(self) -> list[str]:
        """The codec names of the top level, lower case, without parameters (never shown)."""
        top = self.method.split("/")[0]
        return [p.split(":")[0].lower() for p in top.split("+") if p]


@dataclass(frozen=True, slots=True)
class Piece:
    kind: int
    old_size: int  # bytes it gives in the output (0 for a duplicate)
    new_size: int  # payload bytes in the record (0 for a duplicate)
    resource: int
    codec: int  # index of the codec group (see Layout.groups)
    option: int  # codec-defined; for a duplicate, the index of the piece it repeats
    gap: int = 0  # plain bytes written before it


@dataclass
class Record:
    pieces: list[Piece]
    payload_size: int
    tail: int  # plain bytes after the last piece
    new_resources: int = 0
    payload: bytes | None = None  # with keep=True
    plain: list[bytes] = field(default_factory=list)  # with keep=True: gaps, then the tail


class _In:
    """Exact reads over read(n) (which returns 1 to n bytes, or b"" at the end)."""

    def __init__(self, read):
        self.read, self.taken = read, 0
        self.back = b""  # bytes given back with unread, read again first

    def _get(self, n: int) -> bytes:
        if self.back:
            out, self.back = self.back[:n], self.back[n:]
            return out
        return self.read(n)

    def unread(self, data: bytes) -> None:
        """Give bytes back: the next reads return them first."""
        self.back = data + self.back
        self.taken -= len(data)

    def exact(self, n: int) -> bytes:
        parts, left = [], n
        while left:
            got = self._get(min(left, 1 << 20))
            if not got:
                raise XtoolError("the precomp stream ended early")
            parts.append(got)
            left -= len(got)
        self.taken += n
        return b"".join(parts)

    def skip(self, n: int) -> None:
        while n:
            k = min(n, 1 << 20)
            self.exact(k)
            n -= k

    def i8(self) -> int:
        return self.exact(1)[0]

    def i32(self) -> int:
        return int.from_bytes(self.exact(4), "little", signed=True)

    def u32(self) -> int:
        return int.from_bytes(self.exact(4), "little")

    def i64(self) -> int:
        return int.from_bytes(self.exact(8), "little", signed=True)

    def at_end(self) -> bool:
        return not self.back and not self.read(1)


# How a layout fits the first record with pieces (AUTO; see Reader._decide): the best
# (lowest) wins, the first in _AUTO_NO_LEAD order among equals.
_FIT_REBUILT = 0  # its lz4 pieces are lz4 words, and the first plain one rebuilds exactly
_FIT_FORM = 1  # lz4 words, but none in a form gitfurl rebuilds (the stage refuses it)
_FIT_MISMATCH = 2  # lz4 words, but the first plain one does not rebuild to its size
_FIT_NOT_READ = 3  # a word with bits or a variant no layout uses
_FIT_OTHER = 4  # a piece of another group (refused by the stage with that group's reason)
_FIT_UNLIKELY = 5  # in the lz4 group, but a word XTool's lz4 codec does not write


def _likely_lz4(o: Lz4Option) -> bool:
    """Whether a decoded word is one the lz4 group writes: lz4hc levels 1 to 12 without an
    acceleration, lz4 with the level field at most 1, lz4f levels up to 12. Another
    group's word read as an lz4 word usually fails this (it is checked before any piece is
    compressed again)."""
    if o.variant == "lz4hc":
        return 1 <= o.level <= 12 and o.acceleration == 0
    if o.variant == "lz4":
        return o.level <= 1
    return o.level <= 12


class Reader:
    """Reads one precomp stream from `read` (see _In) in the given layout, or with AUTO in
    the layout the stream shows:

    - 0.9.8 when the word after the magic is a compression mode (0, or 1 or 2 when no
      0.7.9-style header follows it), else one of 0.7.9, 0.8.8 and 0.9.6;
    - among those three, on the first record with pieces: the piece-header size whose
      fields read (kinds, sizes, groups, the payload size), and the lz4 group (7 in 0.7.9,
      8 later) whose first plain piece rebuilds to exactly its size (see _decide). Only
      pieces whose option words are likely lz4 words are compressed for that trial, and
      nothing of it is given out. AUTO needs the native module."""

    def __init__(self, read, layout: str = "0.7.9"):
        if layout != AUTO and layout not in LAYOUTS:
            raise ValueError("unknown layout")
        self.auto = layout == AUTO
        self.layout = LAYOUTS["0.7.9" if self.auto else layout]
        self.undecided: tuple[str, ...] = ()  # AUTO: layouts a record must still choose from
        self.inp = _In(read)
        self.resource_count = 0
        self.resource_bytes = 0
        self.header: Header | None = None

    def _resources(self) -> list[tuple[str, int]]:
        n = self.inp.i32()
        if n < 0 or self.resource_count + n > MAX_RESOURCES:
            raise XtoolError("a precomp stream with too many resources")
        out = []
        for _ in range(n):
            name = self.inp.exact(self.inp.i8()).decode("latin-1")
            size = self.inp.i32()
            if size < 0 or self.resource_bytes + size > MAX_RESOURCE_BYTES:
                raise XtoolError("a precomp stream with too much resource data")
            self.inp.skip(size)
            self.resource_count += 1
            self.resource_bytes += size
            out.append((name, size))
        return out

    def _header_follows(self) -> bool:
        """Whether the bytes after the first word read as the start of a 0.7.9-style header
        (a printable codec list, then a resource count in range). Reads ahead and gives the
        bytes back."""
        seen: list[bytes] = []

        def take(n: int) -> bytes:
            b = self.inp.exact(n)
            seen.append(b)
            return b

        try:
            raw = take(take(1)[0])
            ok = all(0x20 <= c <= 0x7E for c in raw)
            if ok:
                ok = 0 <= int.from_bytes(take(4), "little", signed=True) <= MAX_RESOURCES
        except XtoolError:  # too short for either: the header's own reads say so
            ok = True
        self.inp.unread(b"".join(seen))
        return ok

    def read_header(self) -> Header:
        magic = self.inp.exact(4)
        if magic != MAGIC:
            if magic[:3] == MAGIC[:3]:  # the same family, another layout mark
                raise not_read("made by another version of its precompressor")
            raise XtoolError("not a precomp stream")
        first = self.inp.i32()
        if self.auto:
            if first == 0 or (first in (1, 2) and not self._header_follows()):
                self.layout = LAYOUTS["0.9.8"]
            else:
                self.undecided = _AUTO_NO_LEAD
        if self.layout.lead:
            if first not in (0, 1, 2):
                raise not_read("an unknown compression mode")
            if first:  # everything after this word is compressed
                raise Unsupported("a precomp stream that is compressed again inside")
            depth = self.inp.i32()
        else:
            depth = first
        if not 1 <= depth <= MAX_DEPTH:
            raise not_read("an unknown nesting depth")
        raw = self.inp.exact(self.inp.i8())
        if any(c < 0x20 or c > 0x7E for c in raw):
            raise XtoolError("a precomp stream with an unreadable codec list")
        method = raw.decode("ascii")
        resources = tuple(self._resources())
        store = self.inp.i32()
        if not STORE_NONE <= store <= 9:
            raise not_read("an unknown deduplication mode")
        compressed = 0
        if not self.layout.lead:
            compressed = self.inp.i8()
            if compressed not in (0, 1, 2):
                raise not_read("an unknown compression mode")
            if compressed:
                raise Unsupported("a precomp stream that is compressed again inside")
        dups: list[tuple[int, int]] = []
        dd_memory = None
        if store > STORE_NONE:
            n = self.inp.u32()
            if n > MAX_DUPLICATES:
                raise XtoolError("a precomp stream with too many duplicates")
            seen = set()
            for _ in range(n):
                idx, count = self.inp.i32(), self.inp.i32()
                if idx < 0 or count <= 0 or idx in seen:
                    raise XtoolError("a damaged precomp deduplication list")
                seen.add(idx)
                dups.append((idx, count))
            if self.layout.dd_memory:
                dd_memory = self.inp.i64()
                if dd_memory < 0:
                    raise XtoolError("a damaged precomp deduplication list")
        if store > 0:
            raise Unsupported("a precomp stream with its own srep pass")
        self.header = Header(depth, method, resources, store, compressed, tuple(dups),
                             dd_memory, self.layout.name)
        return self.header

    @staticmethod
    def _pieces(heads: bytes, count: int, size: int, layout: Layout) -> list[Piece]:
        """The piece headers of one record in `layout`, checked; raises XtoolError."""
        step, groups = layout.piece_header, len(layout.groups)
        pieces = []
        total = 0
        for i in range(count):
            h = heads[i * step:i * step + PIECE_HEADER]  # the rest of a header is opaque
            kind, codec = h[0], h[13]
            old, new, res, opt = (int.from_bytes(h[a:a + 4], "little", signed=True)
                                  for a in (1, 5, 9, 14))
            if kind not in _KINDS:
                raise not_read("a piece of an unknown kind")
            if kind == KIND_DUPLICATED:
                if res or codec:  # the writer leaves them 0
                    raise not_read("a repeated piece with fields gitfurl does not know")
                if old or new or opt < 0:
                    raise XtoolError("a damaged precomp record (duplicate)")
            else:
                if codec >= groups:
                    raise not_read("a piece of an unknown codec group")
                if old <= 0 or new <= 0:
                    raise XtoolError("a damaged precomp record (piece sizes)")
                if kind == KIND_EXTENDED and new < 4:
                    raise XtoolError("a damaged precomp record (extra data)")
            total += new
            pieces.append(Piece(kind, old, new, res, codec, opt))
        if total != size:
            raise XtoolError("a damaged precomp record (payload size)")
        return pieces

    @staticmethod
    def _fit(pieces: list[Piece], payload: bytes, layout: Layout) -> int:
        """How well `layout` explains one record (see the _FIT_ values)."""
        lz4 = layout.groups.index("lz4")
        at, first, form = 0, None, False
        for p in pieces:
            if p.kind == KIND_DUPLICATED:
                continue
            offset, at = at, at + p.new_size
            if p.codec != lz4:
                return _FIT_OTHER
            try:
                o = lz4_option(p.option, layout.lz4_bits)
            except XtoolError:
                return _FIT_NOT_READ
            if not _likely_lz4(o):
                return _FIT_UNLIKELY
            if p.kind != KIND_PLAIN or o.patched or o.block or o.variant == "lz4f":
                form = True
            elif first is None:
                first = (p, offset, o)
        if first is None:
            return _FIT_FORM if form else _FIT_OTHER
        p, offset, o = first
        try:
            out = lz4_rebuild(payload[offset:offset + p.new_size], o)
        except XtoolError:
            return _FIT_MISMATCH
        return _FIT_REBUILT if len(out) == p.old_size else _FIT_MISMATCH

    def _decide(self, count: int, size: int) -> list[Piece]:
        """Choose among self.undecided on the first record with pieces (its count and
        payload size read) and return its pieces in the chosen layout. Reads the headers and
        payload for the largest header size and gives back what the chosen one leaves."""
        if not lz4_available():
            raise Unsupported("the native module with LZ4 is not built")
        data = self.inp.exact(count * max(LAYOUTS[n].piece_header for n in self.undecided)
                              + size)
        fits, error = [], None
        for name in self.undecided:
            lay = LAYOUTS[name]
            heads = count * lay.piece_header
            try:
                pieces = self._pieces(data[:heads], count, size, lay)
            except XtoolError as exc:
                error = error or exc
                continue
            fits.append((self._fit(pieces, data[heads:heads + size], lay), name, pieces))
        if not fits:
            raise error
        best = min(f[0] for f in fits)
        chosen = [f for f in fits if f[0] == best]
        if best == _FIT_REBUILT and len(chosen) > 1:  # not seen: refuse rather than guess
            raise not_read("a stream that fits more than one layout")
        _fit, name, pieces = chosen[0]
        self.layout, self.undecided = LAYOUTS[name], ()
        self.header = replace(self.header, layout=name)
        self.inp.unread(data[count * self.layout.piece_header:])
        return pieces

    def record_head(self) -> tuple[list[Piece], int, int] | None:
        """The next record's piece headers, payload size and resources added before it, or
        None at the end marker. The caller then reads the payload (`payload size` bytes) and,
        for each piece, a u32 gap and its bytes, then the u32 tail and its bytes."""
        if self.header is None:
            self.read_header()
        added = len(self._resources()) if self.layout.record_resources else 0
        count = self.inp.i32()
        if count == END:
            return None
        if not 0 <= count <= MAX_PIECES:
            raise XtoolError("a damaged precomp record (piece count)")
        size = self.inp.i64()
        if not 0 <= size <= MAX_RECORD:
            raise XtoolError("a precomp record larger than gitfurl reads")
        if self.undecided and count:
            return self._decide(count, size), size, added
        heads = self.inp.exact(count * self.layout.piece_header)
        return self._pieces(heads, count, size, self.layout), size, added

    def records(self, keep: bool = False):
        """Yield each Record until the end marker. With keep, the payload and plain bytes
        are kept in the Record (at most MAX_RECORD payload bytes); otherwise skipped."""
        while (head := self.record_head()) is not None:
            pieces, size, added = head
            payload = self.inp.exact(size) if keep else None
            if not keep:
                self.inp.skip(size)
            plain: list[bytes] = []
            for i, p in enumerate(pieces):
                gap = self.inp.u32()
                if keep:
                    plain.append(self.inp.exact(gap))
                else:
                    self.inp.skip(gap)
                pieces[i] = Piece(p.kind, p.old_size, p.new_size, p.resource, p.codec,
                                  p.option, gap)
            tail = self.inp.u32()
            if keep:
                plain.append(self.inp.exact(tail))
            else:
                self.inp.skip(tail)
            yield Record(pieces, size, tail, added, payload, plain)


@dataclass
class Census:
    """Counts and sizes only: what a stream holds, by gitfurl's names."""

    layout: str
    depth: int = 0
    codecs: Counter = field(default_factory=Counter)  # gitfurl's classes of the codec list
    records: int = 0
    pieces: Counter = field(default_factory=Counter)  # by group name
    extended: int = 0
    nested: int = 0
    duplicated: int = 0
    patched: int = 0
    lz4: Counter = field(default_factory=Counter)  # (variant, level, block) of lz4 pieces
    # (variant, level, acceleration, block, linked, patched) of lz4 pieces
    lz4_words: Counter = field(default_factory=Counter)
    kinds: Counter = field(default_factory=Counter)  # "normal", "extended", "nested", "duplicate"
    by_group: Counter = field(default_factory=Counter)  # pieces by codec group index
    group_old: Counter = field(default_factory=Counter)  # their output bytes, by group index
    group_new: Counter = field(default_factory=Counter)  # their payload bytes, by group index
    store: int = STORE_NONE
    dd_entries: int = 0  # entries of the deduplication list
    plain_bytes: int = 0
    piece_bytes: int = 0  # output of the pieces, duplicates included
    payload_bytes: int = 0
    largest_record: int = 0  # sum of max(old, new) over one record (the writer's bound)
    largest_piece: int = 0
    resources: int = 0
    dd_memory: int | None = None
    ended_cleanly: bool = False

    @property
    def out_size(self) -> int:
        return self.plain_bytes + self.piece_bytes


STOCK = {"lz4": "lz4", "lz4hc": "lz4", "lz4f": "lz4", "none": "none", "zlib": "zlib",
         "reflate": "zlib", "preflate": "zlib", "png": "zlib", "zstd": "zstd", "lzo1c": "lzo",
         "lzo1x": "lzo", "lzo2a": "lzo", "xor": "crypto", "aes": "crypto", "rc4": "crypto"}


def classify(name: str) -> str:
    """gitfurl's class for one codec name of the codec list: an open codec's family,
    "crypto" (refused: encryption), or "other" (a plugin, a closed codec or anything
    unknown). Never returns the name itself."""
    return STOCK.get(name.lower(), "other")


def census(read, layout: str = "0.7.9") -> Census:
    """Read a whole stream and count what it holds; payloads and plain data are skipped."""
    r = Reader(read, layout)
    h = r.read_header()
    c = Census(layout, h.depth, Counter(classify(n) for n in h.codec_names()))
    c.dd_memory, c.store, c.dd_entries = h.dd_memory, h.store, len(h.duplicates)
    wanted = dict(h.duplicates)  # piece index -> copies still allowed
    sizes: dict[int, int] = {}  # piece index -> its output size, for the listed ones
    index = 0
    for rec in r.records():
        c.records += 1
        c.plain_bytes += rec.tail
        c.payload_bytes += rec.payload_size
        c.largest_record = max(c.largest_record,
                               sum(max(p.old_size, p.new_size) for p in rec.pieces))
        for p in rec.pieces:
            c.plain_bytes += p.gap
            if p.kind == KIND_DUPLICATED:
                if p.option not in sizes or wanted.get(p.option, 0) <= 0:
                    raise XtoolError("a precomp duplicate of an unknown piece")
                wanted[p.option] -= 1
                c.duplicated += 1
                c.piece_bytes += sizes[p.option]
                c.pieces["duplicate"] += 1
                c.kinds["duplicate"] += 1
            else:
                group = r.layout.groups[p.codec]
                c.pieces[group] += 1
                c.piece_bytes += p.old_size
                c.largest_piece = max(c.largest_piece, p.old_size, p.new_size)
                c.extended += p.kind == KIND_EXTENDED
                c.nested += p.kind == KIND_NESTED
                c.kinds[_KIND_NAMES[p.kind]] += 1
                c.by_group[p.codec] += 1
                c.group_old[p.codec] += p.old_size
                c.group_new[p.codec] += p.new_size
                if group == "lz4":
                    o = lz4_option(p.option, r.layout.lz4_bits)
                    c.lz4[(o.variant, o.level, o.block)] += 1
                    c.lz4_words[(o.variant, o.level, o.acceleration, o.block, o.dependent,
                                 o.patched)] += 1
                    c.patched += o.patched
                if index in wanted:
                    sizes[index] = p.old_size
            index += 1
    c.resources = r.resource_count
    c.ended_cleanly = r.inp.at_end()
    return c
