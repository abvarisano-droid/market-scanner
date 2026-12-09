"""sha256 of the prompt, rules and bounds files. GENESIS pins these so later edits are visible."""
from __future__ import annotations

import hashlib
from pathlib import Path

from scanner.paper import config


def file_sha256(path) -> str:
    """sha256 of the file with CRLF read as LF, so a Windows checkout and Linux CI give the same pin."""
    return hashlib.sha256(Path(path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def pin_hashes(root=None) -> dict:
    root = Path(root) if root is not None else config.ROOT
    return {"prompt": file_sha256(root / config.PROMPT_PATH),
            "rules": file_sha256(root / config.RULES_PATH),
            "bounds": file_sha256(root / config.BOUNDS_PATH)}
