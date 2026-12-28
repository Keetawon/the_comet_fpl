"""Install only the verified MSYS2 FriBidi runtime in this project's Windows venv.
Run with uv run --no-project --with zstandard python tools/windows_shaping.py
"""

import hashlib
import io
import tarfile
import urllib.request
from pathlib import Path

import zstandard

URL = "https://repo.msys2.org/mingw/mingw64/mingw-w64-x86_64-fribidi-1.0.18-1-any.pkg.tar.zst"
SHA256 = "0855a60a2060e2d07d71531839fcd05ef75043c93b8feeede2087533c5bc9b64"
dest = Path(__file__).resolve().parents[1] / ".venv" / "Scripts"
if not (dest / "python.exe").is_file():
    raise SystemExit("Run uv sync in social first")
with urllib.request.urlopen(URL, timeout=20) as source:
    data = source.read(500_000)
if hashlib.sha256(data).hexdigest() != SHA256:
    raise SystemExit("Unexpected archive digest")
with zstandard.ZstdDecompressor().stream_reader(data) as reader:
    with tarfile.open(fileobj=io.BytesIO(reader.read()), mode="r:") as tf:
        for name in ["bin/libfribidi-0.dll", "share/licenses/fribidi/COPYING"]:
            item = tf.extractfile("mingw64/" + name)
            if item is None:
                raise SystemExit("Missing library")
            (dest / Path(name).name).write_bytes(item.read())
