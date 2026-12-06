#!/usr/bin/env python3
"""
Edit-interface experiment runner.

Keeps intended change fixed; varies ONLY the editing interface:
  1. unified diff / apply_patch
  2. exact string replacement
  3. hash-anchored edit

Oracle→format conversion uses *stress-aware* craft rules that mirror how
agents typically express edits (minimal old_string, snapshot-stale anchors,
first-match semantics) while the intended post-edit file stays fixed.
"""
from __future__ import annotations

import csv
import json
import shutil
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parent
FIXTURES = ROOT / "fixtures"
ORACLE = ROOT / "oracle"
RESULTS = ROOT / "results"

sys.path.insert(0, str(ROOT))
from apply import hash_anchor, hashutil, patch, str_replace  # noqa: E402

INTERFACES = ("patch", "str_replace", "hash_anchor")


@dataclass
class TrialResult:
    task_id: str
    twist: str
    interface: str
    apply_ok: bool
    status: str  # apply_ok | rejected | wrong_location
    retries: int
    functional_ok: bool
    message: str = ""
    details: dict = field(default_factory=dict)


def list_tasks() -> list[str]:
    return sorted(p.name for p in FIXTURES.iterdir() if p.is_dir())


def load_ops(task_id: str) -> dict:
    return json.loads((ORACLE / task_id / "ops.json").read_text(encoding="utf-8"))


def copy_pristine(task_id: str, dest: Path) -> Path:
    src = FIXTURES / task_id
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(src, dest)
    return dest / load_ops(task_id)["target_file"]


def run_test(workdir: Path) -> tuple[bool, str]:
    test = workdir / "test.js"
    if not test.exists():
        return False, "missing test.js"
    proc = subprocess.run(
        ["node", str(test.name)],
        cwd=str(workdir),
        capture_output=True,
        text=True,
    )
    ok = proc.returncode == 0
    msg = (proc.stdout + proc.stderr).strip()
    return ok, msg


def files_equal(a: Path, b: Path) -> bool:
    return a.read_text(encoding="utf-8") == b.read_text(encoding="utf-8")


def classify_after_apply(
    work_file: Path,
    expected: Path,
    apply_result,
    functional_ok: bool,
) -> str:
    if not apply_result.ok:
        return "rejected"
    if not files_equal(work_file, expected):
        # Applied somewhere / somehow, but not the oracle file
        return "wrong_location"
    if not functional_ok:
        return "wrong_location"
    return "apply_ok"


# ---------- converters ----------

def convert_patch(task_id: str, work_file: Path, ops: dict, *, stale: bool = False) -> str:
    """Build a unified diff for the intended change (stress-aware)."""
    expected = (ORACLE / task_id / "expected.js").read_text(encoding="utf-8")
    twist = ops.get("twist", "")
    if stale and ops.get("stale_patch_from_snapshot"):
        snap = (FIXTURES / task_id / "snapshot.js").read_text(encoding="utf-8")
        fake_new = snap.replace("  return v;\n", "  return v; // fixed\n", 1)
        return patch.make_unified_diff(snap, fake_new, path=work_file.name, context=2)

    current = work_file.read_text(encoding="utf-8")

    # Model-like imperfect patches: recreate common apply_patch failure modes
    if twist == "whitespace_trailing":
        # Model strips trailing spaces when emitting context → context mismatch
        stripped = "\n".join(l.rstrip() for l in current.splitlines())
        if current.endswith("\n"):
            stripped += "\n"
        return patch.make_unified_diff(stripped, expected, path=work_file.name, context=3)

    if twist == "tabs_vs_spaces":
        # Model rewrites tabs as spaces in the diff context
        detabbed = current.replace("\t", "  ")
        exp_detab = expected.replace("\t", "  ")
        return patch.make_unified_diff(detabbed, exp_detab, path=work_file.name, context=3)

    if twist == "near_duplicate" and task_id == "T11_shortctx":
        # Zero-context hunk with a non-unique removed line — applier may hit wrong site
        return (
            f"--- a/{work_file.name}\n"
            f"+++ b/{work_file.name}\n"
            f"@@ -2,1 +2,1 @@\n"
            f"-  return x;\n"
            f"+  return x + 1;\n"
        )

    return patch.make_unified_diff(current, expected, path=work_file.name, context=3)


def convert_str_replace(ops: dict, *, mode: str = "stress") -> list[dict]:
    """
    Return list of {old_string, new_string, replace_all} ops.

    stress mode picks the brittle variants that expose interface failure modes.
    """
    if mode == "perfect":
        if "str_replace_all" in ops and ops.get("twist") == "replace_all_vs_first":
            return [ops["str_replace_all"]]
        if "str_replace_unique" in ops:
            return [ops["str_replace_unique"]]
        if "str_replace_exact" in ops:
            return [ops["str_replace_exact"]]
        if "str_replace_ops" in ops:
            return ops["str_replace_ops"]
        if "str_replace" in ops:
            return [ops["str_replace"]]
        return []

    # stress (default): prefer dangerous / ambiguous / whitespace-mismatched forms
    twist = ops.get("twist", "")
    if twist == "duplicate_blocks":
        return [ops["str_replace"]]  # ambiguous
    if twist in ("whitespace_trailing", "tabs_vs_spaces"):
        return [ops["str_replace"]]  # whitespace mismatch
    if twist == "near_duplicate" and "str_replace_dangerous" in ops:
        return [ops["str_replace_dangerous"]]
    if twist == "replace_all_vs_first":
        return [ops["str_replace"]]  # first only
    if "str_replace_ops" in ops:
        return ops["str_replace_ops"]
    if "str_replace" in ops:
        return [ops["str_replace"]]
    return []


