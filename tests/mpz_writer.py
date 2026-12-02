"""A small mpz stream writer for the tests, written from the same clean-room specification as
gitfurl's decoder (native/gitfurl-codecs/src/mpz): the stored form, and the modelled form for
data the encoder sends as literal bytes (no MP3 frame in it), with the range coder, the
adaptive cells and the rate tables of that specification. Agreement between the two shows
that both follow the specification, not that they agree with the original program; the
decoder's frame model is checked by its Rust tests (a test encoder there codes synthetic MP3
frames) and by the vector check in docs/testing.md. Streams are built in memory; none is kept
in the repository.
"""

MAGIC_STORED = 0x00050405
MAGIC_MODELLED = 0x01050405


def u32(v: int) -> bytes:
    return (v & 0xFFFFFFFF).to_bytes(4, "little")


def stored(data: bytes) -> bytes:
    """The stored form: the magic, then every byte inverted."""
    return u32(MAGIC_STORED) + bytes(b ^ 0xFF for b in data)


def header(size: int, frames: int = 0, flags: int = 0) -> bytes:
    """The modelled form's 16-byte header."""
    return u32(MAGIC_MODELLED) + u32(size) + u32(frames) + u32(flags)


def rate_table(a: int, n: int) -> list[int]:
    t = [n - 1] + [0] * (n - 1)
    k = 65536 - 65536 // a
    c = 0
    for i in range(1, n):
        c = ((c * k) & 0xFFFFFFFF) >> 16
        c += 16
        t[i] = (524288 // c) & 0xFFFF
    return t


R28 = rate_table(28, 128)
R250 = rate_table(250, 1400)


class Cell:
    __slots__ = ("p", "n")

    def __init__(self):
        self.p, self.n = 0x4000, 1

    def update(self, bit: int, t: list[int], b: int) -> None:
        self.n = min(self.n + 1, t[0])
        r = t[self.n]
        q = ((32768 - r) * self.p + 32767) >> 15
        d = (r * b) >> 15
        self.p = max(1, min(32767, q + (r - d if bit == 0 else d)))


class RangeEncoder:
    """The encoder that mirrors the decoder: its first byte is 0, and a 5-byte flush makes the
    decoder read exactly the bytes written."""

    def __init__(self):
        self.low, self.range, self.cache, self.pending = 0, 0xFFFFFFFF, 0, 1
        self.out = bytearray()

    def _shift(self) -> None:
        if self.low < 0xFF000000 or self.low >= 1 << 32:
            carry = self.low >> 32
            c = self.cache
            while self.pending:
                self.out.append((c + carry) & 0xFF)
                c = 0xFF
                self.pending -= 1
            self.cache = (self.low >> 24) & 0xFF
        self.pending += 1
        self.low = (self.low & 0x00FFFFFF) << 8

    def code(self, p: int, bit: int) -> None:
        r = self.range
        bound = (p * (r >> 11)) >> 4 if r < 1 << 28 else p * (r >> 15)
        if bit == 0:
            self.range = bound
        else:
            self.low += bound
            self.range = r - bound
        while self.range < 1 << 24:
            self.range = (self.range << 8) & 0xFFFFFFFF
            self._shift()

    def bit(self, cell: Cell, bit: int, t: list[int], b: int) -> None:
        self.code(cell.p, bit)
        cell.update(bit, t, b)

    def finish(self) -> bytes:
        for _ in range(5):
            self._shift()
        return bytes(self.out)


def tree(enc: RangeEncoder, cells: list[Cell], nbits: int, lo: int, hi: int, value: int,
         t: list[int], b: int) -> None:
    """The bounded binary-tree integer: bits forced by lo and hi are not coded."""
    v = 0
    for k in range(nbits - 1, -1, -1):
        node = (v + (1 << nbits)) >> (k + 1)
        if v + (1 << k) - 1 <= lo:
            bit = 1
        elif v + (1 << k) >= hi:
            bit = 0
        else:
            bit = (value >> k) & 1
            enc.bit(cells[node], bit, t, b)
        v |= bit << k
    assert v == value, "a value outside the tree's bounds"


def literal_stream(data: bytes, size: int | None = None, flags: int = 0) -> bytes:
    """The modelled form of `data` sent as literal bytes: the item flag 1 (a run with no
    frame, so no gap), the bytes, the end symbol 256, the item flag 1, the end. `size` and
    `flags` override the header's fields (for damaged streams)."""
    enc = RangeEncoder()
    f, lit = Cell(), [Cell() for _ in range(512)]
    enc.bit(f, 1, R28, 16)
    if data:
        for byte in data:
            tree(enc, lit, 9, -1, 257, byte, R250, 163)
        tree(enc, lit, 9, -1, 257, 256, R250, 163)
        enc.bit(f, 1, R28, 16)
    return header(len(data) if size is None else size, 0, flags) + enc.finish()


def empty_runs(count: int, size: int) -> bytes:
    """A damaged stream: `count` run ends with nothing between them (the item flag 1, then
    the end symbol at once), behind a header that promises `size` bytes. Each costs a
    fraction of a bit, so the decoder must stop by the output size, not by the input."""
    enc = RangeEncoder()
    f, lit = Cell(), [Cell() for _ in range(512)]
    for _ in range(count):
        enc.bit(f, 1, R28, 16)
        tree(enc, lit, 9, -1, 257, 256, R250, 163)
    return header(size) + enc.finish()
