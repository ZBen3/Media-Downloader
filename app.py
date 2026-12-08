"""Entry point of the built app. See spotify_downloader/ for the code."""

import os
import sys

if sys.platform == "win32":  # on the Mac, py2app sets this
    os.environ["RESOURCEPATH"] = os.path.dirname(os.path.abspath(__file__))

from spotify_downloader.__main__ import main

if __name__ == "__main__":
    main()
