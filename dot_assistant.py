#!/usr/bin/env python3
"""Cursor dot assistant for Windows.

The app code is packed in the dot_assistant.b64.* files next to this file.
This small starter unpacks it and runs it.
"""
from __future__ import annotations

import base64
import gzip
from pathlib import Path

_here = Path(__file__).resolve().parent
_parts = sorted((p for p in _here.glob("dot_assistant.b64.*") if p.name.rsplit(".", 1)[-1].isdigit()),
                key=lambda p: int(p.name.rsplit(".", 1)[-1]))
_packed = ""
_code = None
for _part in _parts:
    _packed += "".join(_part.read_text(encoding="ascii").split())
    try:
        _code = gzip.decompress(base64.b64decode(_packed))
        break
    except Exception:
        continue
if _code is None:
    raise SystemExit("The app files are damaged. Download the zip again.")
exec(compile(_code, str(_here / "dot_assistant.py"), "exec"), globals())
