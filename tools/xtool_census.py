"""Census of the precomp stream inside one FreeArc block (docs/xtool-design.md, test plan
step 4). Prints counts, sizes and checksums only, as JSON.

The block's first method is the precomp stage, which gitfurl does not decode yet; the rest of
its chain (srep, then the cm stage, which reads the stored bytes) is decoded here with
gitfurl's own stages, and their output, the precomp stream, goes straight into a SHA-256
counter and into `xtool.census()` under every layout of `xtool.LAYOUTS` at once. Nothing
decoded is written, kept or printed: no piece is restored, and neither the archive's method
text, its file names nor any stream text (codec list, resource names) leaves this program.

With --rebuild-trial it also restores the stream's lz4 pieces in memory (LZ4 1.8.3 from the
native module, `xtool.lz4_rebuild`) under both bit orders of the option word, counts the
pieces whose rebuilt length equals the recorded one, and walks the archive index's files of
this block over each rebuilt output stream (gaps, rebuilt pieces, duplicates and tails, in
order), counting the files whose CRC-32 matches the index. With --md5-set FILE (one MD5 per
line, nothing else: a ground truth that does not come from the archive's index) it also
counts the files whose MD5 is in that multiset. It prints counts and checksums
only: no rebuilt byte is written, kept past its use or printed, and no file name is shown.

Run it only on an approved archive, inside tools/sandbox.sh (no network, the archive's folder
read-only). It needs the native module (the cm stage).
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import os
import queue
import resource
import stat
import sys
import threading
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from gitfurl import farc, xtool
from gitfurl import farc_codecs as fc

MIB = 1 << 20


class CensusError(Exception):
    """The block cannot be counted (gitfurl's own wording; never the archive's text)."""


class Deadline(Exception):
    """A partial run reached its time limit."""


def find_block(fd: int, path: Path) -> tuple[farc.DataBlock, farc.Method, farc.Archive]:
    """The archive's one unsupported block, the parsed rest of its chain (every method but
    the first) and the archive. The method text is looked at only here and never kept or
    shown."""
    texts: dict[int, str] = {}
    parse = farc.parse_method

    def spy(text: str) -> farc.Method:
        m = parse(text)
        texts[id(m)] = text
        return m

    farc.parse_method = spy
    try:
        arc = farc.read_fd(fd, path, accept_bad_index_crc=True)
    finally:
        farc.parse_method = parse
    blocks = arc.unsupported
    if len(blocks) != 1:
        raise CensusError(f"expected one unsupported block, found {len(blocks)}")
    block = blocks[0]
    parts = texts[id(block.method)].split("+", 1)
    rest = parse(parts[1]) if len(parts) == 2 else farc.Method(False)
    if not rest.supported or rest.kind != "srep+cm":
        raise CensusError("the rest of the block's chain is not srep+cm")
    return block, rest, arc


# The two bit orders of the lz4 option word (xtool.lz4_option): XTool 0.7.9's, and the one
# of 0.6.9 to 0.7.3.
ORDERS = {"0.7.9": "b", "old": "a"}


class Walk:
    """One output stream: its SHA-256 and length, and each file's CRC-32 over it under each
    polynomial of `polys` (name -> reflected polynomial), the files taken in index order by
    their sizes; with `md5s` (a multiset of hex MD5s), also how many files' MD5s are in it,
    each entry used once. Keeps counts only."""

    def __init__(self, files: list[tuple[int, int]], polys: dict[str, int],
                 md5s: collections.Counter | None = None):
        self.files, self.polys = files, polys
        self.md5s = collections.Counter(md5s) if md5s is not None else None
        self.md5 = hashlib.md5() if md5s is not None else None
        self.md5_matched = 0
        self.digest, self.size = hashlib.sha256(), 0
        self.i, self.left = 0, files[0][0] if files else 0
        self.crc = dict.fromkeys(polys, 0)
        self.matched = dict.fromkeys(polys, 0)
        self.done = self.extra = 0
        self._close_empty()

    def _close_empty(self) -> None:
        while self.i < len(self.files) and self.left == 0:
            self.done += 1
            for name in self.polys:
                self.matched[name] += self.crc[name] == self.files[self.i][1]
                self.crc[name] = 0
            if self.md5 is not None:
                h = self.md5.hexdigest()
                if self.md5s[h] > 0:
                    self.md5s[h] -= 1
                    self.md5_matched += 1
                self.md5 = hashlib.md5()
            self.i += 1
            self.left = self.files[self.i][0] if self.i < len(self.files) else 0

    def feed(self, data: bytes) -> None:
        self.digest.update(data)
        self.size += len(data)
        view = memoryview(data)
        while view:
            if self.i >= len(self.files):
                self.extra += len(view)
                return
            k = min(self.left, len(view))
            part = view[:k]
            if self.md5 is not None:
                self.md5.update(part)
            for name, poly in self.polys.items():
                self.crc[name] = (zlib.crc32(part, self.crc[name]) if poly == farc.CRC_STANDARD
                                  else farc.crc32(bytes(part), self.crc[name], poly, large=True))
            self.left -= k
            view = view[k:]
            self._close_empty()

    def result(self) -> dict:
        out = {"sha256": self.digest.hexdigest(), "bytes": self.size,
               "files_checked": self.done, "files_total": len(self.files),
               "crc_matched": dict(self.matched), "bytes_past_files": self.extra}
        if self.md5 is not None:
            out["md5_matched"] = self.md5_matched
        return out


def _rebuild(payload: bytes, opt: xtool.Lz4Option) -> bytes | None:
    try:
        return xtool.lz4_rebuild(payload, opt)
    except xtool.XtoolError:  # Unsupported too: counted as refused
        return None


def rebuild_trial(read, files: list[tuple[int, int]], polys: dict[str, int], workers: int,
                  window: int, md5s: collections.Counter | None = None) -> dict:
    """Restore every lz4 piece of the stream `read` gives (0.7.9 layout) under both bit
    orders, and walk `files` ((size, crc) in index order) over each rebuilt output stream,
    with each CRC-32 polynomial of `polys` (and the MD5 multiset `md5s`, see Walk).
    Up to about `window` payload bytes are held while their pieces are rebuilt on `workers`
    threads. Counts and checksums only."""
    r = xtool.Reader(read, "0.7.9")
    h = r.read_header()
    listed = dict(h.duplicates)
    kept: dict[str, dict[int, bytes | None]] = {o: {} for o in ORDERS}
    walks = {o: Walk(files, polys, md5s) for o in ORDERS}
    counts = {o: collections.Counter() for o in ORDERS}
    not_rebuilt = 0
    pending: collections.deque = collections.deque()
    held, index = 0, 0

    def emit(rec: xtool.Record, items: list) -> None:
        for i, (p, idx, futures) in enumerate(items):
            for o in ORDERS:
                walks[o].feed(rec.plain[i])
                if p.kind == xtool.KIND_DUPLICATED:
                    out = kept[o].get(p.option)
                    counts[o]["duplicates"] += 1
                    if out is None:
                        counts[o]["duplicates_unresolved"] += 1
                elif futures is None:
                    out = None
                else:
                    out = futures[o].result()
                    if out is None:
                        counts[o]["refused"] += 1
                    else:
                        counts[o]["length_match" if len(out) == p.old_size
                                  else "length_mismatch"] += 1
                    if idx in listed:
                        kept[o][idx] = out
                if out is not None:
                    walks[o].feed(out)
        for o in ORDERS:
            walks[o].feed(rec.plain[-1])

    lz4 = r.layout.groups.index("lz4")
    with ThreadPoolExecutor(workers) as pool:
        for rec in r.records(keep=True):
            items = []
            at = 0
            for p in rec.pieces:
                futures = None
                if p.kind != xtool.KIND_DUPLICATED:
                    payload = rec.payload[at:at + p.new_size]
                    at += p.new_size
                    if p.kind == xtool.KIND_PLAIN and p.codec == lz4:
                        futures = {o: pool.submit(_rebuild, payload,
                                                  xtool.lz4_option(p.option, bits))
                                   for o, bits in ORDERS.items()}
                    else:
                        not_rebuilt += 1
                items.append((p, index, futures))
                index += 1
            size, rec.payload = rec.payload_size, None
            pending.append((rec, items, size))
            held += size
            while held > window:
                done, done_items, done_size = pending.popleft()
                held -= done_size
                emit(done, done_items)
        while pending:
            done, done_items, _size = pending.popleft()
            emit(done, done_items)
    out = {"pieces": index, "not_rebuilt": not_rebuilt, "ended_cleanly": r.inp.at_end()}
    for o in ORDERS:
        out[o] = {**dict(counts[o]), **walks[o].result()}
    return out


def peak_mib() -> float:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


class Tee:
    """One producer, one reader thread per layout: each layout's census reads the same bytes
    from its own small queue; a census that fails stops taking more."""

    def __init__(self, layouts):
        self.queues = {name: queue.Queue(maxsize=8) for name in layouts}
        self.dead: set[str] = set()
        self.results: dict[str, dict] = {}
        self.threads = [threading.Thread(target=self._run, args=(n,), daemon=True)
                        for n in layouts]

    def start(self):
        for t in self.threads:
            t.start()

    def _run(self, name: str) -> None:
        q, buf, taken = self.queues[name], [b"", 0], [0]

        def read(n: int) -> bytes:
            if buf[1] >= len(buf[0]):
                buf[0], buf[1] = q.get(), 0
                if not buf[0]:
                    buf[0] = b""
                    return b""
            piece = buf[0][buf[1]:buf[1] + n]
            buf[1] += len(piece)
            taken[0] += len(piece)
            return piece

        t0 = time.perf_counter()
        try:
            c = xtool.census(read, name)
            self.results[name] = {"ok": True, "census": c, "seconds": time.perf_counter() - t0}
        except xtool.XtoolError as exc:  # gitfurl's own wording, never the stream's text
            self.results[name] = {"ok": False, "reason": str(exc), "offset": taken[0],
                                  "unsupported": isinstance(exc, xtool.Unsupported)}
        finally:
            self.dead.add(name)  # the producer puts nothing more here

    def put(self, data: bytes) -> None:
        for name, q in self.queues.items():
            while name not in self.dead:
                try:
                    q.put(data, timeout=0.1)
                    break
                except queue.Full:
                    continue

    def end(self) -> None:
        self.put(b"")
        for t in self.threads:
            t.join()


def census_json(c: xtool.Census) -> dict:
    """Counts only. Census holds no stream text (codec names are classes)."""
    return {
        "depth": c.depth, "store_mode": c.store, "codec_list_classes": dict(c.codecs),
        "codec_list_count": sum(c.codecs.values()), "resources": c.resources,
        "dedup_entries": c.dd_entries, "dedup_memory": c.dd_memory,
        "records": c.records, "pieces_by_kind": dict(c.kinds),
        "pieces_by_group": {str(k): v for k, v in sorted(c.by_group.items())},
        "old_bytes_by_group": {str(k): v for k, v in sorted(c.group_old.items())},
        "new_bytes_by_group": {str(k): v for k, v in sorted(c.group_new.items())},
        "pieces_by_group_name": dict(c.pieces), "extended": c.extended, "nested": c.nested,
        "duplicated": c.duplicated, "patched": c.patched,
        "lz4_options": [{"variant": v, "level": lv, "acceleration": a, "block": b,
                         "linked": d, "patched": p, "pieces": n}
                        for (v, lv, a, b, d, p), n in sorted(c.lz4_words.items())],
        "plain_bytes": c.plain_bytes, "piece_bytes": c.piece_bytes,
        "payload_bytes": c.payload_bytes, "out_size": c.out_size,
        "largest_record": c.largest_record, "largest_piece": c.largest_piece,
        "ended_cleanly": c.ended_cleanly,
    }


class Pull:
    """read(n) over a stage's read(chunk), hashing what it gives."""

    def __init__(self, stage, chunk: int, stop):
        self.stage, self.chunk, self.stop = stage, chunk, stop
        self.buf, self.at, self.size, self.kept = b"", 0, 0, 0
        self.digest = hashlib.sha256()

    def __call__(self, n: int) -> bytes:
        if self.at >= len(self.buf):
            self.stop()
            self.buf, self.at = self.stage.read(self.chunk), 0
            self.kept = max(self.kept, getattr(self.stage, "kept", 0))
            self.digest.update(self.buf)
            self.size += len(self.buf)
            if not self.buf:
                return b""
        piece = self.buf[self.at:self.at + n]
        self.at += len(piece)
        return piece


