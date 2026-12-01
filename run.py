#!/usr/bin/env python3
"""Run tenon straight from a checkout, with nothing installed.

    python run.py build
    python run.py demo
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from tenon.cli import main  # noqa: E402  (the path has to be set up first)

if __name__ == "__main__":
    sys.exit(main())
