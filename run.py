#!/usr/bin/env python3
"""PyInstaller and standalone entry point."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "src"))

from effectcraft_proxies.__main__ import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