def read_md5_set(path: Path) -> collections.Counter:
    """A file of MD5s, one per line (32 hex digits, nothing else). Refuses anything else, so
    no other text can come from it."""
    out: collections.Counter = collections.Counter()
    with open(path, encoding="ascii") as f:
        for line in f:
            h = line.strip().lower()
            if not h:
                continue
            if len(h) != 32 or any(c not in "0123456789abcdef" for c in h):
                raise CensusError("the MD5 set holds a line that is not one MD5")
            out[h] += 1
    return out


def run_trial(path: Path, threads: int, chunk: int, budget: int, workers: int,
              window: int, seconds: float | None, md5s: collections.Counter | None = None
              ) -> dict:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise CensusError("not a regular file")
        block, rest, arc = find_block(fd, path)
        k = arc.blocks.index(block)
        files = [(e.size, e.crc) for e in arc.entries if not e.is_dir and e.block == k]
        if sum(s for s, _c in files) != block.origsize:
            raise CensusError("the block's files do not add up to its size")
        out: dict = {"mode": "rebuild-trial", "stored_bytes": block.compsize,
                     "files_bytes": block.origsize, "files": len(files),
                     "crc_standard": arc.crc_poly == farc.CRC_STANDARD,
                     "index_warnings": len(arc.warnings),
                     "cm_threads": threads, "rebuild_workers": workers, "window": window,
                     "srep_budget": budget}
        if md5s is not None:
            out["md5_set_entries"] = sum(md5s.values())
        deadline = time.perf_counter() + seconds if seconds else None

        def stop() -> None:
            if deadline is not None and time.perf_counter() > deadline:
                raise Deadline()

        t0 = time.perf_counter()
        cm = fc.CmStage(fd, block.offset, block.compsize, threads, chunk, None, stop)
        srep = fc.SrepStage(cm, rest.stages[0].size, budget, chunk, None, stop)
        pull = Pull(srep, chunk, stop)
        try:
            # Every known variant: the index was read with accept_bad_index_crc, which
            # leaves the archive's polynomial at the standard one when the index's own
            # checks disagree.
            out.update(rebuild_trial(pull, files, farc.CRC_VARIANTS, workers, window, md5s))
            out["partial"] = False
        except Deadline:
            out["partial"] = True
            out["stored_fraction_read"] = cm.taken / block.compsize if block.compsize else 0
        out.update({"seconds": time.perf_counter() - t0, "peak_rss_mib": peak_mib(),
                    "stream_bytes": pull.size, "srep_kept_peak": pull.kept})
        if not out["partial"]:
            out["stream_sha256"] = pull.digest.hexdigest()
        return out
    finally:
        os.close(fd)


