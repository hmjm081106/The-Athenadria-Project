#!/usr/bin/env python3
"""Minerva entry point."""
import sys
sys.path.insert(0, "/usr/lib")
from minerva.cli import main
if __name__ == "__main__":
    sys.exit(main())
