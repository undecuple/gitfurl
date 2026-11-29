"""Print a bounded, metadata-only FreeArc footer diagnostic, without extracting files."""

import argparse
import json
from dataclasses import asdict
from pathlib import Path

from gitfurl import farc


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archives", nargs="+", type=Path)
    args = parser.parse_args()
    status = 0
    for number, path in enumerate(args.archives, 1):
        try:
            result = asdict(farc.probe_footer(path))
        except (OSError, ValueError):
            result = {"error": "file could not be read as a regular file"}
            status = 1
        print(json.dumps({"archive": number, **result}))
    return status


if __name__ == "__main__":
    raise SystemExit(main())