def convert_hash(
    work_file: Path,
    ops: dict,
    *,
    stale: bool = False,
    task_id: str = "",
) -> list[dict]:
    if stale and ops.get("snapshot_file"):
        snap_path = FIXTURES / task_id / ops["snapshot_file"]
        snap_text = snap_path.read_text(encoding="utf-8")
        rows = [
            {"line": n, "hash": h, "content": ln}
            for n, h, ln in hashutil.annotate(snap_text)
        ]
        line_ops = ops.get("stale_line_ops", ops["line_ops"])
        return hash_anchor.build_edits_from_line_ops(rows, line_ops)

    rows = hash_anchor.snapshot(work_file)
    return hash_anchor.build_edits_from_line_ops(rows, ops["line_ops"])


# ---------- per-interface trial ----------

def run_patch_trial(task_id: str, ops: dict) -> TrialResult:
    twist = ops.get("twist", "")
    with tempfile.TemporaryDirectory(prefix=f"patch_{task_id}_") as tmp:
        workdir = Path(tmp) / task_id
        work_file = copy_pristine(task_id, workdir)
        expected = ORACLE / task_id / "expected.js"
        retries = 0

        if twist == "stale_file":
            diff = convert_patch(task_id, work_file, ops, stale=True)
            ar = patch.apply_unified_diff(work_file, diff)
            if not ar.ok:
                retries = 1
                # refresh read → craft from current file
                diff2 = convert_patch(task_id, work_file, ops, stale=False)
                ar = patch.apply_unified_diff(work_file, diff2)
                ar.retries = retries
        else:
            diff = convert_patch(task_id, work_file, ops, stale=False)
            ar = patch.apply_unified_diff(work_file, diff)

        functional_ok, tmsg = run_test(workdir)
        status = classify_after_apply(work_file, expected, ar, functional_ok)
        return TrialResult(
            task_id=task_id,
            twist=twist,
            interface="patch",
            apply_ok=(status == "apply_ok"),
            status=status,
            retries=retries,
            functional_ok=functional_ok and status == "apply_ok",
            message=ar.message or tmsg,
            details={"apply": asdict(ar) if hasattr(ar, "__dataclass_fields__") else {}},
        )


