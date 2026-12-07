#!/usr/bin/env python3
"""Head-to-head SWE-bench Pro V2 HARD-51 runner & fresh-sandbox verifier (agy Sonnet 5.5 vs OpenAI/Inkling)."""
import argparse
import concurrent.futures
import json
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

from harness import chat_completion_stream

SWEBENCH_TASKS = Path(os.environ.get("SWEBENCH_TASKS", "/home/zurih/.gemini/antigravity-cli/brain/2e84e00b-d66e-4147-af0f-2091522e4808/scratch/SWE-bench_Pro-os/v2/tasks"))

HARD8_IDS = [
    "instance_ansible__ansible-40ade1f84b8bb10a63576b0ac320c13f57c87d34-v6382ea168a93d80a64aab1fbd8c4f02dc5ada5bf",
    "instance_ansible__ansible-d33bedc48fdd933b5abd65a77c081876298e2f07-v0f01c69f1e2528b935359cfe578530722bca2c59",
    "instance_internetarchive__openlibrary-0dc5b20fa186f9714f8a838178597e69f549d026-v2d9a6c849c60ed19fd0858ce9e40b7cc8e097e59",
    "instance_qutebrowser__qutebrowser-3e21c8214a998cb1058defd15aabb24617a76402-v5fc38aaf22415ab0b70567368332beee7955b367",
    "instance_flipt-io__flipt-2ca5dfb3513e4e786d2b037075617cccc286d5c3",
    "instance_navidrome__navidrome-69e0a266f48bae24a11312e9efbe495a337e4c84",
    "instance_NodeBB__NodeBB-8168c6c40707478f71b8af60300830fe554c778c-vf2cf3cbd463b7ad942381f1c6d077626485a1e9e",
    "instance_element-hq__element-web-5dfde12c1c1c0b6e48f17e3405468593e39d9492-vnan",
]

BASH_TOOL = [
    {
        "type": "function",
        "function": {
            "name": "bash",
            "description": "Execute a bash command inside the task repository container (/app or /testbed).",
            "parameters": {
                "type": "object",
                "properties": {"command": {"type": "string"}},
                "required": ["command"],
            },
        },
    }
]


def get_task_image(task_dir: Path) -> str:
    txt = (task_dir / "task.toml").read_text(encoding="utf-8")
    m = re.search(r'docker_image\s*=\s*"([^"]+)"', txt)
    assert m, f"No docker_image in {task_dir}/task.toml"
    return m.group(1)


def ensure_image(image: str):
    r = subprocess.run(["docker", "image", "inspect", image], capture_output=True)
    if r.returncode != 0:
        print(f"  [pull] {image}", flush=True)
        subprocess.run(["docker", "pull", "--platform", "linux/amd64", image], check=True)


def start_work_container(cname: str, image: str):
    subprocess.run(["docker", "rm", "-f", cname], capture_output=True)
    subprocess.run(
        ["docker", "run", "-d", "--name", cname, "--platform", "linux/amd64", "--network", "none",
         "--memory", "6g", image, "sleep", "infinity"],
        check=True, capture_output=True,
    )


def exec_in_container(cname: str, cmd: str, timeout: int = 120) -> tuple[int, str]:
    wrapped = f"cd /app 2>/dev/null || cd /testbed; {cmd}"
    try:
        p = subprocess.run(["docker", "exec", cname, "bash", "-lc", wrapped], capture_output=True, text=True, timeout=timeout)
        out = (p.stdout or "") + (("\n[stderr]\n" + p.stderr) if p.stderr else "")
        if len(out) > 10000:
            out = out[:5000] + "\n...[elided]...\n" + out[-5000:]
        return p.returncode, out
    except subprocess.TimeoutExpired:
        return 124, f"[TIMEOUT after {timeout}s]"


def export_patch(cname: str, patch_path: Path):
    # Stage untracked non-test files? Standard SWE-bench uses `git diff HEAD` (plus untracked? git add -N .)
    cmd = "cd /app 2>/dev/null || cd /testbed; git diff"
    p = subprocess.run(["docker", "exec", cname, "bash", "-lc", cmd], capture_output=True, text=True, timeout=60)
    patch_path.write_text(p.stdout or "", encoding="utf-8")


