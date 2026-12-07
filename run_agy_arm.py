#!/usr/bin/env python3
"""Run the exact 6 matched tasks through `agy -p --model claude-sonnet-5-5-high` and grade with identical hidden tests."""
import argparse
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

from harness import ALL_TASKS, extract_code_block, parse_test_counts, run_in_sandbox


def run_agy_print(workdir: Path, model: str, prompt: str, timeout: int = 600) -> tuple[int, str, float]:
    cmd = [
        "agy",
        "--model", model,
        "--mode", "auto",
        "--dangerously-skip-permissions",
        "--disable-slash-commands",
        "--output-format", "json",
        "-p", prompt,
    ]
    t0 = time.monotonic()
    try:
        p = subprocess.run(cmd, cwd=str(workdir), capture_output=True, text=True, timeout=timeout)
        elapsed = round(time.monotonic() - t0, 2)
        return p.returncode, p.stdout or p.stderr or "", elapsed
    except subprocess.TimeoutExpired:
        return 124, "[TIMEOUT]", round(time.monotonic() - t0, 2)


def extract_agy_text(raw: str) -> str:
    raw = raw.strip()
    if not raw:
        return ""
    try:
        obj = json.loads(raw)
        if isinstance(obj, dict):
            for k in ("result", "response", "text", "content", "output", "message"):
                if isinstance(obj.get(k), str) and obj[k].strip():
                    return obj[k]
        return raw
    except Exception:
        # Maybe NDJSON or text
        lines = [ln for ln in raw.splitlines() if ln.strip()]
        for ln in reversed(lines):
            try:
                obj = json.loads(ln)
                if isinstance(obj, dict):
                    for k in ("result", "response", "text", "content", "output"):
                        if isinstance(obj.get(k), str) and obj[k].strip():
                            return obj[k]
            except Exception:
                pass
        return raw


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--arm", default="arm_f_sonnet55_high")
    ap.add_argument("--model", default="claude-sonnet-5-5-high")
    ap.add_argument("--out", default="results")
    ap.add_argument("--tasks", default="be_ledger_api,be_dag_scheduler,be_rbac_query,fe_datagrid,fe_optimistic_store,ss_be_cron_parser")
    args = ap.parse_args()

    out_root = Path(args.out) / args.arm
    out_root.mkdir(parents=True, exist_ok=True)
    jsonl_path = Path(args.out) / f"{args.arm}.jsonl"
    if jsonl_path.exists():
        jsonl_path.unlink()

    task_ids = [t.strip() for t in args.tasks.split(",") if t.strip()]
    print(f"=== Running arm={args.arm} model={args.model} tasks={len(task_ids)} ===", flush=True)

    for tid in task_ids:
        task = ALL_TASKS[tid]
        t_dir = out_root / tid
        workdir = t_dir / "work"
        if workdir.exists():
            shutil.rmtree(workdir)
        workdir.mkdir(parents=True, exist_ok=True)

        print(f"[{time.strftime('%H:%M:%S')}] START {args.arm} / {tid} ({task['domain']}/{task['kind']})", flush=True)
        if task["kind"] == "agentic":
            for rel, content in task["files"].items():
                fp = workdir / rel
                fp.parent.mkdir(parents=True, exist_ok=True)
                fp.write_text(content, encoding="utf-8")
            prompt = (
                f"You are working in `{workdir.resolve()}`. "
                f"To run tests if pytest/node aren't installed on host, you may run: "
                f"`docker run --rm --network none -e PYTHONPATH=/work -v {workdir.resolve()}:/work -w /work bench-runner:latest <cmd>`.\n\n"
                + task["prompt"]
            )
            rc, raw_out, wall_s = run_agy_print(workdir, args.model, prompt, timeout=600)
            (t_dir / "agy_raw.txt").write_text(raw_out, encoding="utf-8")
            ht = workdir / task["hidden_test_path"]
            ht.parent.mkdir(parents=True, exist_ok=True)
            ht.write_text(task["hidden_test_content"], encoding="utf-8")
            grade_rc, grade_out = run_in_sandbox(workdir, task["grade_cmd"], timeout=60)
            passed, total = parse_test_counts(grade_out, task["grade_cmd"])
        else:
            prompt = (
                "Do NOT create or edit any files on disk and do NOT run any shell commands. "
                "Just answer directly with the single code block requested below.\n\n"
                + task["prompt"]
            )
            rc, raw_out, wall_s = run_agy_print(workdir, args.model, prompt, timeout=600)
            (t_dir / "agy_raw.txt").write_text(raw_out, encoding="utf-8")
            text = extract_agy_text(raw_out)
            code = extract_code_block(text, task["lang"])
            (workdir / task["module_file"]).write_text(code, encoding="utf-8")
            (workdir / task["hidden_test_file"]).write_text(task["hidden_test_content"], encoding="utf-8")
            grade_rc, grade_out = run_in_sandbox(workdir, task["grade_cmd"], timeout=60)
            passed, total = parse_test_counts(grade_out, task["grade_cmd"])

        (t_dir / "grade_output.txt").write_text(grade_out, encoding="utf-8")
        res = {
            "arm": args.arm,
            "model": args.model,
            "task_id": tid,
            "domain": task["domain"],
            "kind": task["kind"],
            "passed": grade_rc == 0 and passed > 0,
            "tests_passed": passed,
            "tests_total": total,
            "grade_rc": grade_rc,
            "agy_rc": rc,
            "wall_s": wall_s,
        }
        (t_dir / "result.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
        with open(jsonl_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(res) + "\n")
        status_s = "PASS" if res["passed"] else "FAIL"
        print(
            f"[{time.strftime('%H:%M:%S')}] END   {args.arm} / {tid:22s} => {status_s} "
            f"({passed}/{total}) wall={wall_s}s agy_rc={rc}",
            flush=True,
        )


if __name__ == "__main__":
    main()
