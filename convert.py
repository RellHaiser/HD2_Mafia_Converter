#!/usr/bin/env python3
"""Converts Hidden & Dangerous 2 models, animations and shadows for Mafia (2002). See README.md or --help."""
import sys

if sys.version_info < (3, 8):
    sys.exit("This needs Python 3.8 or newer.")

from hd2_mafia.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
