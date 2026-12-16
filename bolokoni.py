#!/usr/bin/env python3
"""Run Bolokoni from a copy of this folder, without installing it."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from bolokoni_mcp.__main__ import main  # noqa: E402

main()
