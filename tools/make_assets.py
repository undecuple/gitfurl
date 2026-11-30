#!/usr/bin/env python3
"""Generate the artwork: runs tools/make_manual_assets.py with the same options."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

if __name__ == "__main__":
    from make_manual_assets import main

    main()
