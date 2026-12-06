"""Short per-line content hashes (hashline-style)."""
from __future__ import annotations
import hashlib


def line_hash(line: str, length: int = 2) -> str:
    # Hash the raw line content (including trailing whitespace, excluding newline)
    digest = hashlib.sha1(line.encode("utf-8")).hexdigest()
    return digest[:length]


def annotate(text: str, length: int = 2) -> list[tuple[int, str, str]]:
    """Return list of (1-based line_no, hash, line_without_newline)."""
    lines = text.splitlines(keepends=False)
    return [(i + 1, line_hash(ln, length), ln) for i, ln in enumerate(lines)]


def annotated_view(text: str, length: int = 2) -> str:
    rows = annotate(text, length)
    return "\n".join(f"{n}:{h}|{ln}" for n, h, ln in rows)
