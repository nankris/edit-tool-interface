"""Hash-anchored (hashline-style) edit backend."""
from __future__ import annotations
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .hashutil import annotate, line_hash


@dataclass
class ApplyResult:
    ok: bool
    status: str  # apply_ok | rejected | wrong_location
    message: str = ""
    retries: int = 0
    details: dict = field(default_factory=dict)


def snapshot(path: Path) -> list[dict]:
    text = path.read_text(encoding="utf-8")
    return [
        {"line": n, "hash": h, "content": ln}
        for n, h, ln in annotate(text)
    ]


def apply_hash_edits(path: Path, edits: list[dict[str, Any]]) -> ApplyResult:
    """
    Apply hash-anchored edits.

    Edit schema (one of):
      {"op": "replace_line", "line": N, "hash": "xx", "content": "new line"}
      {"op": "replace_range", "start_line": A, "start_hash": "xx",
       "end_line": B, "end_hash": "yy", "content": "line1\\nline2"}
      {"op": "insert_after", "line": N, "hash": "xx", "content": "..."}
      {"op": "delete_range", "start_line": A, "start_hash": "xx",
       "end_line": B, "end_hash": "yy"}
    """
    if not edits:
        return ApplyResult(False, "rejected", "no edits")

    text = path.read_text(encoding="utf-8")
    rows = annotate(text)  # (n, h, content)
    by_line = {n: (h, ln) for n, h, ln in rows}

    # Validate all anchors first (atomic — reject whole batch on mismatch)
    for ed in edits:
        op = ed.get("op")
        if op in ("replace_line", "insert_after"):
            n = int(ed["line"])
            expect_h = ed["hash"]
            if n not in by_line:
                return ApplyResult(
                    False, "rejected",
                    f"line {n} out of range (file has {len(by_line)} lines)",
                    details={"stale": True},
                )
            actual_h, _ = by_line[n]
            if actual_h != expect_h:
                return ApplyResult(
                    False, "rejected",
                    f"hash mismatch at line {n}: expected {expect_h}, got {actual_h} "
                    "(file changed since snapshot — stale edit)",
                    details={"stale": True, "line": n, "expected": expect_h, "actual": actual_h},
                )
        elif op in ("replace_range", "delete_range"):
            for key_line, key_hash in (
                ("start_line", "start_hash"),
                ("end_line", "end_hash"),
            ):
                n = int(ed[key_line])
                expect_h = ed[key_hash]
                if n not in by_line:
                    return ApplyResult(
                        False, "rejected",
                        f"line {n} out of range",
                        details={"stale": True},
                    )
                actual_h, _ = by_line[n]
                if actual_h != expect_h:
                    return ApplyResult(
                        False, "rejected",
                        f"hash mismatch at line {n}: expected {expect_h}, got {actual_h} "
                        "(stale edit)",
                        details={"stale": True, "line": n},
                    )
        else:
            return ApplyResult(False, "rejected", f"unknown op: {op}")

    # Apply from bottom to top
    lines = [ln for _n, _h, ln in rows]

    def split_content(c: str) -> list[str]:
        if c == "":
            return []
        return c.split("\n")

    for ed in sorted(edits, key=_edit_sort_key, reverse=True):
        op = ed["op"]
        if op == "replace_line":
            n = int(ed["line"])
            lines[n - 1] = ed["content"]
        elif op == "insert_after":
            n = int(ed["line"])
            new_lines = split_content(ed["content"])
            lines[n:n] = new_lines
        elif op == "delete_range":
            a, b = int(ed["start_line"]), int(ed["end_line"])
            del lines[a - 1:b]
        elif op == "replace_range":
            a, b = int(ed["start_line"]), int(ed["end_line"])
            new_lines = split_content(ed["content"])
            lines[a - 1:b] = new_lines

    # Preserve final newline if original had one
    out = "\n".join(lines)
    if text.endswith("\n"):
        out += "\n"
    path.write_text(out, encoding="utf-8")
    return ApplyResult(True, "apply_ok", f"applied {len(edits)} hash-anchored edit(s)")


def _edit_sort_key(ed: dict) -> int:
    if "line" in ed:
        return int(ed["line"])
    return int(ed.get("start_line", 0))


def build_edits_from_line_ops(
    snapshot_rows: list[dict],
    line_ops: list[dict],
) -> list[dict]:
    """
    Convert oracle line ops into hash-anchored edits using a snapshot.

    line_ops items:
      {"op": "replace_lines", "start": A, "end": B, "new_lines": ["..."]}
      {"op": "insert_after", "line": N, "new_lines": ["..."]}
      {"op": "delete_lines", "start": A, "end": B}
    """
    by_line = {r["line"]: r for r in snapshot_rows}
    edits = []
    for op in line_ops:
        kind = op["op"]
        if kind == "replace_lines":
            a, b = int(op["start"]), int(op["end"])
            if a == b:
                edits.append({
                    "op": "replace_line",
                    "line": a,
                    "hash": by_line[a]["hash"],
                    "content": op["new_lines"][0] if op["new_lines"] else "",
                })
            else:
                edits.append({
                    "op": "replace_range",
                    "start_line": a,
                    "start_hash": by_line[a]["hash"],
                    "end_line": b,
                    "end_hash": by_line[b]["hash"],
                    "content": "\n".join(op["new_lines"]),
                })
        elif kind == "insert_after":
            n = int(op["line"])
            edits.append({
                "op": "insert_after",
                "line": n,
                "hash": by_line[n]["hash"],
                "content": "\n".join(op["new_lines"]),
            })
        elif kind == "delete_lines":
            a, b = int(op["start"]), int(op["end"])
            edits.append({
                "op": "delete_range",
                "start_line": a,
                "start_hash": by_line[a]["hash"],
                "end_line": b,
                "end_hash": by_line[b]["hash"],
            })
        else:
            raise ValueError(f"unknown line op: {kind}")
    return edits
