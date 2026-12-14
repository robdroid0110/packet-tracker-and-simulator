"""Optional local-only PNG artwork for the logical canvas.

The distribution contains no third-party artwork. A user can configure an
external directory containing artwork they are entitled to use. This module
never reads from project files or lab data.
"""
import os
from pathlib import Path
import re
import struct
from functools import lru_cache

KEY = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
MAX_BYTES = 256 * 1024

@lru_cache(maxsize=4)
def _read_pack(directory):
    result = {}
    if not directory:
        return result
    root = Path(directory).expanduser()
    if not root.is_dir():
        return result
    for path in sorted(root.glob("*.png"))[:256]:
        key = path.stem
        if not KEY.fullmatch(key) or path.is_symlink():
            continue
        try:
            if not path.is_file() or path.stat().st_size > MAX_BYTES:
                continue
            data = path.read_bytes()
            if len(data) > MAX_BYTES or len(data) < 33 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
                continue
            w,h = struct.unpack(">II",data[16:24])
            if not 0 < w <= 512 or not 0 < h <= 512:
                continue
            result[key] = (data, w, h)
        except OSError:
            continue
    return result

def _pack():
    return _read_pack(os.environ.get("PACKETTRACKER_CANVAS_ART",""))

def manifest():
    return {key: {"width": w, "height": h} for key, (_,w,h) in _pack().items()}

def artwork(key):
    item = _pack().get(key)
    return item[0] if item else None