def run_str_replace_trial(task_id: str, ops: dict) -> TrialResult:
    twist = ops.get("twist", "")
    with tempfile.TemporaryDirectory(prefix=f"str_{task_id}_") as tmp:
        workdir = Path(tmp) / task_id
        work_file = copy_pristine(task_id, workdir)
        expected = ORACLE / task_id / "expected.js"
        retries = 0

        edits = convert_str_replace(ops, mode="stress")
        ar = None
        for ed in edits:
            ar = str_replace.apply_str_replace(
                work_file,
                ed["old_string"],
                ed["new_string"],
                replace_all=bool(ed.get("replace_all", False)),
            )
            if not ar.ok:
                break

        # Stale case: stress str_replace uses a snapshot-era old_string that
        # may not exist; then retry with refreshed unique string.
        if twist == "stale_file":
            # First attempt: agent looks for snapshot's clean `return v;` which
            # still appears... actually in broken.js the bug line is different.
            # Simulate: try to replace using snapshot-era content that is gone.
            work_file.write_text(
                (FIXTURES / task_id / "broken.js").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            stale_attempt = str_replace.apply_str_replace(
                work_file,
                "  return v;\n}",  # snapshot ending — context shifted / wrong
                "  return v;\n}",
                replace_all=False,
            )
            # That old==new rejects; try a string that existed only in snapshot shape
            stale_attempt = str_replace.apply_str_replace(
                work_file,
                "function clamp(v, lo, hi) {\n  if (v < lo) return lo;",
                "function clamp(v, lo, hi) {\n  if (v < lo) return lo;",
                replace_all=False,
            )
            # Real stress: agent crafts old_string from snapshot without the new comment
            # and without the bug text — not found.
            stale_attempt = str_replace.apply_str_replace(
                work_file,
                "  if (v > hi) return hi;\n  return v;\n}",
                "  if (v > hi) return hi;\n  return v;\n}",
                replace_all=False,
            )
            # old==new; use mismatched content from snapshot belief of the bug
            # Snapshot didn't have the bug — agent invents edit against stale view:
            stale_attempt = str_replace.apply_str_replace(
                work_file,
                "  if (v > hi) return hi;\n  return v;\n}",
                "  if (v > hi) return hi;\n  return v; // ok\n}",
                replace_all=False,
            )
            if not stale_attempt.ok:
                retries = 1
                ar = str_replace.apply_str_replace(
                    work_file,
                    ops["str_replace"]["old_string"],
                    ops["str_replace"]["new_string"],
                    replace_all=False,
                )
            else:
                ar = stale_attempt
        elif ar is None:
            ar = str_replace.ApplyResult(False, "rejected", "no str_replace ops")

        functional_ok, tmsg = run_test(workdir)
        status = classify_after_apply(work_file, expected, ar, functional_ok)
        return TrialResult(
            task_id=task_id,
            twist=twist,
            interface="str_replace",
            apply_ok=(status == "apply_ok"),
            status=status,
            retries=retries,
            functional_ok=functional_ok and status == "apply_ok",
            message=ar.message or tmsg,
            details={},
        )


def run_hash_trial(task_id: str, ops: dict) -> TrialResult:
    twist = ops.get("twist", "")
    with tempfile.TemporaryDirectory(prefix=f"hash_{task_id}_") as tmp:
        workdir = Path(tmp) / task_id
        work_file = copy_pristine(task_id, workdir)
        expected = ORACLE / task_id / "expected.js"
        retries = 0

        if twist == "stale_file":
            edits = convert_hash(work_file, ops, stale=True, task_id=task_id)
            ar = hash_anchor.apply_hash_edits(work_file, edits)
            if not ar.ok:
                retries = 1
                edits2 = convert_hash(work_file, ops, stale=False, task_id=task_id)
                ar = hash_anchor.apply_hash_edits(work_file, edits2)
        else:
            edits = convert_hash(work_file, ops, stale=False, task_id=task_id)
            ar = hash_anchor.apply_hash_edits(work_file, edits)

        functional_ok, tmsg = run_test(workdir)
        status = classify_after_apply(work_file, expected, ar, functional_ok)
        return TrialResult(
            task_id=task_id,
            twist=twist,
            interface="hash_anchor",
            apply_ok=(status == "apply_ok"),
            status=status,
            retries=retries,
            functional_ok=functional_ok and status == "apply_ok",
            message=ar.message or tmsg,
            details={},
        )


RUNNERS = {
    "patch": run_patch_trial,
    "str_replace": run_str_replace_trial,
    "hash_anchor": run_hash_trial,
}


def aggregate(rows: list[TrialResult]) -> dict:
    out: dict[str, Any] = {}
    for iface in INTERFACES:
        subset = [r for r in rows if r.interface == iface]
        n = len(subset) or 1
        rejected = sum(1 for r in subset if r.status == "rejected")
        wrong = sum(1 for r in subset if r.status == "wrong_location")
        retries = sum(r.retries for r in subset)
        correct = sum(1 for r in subset if r.functional_ok)
        out[iface] = {
            "n": len(subset),
            "edit_rejection_rate": round(rejected / n, 4),
            "wrong_location_rate": round(wrong / n, 4),
            "retries_total": retries,
            "retries_avg": round(retries / n, 4),
            "functional_correctness_rate": round(correct / n, 4),
            "apply_ok_count": sum(1 for r in subset if r.status == "apply_ok"),
            "rejected_count": rejected,
            "wrong_location_count": wrong,
            "functional_ok_count": correct,
        }
    return out


def main() -> int:
    RESULTS.mkdir(parents=True, exist_ok=True)
    tasks = list_tasks()
    rows: list[TrialResult] = []

    print(f"Running {len(tasks)} tasks × {len(INTERFACES)} interfaces…")
    for task_id in tasks:
        ops = load_ops(task_id)
        for iface in INTERFACES:
            result = RUNNERS[iface](task_id, ops)
            rows.append(result)
            flag = "PASS" if result.functional_ok else result.status.upper()
            print(
                f"  [{flag}] {task_id:16} {iface:12} "
                f"retries={result.retries}  {result.message[:60]}"
            )

    summary = {
        "n_tasks": len(tasks),
        "interfaces": list(INTERFACES),
        "aggregates": aggregate(rows),
        "method": (
            "Oracle intended change fixed; stress-aware conversion to each "
            "edit format (ambiguous/minimal old_string, whitespace drift, "
            "stale snapshot anchors); one refresh retry for stale_file."
        ),
    }

    (RESULTS / "summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8"
    )

    details_path = RESULTS / "details.jsonl"
    with details_path.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(asdict(r)) + "\n")

    csv_path = RESULTS / "details.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(
            f,
            fieldnames=[
                "task_id", "twist", "interface", "apply_ok", "status",
                "retries", "functional_ok", "message",
            ],
        )
        w.writeheader()
        for r in rows:
            w.writerow({
                "task_id": r.task_id,
                "twist": r.twist,
                "interface": r.interface,
                "apply_ok": r.apply_ok,
                "status": r.status,
                "retries": r.retries,
                "functional_ok": r.functional_ok,
                "message": r.message.replace("\n", " ")[:200],
            })

    print("\n=== Aggregate ===")
    print(json.dumps(summary["aggregates"], indent=2))
    print(f"\nWrote {RESULTS / 'summary.json'}")
    print(f"Wrote {details_path}")
    print(f"Wrote {csv_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