def fresh_sandbox_grade(task_dir: Path, image: str, patch_path: Path, logs_dir: Path) -> tuple[int, str]:
    """Apply patch in a PRISTINE container and run official /tests/test.sh."""
    verifier_dir = logs_dir / "verifier"
    if verifier_dir.exists():
        shutil.rmtree(verifier_dir)
    verifier_dir.mkdir(parents=True, exist_ok=True)
    if not patch_path.exists() or patch_path.stat().st_size == 0:
        (verifier_dir / "reward.txt").write_text("0\n", encoding="utf-8")
        return 0, "EMPTY PATCH"

    cname = f"grade_{int(time.time()*1000)}"
    try:
        cmd = [
            "docker", "run", "--rm", "--name", cname, "--platform", "linux/amd64",
            "--memory", "6g",
            "-v", f"{(task_dir / 'tests').resolve()}:/tests:ro",
            "-v", f"{patch_path.resolve()}:/tmp/model.patch:ro",
            "-v", f"{verifier_dir.resolve()}:/logs/verifier",
            image,
            "bash", "-lc",
            "cd /app 2>/dev/null || cd /testbed; "
            "(git apply --verbose /tmp/model.patch || git apply --3way /tmp/model.patch || patch --fuzz=3 -p1 -i /tmp/model.patch) && "
            "bash /tests/test.sh",
        ]
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=1200)
        out = (p.stdout or "") + "\n" + (p.stderr or "")
        reward_file = verifier_dir / "reward.txt"
        reward = 1 if (reward_file.exists() and reward_file.read_text().strip() == "1") else 0
        return reward, out
    except subprocess.TimeoutExpired:
        subprocess.run(["docker", "rm", "-f", cname], capture_output=True)
        return 0, "[VERIFIER TIMEOUT 1200s]"


def run_agy_on_container(cname: str, model: str, instruction: str, out_dir: Path, timeout: int = 900) -> tuple[int, float]:
    prompt = (
        f"You are solving a real SWE-bench Pro V2 issue inside a running Docker container named `{cname}`.\n"
        f"The repository is at `/app` (or `/testbed`) inside `{cname}`.\n"
        f"Run commands inside the container using: `docker exec {cname} bash -lc 'cd /app 2>/dev/null || cd /testbed; <cmd>'`.\n"
        f"Rules:\n"
        f"- Make all code edits inside `{cname}` (leaving them as unstaged `git diff` changes in the repo; do NOT `git commit`).\n"
        f"- Reproduce and run the relevant unit tests inside `{cname}` to verify your fix.\n"
        f"- Do NOT look outside `{cname}` for solutions.\n"
        f"- When done, verify `git diff` is clean and minimal, then summarize your fix.\n\n"
        f"## Issue Description\n\n{instruction}"
    )
    cmd = [
        "agy", "--model", model, "--mode", "auto",
        "--dangerously-skip-permissions", "--disable-slash-commands",
        "--output-format", "json", "-p", prompt,
    ]
    t0 = time.monotonic()
    try:
        p = subprocess.run(cmd, cwd=str(out_dir), capture_output=True, text=True, timeout=timeout)
        elapsed = round(time.monotonic() - t0, 2)
        (out_dir / "agy_raw.txt").write_text((p.stdout or "") + "\n" + (p.stderr or ""), encoding="utf-8")
        return p.returncode, elapsed
    except subprocess.TimeoutExpired:
        return 124, round(time.monotonic() - t0, 2)


