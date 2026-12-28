"""THE COMET MATCHDAY. Independent, read-only consumer of published football data."""

import sys
from pathlib import Path

if sys.platform == "win32":
    import ctypes

    _fribidi = Path(sys.executable).with_name("libfribidi-0.dll")
    if _fribidi.is_file():
        _runtime = ctypes.WinDLL(str(_fribidi))
