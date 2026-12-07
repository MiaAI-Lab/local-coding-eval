#!/usr/bin/env python3
"""Print side-by-side Markdown comparison tables for all JSONL runs under results/."""
import json
from pathlib import Path

CORE6 = [
    "be_ledger_api",
    "be_dag_scheduler",
    "be_rbac_query",
    "fe_datagrid",
    "fe_optimistic_store",
    "ss_be_cron_parser",
]


def load_jsonl(p: Path) -> dict[str, dict]:
    out = {}
    for ln in p.read_text(encoding="utf-8").splitlines():
        if ln.strip():
            r = json.loads(ln)
            out[r["task_id"]] = r
    return out


def show_suite12(root: Path):
    files = sorted(root.glob("*.jsonl"))
    if not files:
        return
    print("## Suite 12 — Core 6 Matched Tasks\n")
    print("| Arm | Full Pass | Hidden Tests | Total Time | Comp. Tokens |")
    print("|---|---:|---:|---:|---:|")
    for f in files:
        rows = load_jsonl(f)
        matched = [rows[t] for t in CORE6 if t in rows]
        if not matched:
            continue
        full = sum(1 for r in matched if r.get("passed"))
        tp = sum(r.get("tests_passed", 0) for r in matched)
        tt = sum(r.get("tests_total", 0) or 6 for r in matched)
        wall_m = sum(r.get("wall_s", 0.0) for r in matched) / 60.0
        ctok = sum(r.get("completion_tokens", 0) for r in matched)
        ctok_s = f"{ctok:,}" if ctok else "—"
        print(f"| `{f.stem}` | {full}/{len(matched)} | {tp}/{tt} ({100*tp/max(1,tt):.1f}%) | {wall_m:.1f}m | {ctok_s} |")
    print()


def show_hard51(root: Path):
    files = sorted(root.glob("*.jsonl"))
    if not files:
        return
    print("## Official SWE-bench Pro V2 HARD-51 (8-Task Subset)\n")
    print("| Arm | Fresh-Sandbox Pass | Patched (>0B) | Sum Wall-Clock |")
    print("|---|---:|---:|---:|")
    for f in files:
        rows = list(load_jsonl(f).values())
        if not rows:
            continue
        passed = sum(1 for r in rows if r.get("passed"))
        patched = sum(1 for r in rows if (r.get("patch_bytes") or 0) > 0)
        wall_m = sum(r.get("wall_s", 0.0) for r in rows) / 60.0
        print(f"| `{f.stem}` | {passed}/{len(rows)} ({100*passed/len(rows):.1f}%) | {patched}/{len(rows)} | {wall_m:.1f}m |")
    print()


if __name__ == "__main__":
    base = Path(__file__).resolve().parent / "results"
    show_suite12(base / "suite12")
    show_hard51(base / "hard51_subset")