def run_openai_on_container(cname: str, base_url: str, api_key: str, model: str, effort: str, instruction: str, out_dir: Path, max_turns: int = 80, max_tokens: int = 32768) -> dict:
    system = (
        "You are an expert software engineer solving a real repository issue inside `/app` (or `/testbed`). "
        "Use the `bash` tool to explore the codebase, reproduce the issue, edit files, and run tests. "
        "Leave your fix as unstaged `git diff` edits (do NOT commit). "
        "When your fix is verified and `git diff` is clean, reply with a brief summary and NO tool calls."
    )
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": instruction},
    ]
    turn_logs = []
    t0 = time.monotonic()
    total_pt = total_ct = total_cached = errors = 0
    for turn in range(1, max_turns + 1):
        payload = {
            "model": model,
            "messages": messages,
            "tools": BASH_TOOL,
            "temperature": 1.0,
            "top_p": 1.0,
            "max_tokens": max_tokens,
            "reasoning_effort": effort,
        }
        res = chat_completion_stream(base_url, api_key, payload, timeout=900)
        u = res.get("usage") or {}
        pt = u.get("prompt_tokens") or 0
        ct = u.get("completion_tokens") or 0
        cached = (u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
        total_pt += pt; total_ct += ct; total_cached += cached
        turn_logs.append({
            "turn": turn, "ok": res["ok"], "elapsed_s": res["elapsed_s"], "ttft_s": res["ttft_s"],
            "finish_reason": res["finish_reason"], "pt": pt, "ct": ct, "cached": cached,
            "tc": len(res["tool_calls"]), "error": res["error"],
        })
        if not res["ok"]:
            errors += 1
            if errors >= 3:
                break
            time.sleep(2)
            continue
        msg = {"role": "assistant", "content": res["content"] or ""}
        if res["tool_calls"]:
            msg["tool_calls"] = res["tool_calls"]
        messages.append(msg)
        if not res["tool_calls"]:
            break
        for tc in res["tool_calls"]:
            try:
                cmd = json.loads(tc["function"]["arguments"]).get("command", "")
            except Exception as e:
                rc, out = 2, f"Bad JSON args: {e}"
            else:
                rc, out = exec_in_container(cname, cmd, timeout=120)
            messages.append({"role": "tool", "tool_call_id": tc["id"], "content": json.dumps({"returncode": rc, "output": out})})

    (out_dir / "turns.json").write_text(json.dumps(turn_logs, indent=2), encoding="utf-8")
    return {
        "wall_s": round(time.monotonic() - t0, 2),
        "turns": len(turn_logs),
        "prompt_tokens": total_pt,
        "completion_tokens": total_ct,
        "cached_tokens": total_cached,
        "errors": errors,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--arm", required=True)
    ap.add_argument("--runner", choices=["agy", "openai"], required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--base-url", default="http://127.0.0.1:8892/v1")
    ap.add_argument("--api-key", default="bench-secret-key")
    ap.add_argument("--effort", default="max")
    ap.add_argument("--max-turns", type=int, default=80)
    ap.add_argument("--max-tokens", type=int, default=32768)
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--out", default="results_hard51")
    ap.add_argument("--limit", type=int, default=8)
    args = ap.parse_args()

    out_root = Path(args.out) / args.arm
    out_root.mkdir(parents=True, exist_ok=True)
    jsonl_path = Path(args.out) / f"{args.arm}.jsonl"
    write_lock = threading.Lock()

    done_ids = set()
    if jsonl_path.exists():
        for ln in jsonl_path.read_text().splitlines():
            if ln.strip():
                done_ids.add(json.loads(ln)["task_id"])

    tasks = [t for t in HARD8_IDS[: args.limit] if t not in done_ids]
    print(f"=== HARD-51 Subset ({len(tasks)} pending / {args.limit}) arm={args.arm} runner={args.runner} model={args.model} workers={args.workers} effort={args.effort} ===", flush=True)

    # Pre-pull images sequentially to avoid overlapping pull noise
    for tid in tasks:
        ensure_image(get_task_image(SWEBENCH_TASKS / tid))

    def _run_one(tid: str):
        task_dir = SWEBENCH_TASKS / tid
        image = get_task_image(task_dir)
        instruction = (task_dir / "instruction.md").read_text(encoding="utf-8")
        t_out = out_root / tid
        t_out.mkdir(parents=True, exist_ok=True)
        cname = f"swebench_{args.arm}_{tid.split('-')[1][:10]}"

        print(f"[{time.strftime('%H:%M:%S')}] START {args.arm} / {tid}", flush=True)
        start_work_container(cname, image)
        try:
            if args.runner == "agy":
                rc, wall_s = run_agy_on_container(cname, args.model, instruction, t_out, timeout=900)
                meta = {"wall_s": wall_s, "agy_rc": rc}
            else:
                meta = run_openai_on_container(cname, args.base_url, args.api_key, args.model, args.effort, instruction, t_out, max_turns=args.max_turns, max_tokens=args.max_tokens)
            patch_path = t_out / "model.patch"
            export_patch(cname, patch_path)
        finally:
            subprocess.run(["docker", "rm", "-f", cname], capture_output=True)

        patch_bytes = patch_path.stat().st_size if patch_path.exists() else 0
        print(f"[{time.strftime('%H:%M:%S')}] GRADE {args.arm} / {tid} (patch={patch_bytes}B)", flush=True)
        t_g = time.monotonic()
        reward, grade_out = fresh_sandbox_grade(task_dir, image, patch_path, t_out)
        grade_s = round(time.monotonic() - t_g, 2)
        (t_out / "grade_output.txt").write_text(grade_out[-50000:], encoding="utf-8")

        rec = {
            "arm": args.arm,
            "task_id": tid,
            "reward": reward,
            "passed": reward == 1,
            "patch_bytes": patch_bytes,
            "grade_s": grade_s,
            **meta,
        }
        (t_out / "result.json").write_text(json.dumps(rec, indent=2), encoding="utf-8")
        with write_lock:
            with open(jsonl_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec) + "\n")
        print(
            f"[{time.strftime('%H:%M:%S')}] END   {args.arm} / {tid[:48]:48s} => {'PASS' if reward else 'FAIL'} "
            f"wall={meta['wall_s']}s grade={grade_s}s patch={patch_bytes}B turns={meta.get('turns')}",
            flush=True,
        )

    if args.workers <= 1:
        for tid in tasks:
            _run_one(tid)
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
            futs = [ex.submit(_run_one, tid) for tid in tasks]
            for fut in concurrent.futures.as_completed(futs):
                fut.result()


if __name__ == "__main__":
    main()
