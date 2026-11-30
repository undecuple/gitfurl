"""Print a bounded, metadata-only FreeArc footer diagnostic, without extracting files."""

import argparse
import json
import os
import stat
from dataclasses import asdict, dataclass
from pathlib import Path

from gitfurl import farc

PROBE_SCAN = 64 * 1024  # wider than farc.FOOTER_SCAN; never used to select an index


@dataclass(frozen=True)
class FooterProbe:
    scanned_bytes: int
    signature_hits: int
    eof_crc_matches: int
    eof_crc_mismatches: int
    earlier_crc_matches: int
    nearest_earlier_trailing_bytes: int | None
    nearest_earlier_start_from_eof: int | None


def probe_tail(tail: bytes, size: int) -> FooterProbe:
    """Summarise the descriptors farc's own parser finds in `tail` (descriptor CRCs only)."""
    eof_ok = eof_bad = earlier_ok = 0
    nearest = distance = None
    for c in farc._footer_candidates(tail, size):
        matches = c.stored_crc == c.computed_crc
        if c.trailing == 0:
            eof_ok += int(matches)
            eof_bad += int(not matches)
        elif matches:
            earlier_ok += 1
            if nearest is None or c.trailing < nearest:
                nearest, distance = c.trailing, len(tail) - c.at
    return FooterProbe(len(tail), tail.count(farc.SIGNATURE), eof_ok, eof_bad, earlier_ok,
                       nearest, distance)


def probe_footer(path: Path) -> FooterProbe:
    """Read at most the final 64 KiB of a regular file, without following symlinks."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise farc.FarcError("not a regular file")
        scan = min(st.st_size, PROBE_SCAN)
        return probe_tail(farc._pread(fd, st.st_size, st.st_size - scan, scan), st.st_size)
    finally:
        os.close(fd)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archives", nargs="+", type=Path)
    args = parser.parse_args()
    status = 0
    for number, path in enumerate(args.archives, 1):
        try:
            result = asdict(probe_footer(path))
        except (OSError, ValueError):
            result = {"error": "file could not be read as a regular file"}
            status = 1
        print(json.dumps({"archive": number, **result}))
    return status


if __name__ == "__main__":
    raise SystemExit(main())
