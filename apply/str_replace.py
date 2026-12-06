"""Exact string replacement backend (old_string → new_string)."""
from __future__ import annotations
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class ApplyResult:
    ok: bool
    status: str  # apply_ok | rejected | wrong_location
    message: str = ""
    retries: int = 0
    details: dict = field(default_factory=dict)


def apply_str_replace(
    path: Path,
    old_string: str,
    new_string: str,
    *,
    replace_all: bool = False,
) -> ApplyResult:
    if old_string == "":
        return ApplyResult(False, "rejected", "empty old_string")
    if old_string == new_string:
        return ApplyResult(False, "rejected", "old_string == new_string")

    text = path.read_text(encoding="utf-8")
    count = text.count(old_string)

    if count == 0:
        return ApplyResult(
            False, "rejected",
            "String to replace not found in file",
            details={"old_preview": repr(old_string[:80])},
        )

    if count > 1 and not replace_all:
        return ApplyResult(
            False, "rejected",
            f"old_string matched {count} times; refuse ambiguous edit "
            "(pass replace_all=true to replace every match)",
            details={"match_count": count},
        )

    if replace_all:
        new_text = text.replace(old_string, new_string)
    else:
        new_text = text.replace(old_string, new_string, 1)

    path.write_text(new_text, encoding="utf-8")
    return ApplyResult(
        True, "apply_ok",
        f"replaced {count if replace_all else 1} occurrence(s)",
        details={"match_count": count, "replace_all": replace_all},
    )
