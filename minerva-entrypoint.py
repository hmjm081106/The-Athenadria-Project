#!/usr/bin/env python3
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Minerva entry point."""
import sys
sys.path.insert(0, "/usr/lib")
from minerva.cli import main
if __name__ == "__main__":
    sys.exit(main())
