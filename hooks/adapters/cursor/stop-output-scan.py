#!/usr/bin/env python3
"""CLI entrypoint shim for the Cursor stop-output-scan hook."""

from __future__ import annotations

import sys
from pathlib import Path


def main() -> None:
    """Insert sibling hook directory and delegate to stop_output_scan.main."""
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    from stop_output_scan import main as _run

    _run()


if __name__ == "__main__":
    main()
