#!/usr/bin/env python3
"""Run the built-in demo and check it against what it claims.

    python run_demos.py

Exit code 0 means the engine still behaves the way the README says it does.
"""

from __future__ import annotations

import sys

from tenon.cli import main

if __name__ == "__main__":
    sys.exit(main(["demo", *sys.argv[1:]]))
