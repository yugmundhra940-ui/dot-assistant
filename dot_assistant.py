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
_parts = sorted(p for p in _here.glob("dot_assistant.b64.*") if p.name.rsplit(".", 1)[-1].isdigit())
_packed = "".join("".join(p.read_text(encoding="ascii").split()) for p in _parts)
_code = gzip.decompress(base64.b64decode(_packed))
exec(compile(_code, str(_here / "dot_assistant.py"), "exec"), globals())
