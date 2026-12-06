"""Unified-diff / apply_patch backend."""
from __future__ import annotations
import difflib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


@dataclass
class ApplyResult:
    ok: bool
    status: str  # apply_ok | rejected | wrong_location
    message: str = ""
    retries: int = 0
    details: dict = field(default_factory=dict)


def make_unified_diff(old_text: str, new_text: str, path: str = "file.js",
                      context: int = 3) -> str:
    old_lines = old_text.splitlines(keepends=True)
    new_lines = new_text.splitlines(keepends=True)
    # Ensure trailing newline semantics for difflib
    if old_text and not old_text.endswith("\n"):
        old_lines = old_text.splitlines(keepends=True)
    diff = difflib.unified_diff(
        old_lines, new_lines,
        fromfile=f"a/{path}", tofile=f"b/{path}",
        n=context,
    )
    return "".join(diff)


def apply_unified_diff(path: Path, diff_text: str) -> ApplyResult:
    """Apply a unified diff to a file. Rejects on context mismatch."""
    if not diff_text.strip():
        return ApplyResult(False, "rejected", "empty diff")

    try:
        import subprocess
        # Prefer system patch for fidelity to git-style apply
        result = subprocess.run(
            ["patch", "-p1", "--forward", "--batch", "-i", "-", str(path.name)],
            cwd=str(path.parent),
            input=diff_text,
            capture_output=True,
            text=True,
        )
        if result.returncode == 0:
            return ApplyResult(True, "apply_ok", result.stdout.strip())
        # Fallback: try python application for simple single-hunk diffs
        py = _apply_diff_python(path, diff_text)
        if py.ok:
            return py
        return ApplyResult(
            False, "rejected",
            f"patch failed: {result.stderr.strip() or result.stdout.strip()}",
            details={"stderr": result.stderr, "stdout": result.stdout},
        )
    except FileNotFoundError:
        return _apply_diff_python(path, diff_text)


def _apply_diff_python(path: Path, diff_text: str) -> ApplyResult:
    """Minimal unified-diff applier (single file, context must match exactly)."""
    original = path.read_text(encoding="utf-8")
    lines = original.splitlines(keepends=True)
    # Parse hunks
    hunks = []
    hunk_lines = []
    old_start = new_start = None
    for raw in diff_text.splitlines(keepends=True):
        if raw.startswith("@@"):
            if old_start is not None:
                hunks.append((old_start, new_start, hunk_lines))
            hunk_lines = []
            # @@ -l,s +l,s @@
            try:
                parts = raw.split()
                old_spec = parts[1]  # -l,s
                new_spec = parts[2]  # +l,s
                old_start = int(old_spec.split(",")[0][1:])
                new_start = int(new_spec.split(",")[0][1:])
            except (IndexError, ValueError) as e:
                return ApplyResult(False, "rejected", f"bad hunk header: {raw!r}: {e}")
        elif raw.startswith("---") or raw.startswith("+++") or raw.startswith("diff "):
            continue
        elif old_start is not None:
            hunk_lines.append(raw)
    if old_start is not None:
        hunks.append((old_start, new_start, hunk_lines))
    if not hunks:
        return ApplyResult(False, "rejected", "no hunks found")

    # Apply hunks from bottom to top so line numbers stay valid
    out = list(lines)
    for old_start, _new_start, hlines in sorted(hunks, key=lambda h: h[0], reverse=True):
        old_chunk = []
        new_chunk = []
        for hl in hlines:
            if not hl:
                continue
            tag, body = hl[0], hl[1:]
            if tag == " ":
                old_chunk.append(body if body.endswith("\n") or body == "" else body)
                new_chunk.append(body if body.endswith("\n") or body == "" else body)
            elif tag == "-":
                old_chunk.append(body)
            elif tag == "+":
                new_chunk.append(body)
            elif tag == "\\":
                continue
            else:
                # malformed
                return ApplyResult(False, "rejected", f"bad hunk line: {hl!r}")

        # Normalize: difflib keeps newlines in body when keepends=True
        def norm(chunk):
            result = []
            for c in chunk:
                if c.endswith("\n"):
                    result.append(c)
                else:
                    result.append(c + ("\n" if True else ""))
            return result

        # Rebuild with keepends from original split
        old_expect = []
        new_produce = []
        for hl in hlines:
            if hl.startswith("\\"):
                continue
            tag = hl[0]
            body = hl[1:]
            # body may or may not include trailing newline depending on source
            if not body.endswith("\n") and tag in " +-":
                # leave as-is; compare against file lines without forcing
                pass
            if tag == " ":
                old_expect.append(body if body.endswith("\n") else body + "\n")
                new_produce.append(body if body.endswith("\n") else body + "\n")
            elif tag == "-":
                old_expect.append(body if body.endswith("\n") else body + "\n")
            elif tag == "+":
                new_produce.append(body if body.endswith("\n") else body + "\n")

        # Handle files without final newline carefully: compare stripped endings loosely
        idx = old_start - 1
        if idx < 0 or idx + len(old_expect) > len(out):
            return ApplyResult(False, "rejected", f"hunk out of range at line {old_start}")

        window = out[idx: idx + len(old_expect)]
        # Exact context match required
        if window != old_expect:
            # Try without forcing newline on last lines of file
            window_raw = [l if l.endswith("\n") else l + "\n" for l in
                          (x.rstrip("\n") + "\n" for x in
                           [w.rstrip("\n") for w in window])]
            # Simpler: compare rstrip newline content
            if [w.rstrip("\n") for w in window] != [e.rstrip("\n") for e in old_expect]:
                return ApplyResult(
                    False, "rejected",
                    f"context mismatch at line {old_start}",
                    details={"expected": old_expect, "got": window},
                )
        out[idx: idx + len(old_expect)] = new_produce

    # Write back; preserve whether original had trailing newline if possible
    text = "".join(out)
    if original and not original.endswith("\n") and text.endswith("\n"):
        # If original had no final newline and we only touched earlier lines, keep style
        pass
    path.write_text(text, encoding="utf-8")
    return ApplyResult(True, "apply_ok", "python patch applied")