def run(path: Path, threads: int, chunk: int, budget: int, seconds: float | None,
        probe: bool) -> dict:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise CensusError("not a regular file")
        block, rest, _arc = find_block(fd, path)
        srep_stage = rest.stages[0]
        out: dict = {"chain_after_precomp": rest.kind, "stored_bytes": block.compsize,
                     "files_bytes": block.origsize, "cm_threads": threads, "chunk": chunk,
                     "srep_budget": budget, "srep_block_cap": srep_stage.size,
                     "planned_memory": threads * fc.CM_JOB_MEMORY + budget
                     + fc.srep_block_memory(srep_stage.size) + 3 * chunk}
        deadline = time.perf_counter() + seconds if seconds else None

        def stop() -> None:
            if deadline is not None and time.perf_counter() > deadline:
                raise Deadline()

        t0 = time.perf_counter()
        cm = fc.CmStage(fd, block.offset, block.compsize, threads, chunk, None, stop)
        out["cm_jobs"] = cm.jobs_total
        out["cm_job_size"] = cm.job_size
        if probe:  # the srep header's numbers only (its first 16 or 17 bytes)
            head = cm.read(17)
            flag = head[0] == 1
            h = head[1:17] if flag else head[:16]
            out["srep"] = {"flag_byte": flag, "format": h[8], "checksum_kind": h[9]}
            out["seconds"] = time.perf_counter() - t0
            out["peak_rss_mib"] = peak_mib()
            return out
        srep = fc.SrepStage(cm, srep_stage.size, budget, chunk, None, stop)
        tee = Tee(list(xtool.LAYOUTS))
        tee.start()
        digest, size, kept = hashlib.sha256(), 0, 0
        partial = False
        try:
            while piece := srep.read(chunk):
                size += len(piece)
                kept = max(kept, srep.kept)
                digest.update(piece)
                tee.put(piece)
                del piece
        except Deadline:
            partial = True
        tee.end()
        elapsed = time.perf_counter() - t0
        out.update({"partial": partial, "seconds": elapsed, "peak_rss_mib": peak_mib(),
                    "cm_jobs_done": cm.jobs_done,
                    "srep_format": srep.version, "srep_kept_peak": kept,
                    "stream_bytes": size})
        if partial:
            frac = cm.taken / block.compsize if block.compsize else 0
            out["stored_fraction_read"] = frac
            out["estimated_total_seconds"] = elapsed / frac if frac else None
            return out
        out["stream_sha256"] = digest.hexdigest()
        out["layouts"] = {}
        for name in xtool.LAYOUTS:
            r = tee.results[name]
            if r["ok"]:
                c = r["census"]
                exact = c.ended_cleanly and c.out_size == block.origsize
                out["layouts"][name] = {"read_exactly": exact, **census_json(c)}
            else:
                out["layouts"][name] = {"read_exactly": False, "reason": r["reason"],
                                        "offset": r["offset"],
                                        "unsupported": r["unsupported"]}
        return out
    finally:
        os.close(fd)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("archive", type=Path)
    ap.add_argument("--threads", type=int, default=4, help="cm jobs decoded at once (1-8)")
    ap.add_argument("--chunk", type=int, default=4 * MIB)
    ap.add_argument("--srep-budget-mib", type=int, default=fc.SREP_MEMORY_CAP // MIB,
                    help="memory srep may keep across blocks (pending matches)")
    ap.add_argument("--seconds", type=float, default=None,
                    help="stop after this long and print an estimate of the whole run")
    ap.add_argument("--probe", action="store_true",
                    help="print only the cm job count and the srep header's numbers")
    ap.add_argument("--rebuild-trial", action="store_true",
                    help="rebuild the lz4 pieces in memory and check the files' CRC-32s")
    ap.add_argument("--workers", type=int, default=8, help="rebuild threads (1-32)")
    ap.add_argument("--window-mib", type=int, default=256,
                    help="payload held while its pieces are rebuilt")
    ap.add_argument("--md5-set", type=Path, default=None,
                    help="with --rebuild-trial: a file of MD5s (one per line) to count the "
                         "rebuilt files against")
    a = ap.parse_args(argv)
    if not fc.cm_available():
        print("the native module is not built", file=sys.stderr)
        return 2
    if not 1 <= a.threads <= 8 or not MIB <= a.chunk <= 64 * MIB:
        print("choose 1-8 threads and a chunk of 1-64 MiB", file=sys.stderr)
        return 2
    if a.rebuild_trial and (not xtool.lz4_available() or not 1 <= a.workers <= 32):
        print("the trial needs the native module with LZ4, and 1-32 workers", file=sys.stderr)
        return 2
    try:
        if a.rebuild_trial:
            md5s = read_md5_set(a.md5_set) if a.md5_set else None
            out = run_trial(a.archive, a.threads, a.chunk, a.srep_budget_mib * MIB, a.workers,
                            a.window_mib * MIB, a.seconds, md5s)
        else:
            out = run(a.archive, a.threads, a.chunk, a.srep_budget_mib * MIB, a.seconds,
                      a.probe)
    except (CensusError, fc.CodecError, farc.FarcError) as exc:
        print(json.dumps({"error": type(exc).__name__, "reason": str(exc),
                          "peak_rss_mib": peak_mib()}))
        return 1
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
