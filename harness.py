#!/usr/bin/env python3
"""Unattended A/B Benchmark Harness for Real Backend & Frontend Tasks (Agentic + Single-Shot)."""
import argparse
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path

from tasks_agentic_backend import AGENTIC_BACKEND_TASKS
from tasks_agentic_frontend import AGENTIC_FRONTEND_TASKS
from tasks_singleshot import SINGLESHOT_TASKS

ALL_TASKS = {}
ALL_TASKS.update(AGENTIC_BACKEND_TASKS)
ALL_TASKS.update(AGENTIC_FRONTEND_TASKS)
ALL_TASKS.update(SINGLESHOT_TASKS)

BASH_TOOL = [
    {
        "type": "function",
        "function": {
            "name": "bash",
            "description": "Execute a bash command inside the project workspace (/work). State of files persists across calls; shell variables/cwd do not.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "Bash command to run in /work"}
                },
                "required": ["command"],
            },
        },
    }
]

AGENT_SYSTEM = (
    "You are a senior software engineer working in `/work`. "
    "Use the `bash` tool to inspect files, edit code, and run tests (`pytest` for Python, `node --test` for JS). "
    "Fix every requirement thoroughly and verify with tests. "
    "When all fixes and tests are complete, respond with a short summary and NO tool calls."
)


def run_in_sandbox(workdir: Path, cmd: str, timeout: int = 45) -> tuple[int, str]:
    docker_cmd = [
        "docker", "run", "--rm", "--network", "none",
        "--user", f"{os.getuid()}:{os.getgid()}",
        "--memory", "2g", "--cpus", "2",
        "-e", "HOME=/tmp",
        "-e", "PYTHONPATH=/work",
        "-e", "PYTHONDONTWRITEBYTECODE=1",
        "-v", f"{workdir.resolve()}:/work",
        "-w", "/work",
        "bench-runner:latest",
        "bash", "-lc", cmd,
    ]
    try:
        p = subprocess.run(docker_cmd, capture_output=True, text=True, timeout=timeout)
        out = (p.stdout or "") + (("\n[stderr]\n" + p.stderr) if p.stderr else "")
        if len(out) > 8000:
            out = out[:4000] + "\n...[truncated]...\n" + out[-4000:]
        return p.returncode, out
    except subprocess.TimeoutExpired:
        return 124, f"[TIMEOUT after {timeout}s]"


def chat_completion_stream(base_url: str, api_key: str, payload: dict, timeout: int = 900) -> dict:
    """Call /v1/chat/completions with stream=True and collect content, reasoning, tool_calls, usage, TTFT."""
    u = urllib.parse.urlparse(base_url.rstrip("/") + "/chat/completions")
    body = dict(payload)
    body["stream"] = True
    body["stream_options"] = {"include_usage": True}
    raw = json.dumps(body).encode("utf-8")

    conn_cls = http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection
    conn = conn_cls(u.hostname, u.port or (443 if u.scheme == "https" else 80), timeout=timeout)
    headers = {"Content-Type": "application/json", "Accept": "text/event-stream"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    t0 = time.monotonic()
    ttft = None
    content_parts = []
    reasoning_parts = []
    tool_calls_by_idx = {}
    finish_reason = None
    usage = {}
    http_status = 0
    error_text = None

    try:
        conn.request("POST", u.path + (f"?{u.query}" if u.query else ""), body=raw, headers=headers)
        resp = conn.getresponse()
        http_status = resp.status
        if http_status != 200:
            error_text = resp.read().decode("utf-8", errors="replace")[:2000]
            return {
                "ok": False, "status": http_status, "error": error_text,
                "elapsed_s": round(time.monotonic() - t0, 3), "ttft_s": None,
                "content": "", "reasoning": "", "tool_calls": [], "usage": {}, "finish_reason": "error",
            }

        buf = b""
        while True:
            chunk = resp.read1(4096) if hasattr(resp, "read1") else resp.read(4096)
            if not chunk:
                break
            buf += chunk
            while b"\n" in buf:
                line_b, buf = buf.split(b"\n", 1)
                line = line_b.decode("utf-8", errors="replace").strip()
                if not line or line.startswith(":"):
                    continue
                if not line.startswith("data:"):
                    continue
                data_s = line[5:].strip()
                if data_s == "[DONE]":
                    break
                try:
                    ev = json.loads(data_s)
                except Exception:
                    continue
                if ev.get("usage"):
                    usage = ev["usage"]
                choices = ev.get("choices") or []
                if not choices:
                    continue
                ch = choices[0]
                if ch.get("finish_reason"):
                    finish_reason = ch["finish_reason"]
                delta = ch.get("delta") or {}
                c = delta.get("content")
                r = delta.get("reasoning_content") or delta.get("reasoning")
                tcs = delta.get("tool_calls")
                if ttft is None and (c or r or tcs):
                    ttft = round(time.monotonic() - t0, 3)
                if c:
                    content_parts.append(c)
                if r:
                    reasoning_parts.append(r)
                if tcs:
                    for tc in tcs:
                        idx = tc.get("index", 0)
                        slot = tool_calls_by_idx.setdefault(idx, {
                            "id": tc.get("id") or f"call_{idx}",
                            "type": "function",
                            "function": {"name": "", "arguments": ""},
                        })
                        if tc.get("id"):
                            slot["id"] = tc["id"]
                        fn = tc.get("function") or {}
                        if fn.get("name"):
                            slot["function"]["name"] += fn["name"]
                        if fn.get("arguments"):
                            slot["function"]["arguments"] += fn["arguments"]
    except Exception as e:
        return {
            "ok": False, "status": http_status, "error": f"{type(e).__name__}: {e}",
            "elapsed_s": round(time.monotonic() - t0, 3), "ttft_s": ttft,
            "content": "".join(content_parts), "reasoning": "".join(reasoning_parts),
            "tool_calls": [], "usage": usage, "finish_reason": "exception",
        }
    finally:
        try:
            conn.close()
        except Exception:
            pass

    tcs_out = [tool_calls_by_idx[i] for i in sorted(tool_calls_by_idx.keys())]
    return {
        "ok": True,
        "status": 200,
        "error": None,
        "elapsed_s": round(time.monotonic() - t0, 3),
        "ttft_s": ttft if ttft is not None else round(time.monotonic() - t0, 3),
        "content": "".join(content_parts),
        "reasoning": "".join(reasoning_parts),
        "tool_calls": tcs_out,
        "usage": usage,
        "finish_reason": finish_reason,
    }


def parse_test_counts(output: str, cmd: str) -> tuple[int, int]:
    """Parse (passed, total) from pytest or node --test output."""
    if "pytest" in cmd:
        p = sum(int(x) for x in re.findall(r"(\d+)\s+passed", output))
        f = sum(int(x) for x in re.findall(r"(\d+)\s+failed", output))
        e = sum(int(x) for x in re.findall(r"(\d+)\s+error", output))
        return p, p + f + e
    # node --test TAP/spec summary
    m_pass = re.search(r"(?:#\s*pass|pass)\s+(\d+)", output)
    m_fail = re.search(r"(?:#\s*fail|fail)\s+(\d+)", output)
    m_tests = re.search(r"(?:#\s*tests|tests)\s+(\d+)", output)
    if m_pass and m_tests:
        return int(m_pass.group(1)), int(m_tests.group(1))
    if m_pass and m_fail:
        p, f = int(m_pass.group(1)), int(m_fail.group(1))
        return p, p + f
    return 0, 0


def run_agentic_task(task: dict, base_url: str, api_key: str, model: str, out_dir: Path, max_turns: int = 25, reasoning_effort: str = "xhigh") -> dict:
    workdir = out_dir / "work"
    if workdir.exists():
        shutil.rmtree(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    for rel, content in task["files"].items():
        fp = workdir / rel
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_text(content, encoding="utf-8")

    messages = [
        {"role": "system", "content": AGENT_SYSTEM},
        {"role": "user", "content": task["prompt"]},
    ]
    turn_logs = []
    t_start = time.monotonic()
    total_prompt_tok = 0
    total_comp_tok = 0
    total_cached_tok = 0
    errors = 0

    for turn in range(1, max_turns + 1):
        payload = {
            "model": model,
            "messages": messages,
            "tools": BASH_TOOL,
            "temperature": 1.0,
            "top_p": 1.0,
            "max_tokens": 16384,
            "reasoning_effort": reasoning_effort,
        }
        res = chat_completion_stream(base_url, api_key, payload, timeout=600)
        u = res.get("usage") or {}
        pt = u.get("prompt_tokens") or 0
        ct = u.get("completion_tokens") or 0
        cached = (u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
        total_prompt_tok += pt
        total_comp_tok += ct
        total_cached_tok += cached

        turn_logs.append({
            "turn": turn,
            "ok": res["ok"],
            "status": res["status"],
            "elapsed_s": res["elapsed_s"],
            "ttft_s": res["ttft_s"],
            "finish_reason": res["finish_reason"],
            "prompt_tokens": pt,
            "completion_tokens": ct,
            "cached_tokens": cached,
            "tool_calls_count": len(res["tool_calls"]),
            "error": res["error"],
        })

        if not res["ok"]:
            errors += 1
            if errors >= 3:
                break
            time.sleep(2)
            continue

        asst_msg = {"role": "assistant", "content": res["content"] or ""}
        if res["tool_calls"]:
            asst_msg["tool_calls"] = res["tool_calls"]
        messages.append(asst_msg)

        if not res["tool_calls"]:
            break

        for tc in res["tool_calls"]:
            args_raw = tc["function"]["arguments"]
            try:
                args = json.loads(args_raw)
                cmd = args.get("command", "")
            except Exception as e:
                cmd = ""
                rc, out = 2, f"Invalid tool JSON arguments: {e}"
            else:
                rc, out = run_in_sandbox(workdir, cmd, timeout=45)
            messages.append({
                "role": "tool",
                "tool_call_id": tc["id"],
                "content": json.dumps({"returncode": rc, "output": out}),
            })

    wall_s = round(time.monotonic() - t_start, 2)

    # Inject hidden grading tests and grade
    ht = workdir / task["hidden_test_path"]
    ht.parent.mkdir(parents=True, exist_ok=True)
    ht.write_text(task["hidden_test_content"], encoding="utf-8")
    grade_rc, grade_out = run_in_sandbox(workdir, task["grade_cmd"], timeout=60)
    passed, total = parse_test_counts(grade_out, task["grade_cmd"])

    ttfts = [t["ttft_s"] for t in turn_logs if t["ok"] and t["ttft_s"] is not None]
    ttfts_sorted = sorted(ttfts)
    med_ttft = ttfts_sorted[len(ttfts_sorted) // 2] if ttfts_sorted else None

    result = {
        "task_id": task["id"],
        "domain": task["domain"],
        "kind": "agentic",
        "passed": grade_rc == 0 and passed > 0,
        "tests_passed": passed,
        "tests_total": total,
        "grade_rc": grade_rc,
        "wall_s": wall_s,
        "turns": len(turn_logs),
        "med_ttft_s": med_ttft,
        "prompt_tokens": total_prompt_tok,
        "completion_tokens": total_comp_tok,
        "cached_tokens": total_cached_tok,
        "errors": errors,
    }
    (out_dir / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    (out_dir / "turns.json").write_text(json.dumps(turn_logs, indent=2), encoding="utf-8")
    (out_dir / "grade_output.txt").write_text(grade_out, encoding="utf-8")
    return result


def extract_code_block(text: str, lang: str) -> str:
    pats = [r"```(?:python|py)\s*\n(.*?)```", r"```(?:javascript|js)\s*\n(.*?)```", r"```\w*\s*\n(.*?)```"]
    if lang == "js":
        pats = [pats[1], pats[2], pats[0]]
    for pat in pats:
        ms = re.findall(pat, text, re.S | re.I)
        if ms:
            return max(ms, key=len)
    return text


def run_singleshot_task(task: dict, base_url: str, api_key: str, model: str, out_dir: Path, reasoning_effort: str = "xhigh") -> dict:
    workdir = out_dir / "work"
    if workdir.exists():
        shutil.rmtree(workdir)
    workdir.mkdir(parents=True, exist_ok=True)

    payload = {
        "model": model,
        "messages": [{"role": "user", "content": task["prompt"]}],
        "temperature": 1.0,
        "top_p": 1.0,
        "max_tokens": 32768,
        "reasoning_effort": reasoning_effort,
    }
    res = chat_completion_stream(base_url, api_key, payload, timeout=1200)
    code = extract_code_block(res["content"] or "", task["lang"])
    (workdir / task["module_file"]).write_text(code, encoding="utf-8")
    (workdir / task["hidden_test_file"]).write_text(task["hidden_test_content"], encoding="utf-8")

    grade_rc, grade_out = run_in_sandbox(workdir, task["grade_cmd"], timeout=60)
    passed, total = parse_test_counts(grade_out, task["grade_cmd"])
    u = res.get("usage") or {}

    result = {
        "task_id": task["id"],
        "domain": task["domain"],
        "kind": "singleshot",
        "passed": grade_rc == 0 and passed > 0,
        "tests_passed": passed,
        "tests_total": total,
        "grade_rc": grade_rc,
        "wall_s": res["elapsed_s"],
        "turns": 1,
        "med_ttft_s": res["ttft_s"],
        "prompt_tokens": u.get("prompt_tokens") or 0,
        "completion_tokens": u.get("completion_tokens") or 0,
        "cached_tokens": (u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0,
        "errors": 0 if res["ok"] else 1,
        "finish_reason": res["finish_reason"],
    }
    (out_dir / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    (out_dir / "response.txt").write_text(res["content"] or "", encoding="utf-8")
    (out_dir / "grade_output.txt").write_text(grade_out, encoding="utf-8")
    return result


def self_check():
    """Verify starter repos pass smoke tests and fail hidden tests."""
    tmp = Path("/tmp/bench_selfcheck")
    if tmp.exists():
        shutil.rmtree(tmp)
    for tid, task in ALL_TASKS.items():
        if task["kind"] != "agentic":
            continue
        d = tmp / tid
        d.mkdir(parents=True, exist_ok=True)
        for rel, content in task["files"].items():
            fp = d / rel
            fp.parent.mkdir(parents=True, exist_ok=True)
            fp.write_text(content, encoding="utf-8")
        smoke_cmd = "pytest -q tests/test_smoke.py" if task["domain"] == "backend" else "node --test tests/smoke.test.js"
        rc_s, out_s = run_in_sandbox(d, smoke_cmd)
        assert rc_s == 0, f"{tid} smoke FAILED:\n{out_s}"
        ht = d / task["hidden_test_path"]
        ht.write_text(task["hidden_test_content"], encoding="utf-8")
        rc_h, out_h = run_in_sandbox(d, task["grade_cmd"])
        assert rc_h != 0, f"{tid} hidden tests unexpectedly PASSED on buggy starter!"
        p, tot = parse_test_counts(out_h, task["grade_cmd"])
        print(f"SELF-CHECK OK: {tid:22s} smoke=PASS  buggy_hidden={p}/{tot}", flush=True)
    shutil.rmtree(tmp)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--self-check", action="store_true")
    ap.add_argument("--arm", default="arm")
    ap.add_argument("--base-url", default="http://127.0.0.1:8891/v1")
    ap.add_argument("--api-key", default="")
    ap.add_argument("--model", default="Inkling-2-Mini")
    ap.add_argument("--out", default="results")
    ap.add_argument("--tasks", default="", help="Comma-separated subset of task IDs")
    ap.add_argument("--max-turns", type=int, default=25)
    ap.add_argument("--reasoning-effort", default="xhigh")
    args = ap.parse_args()

    if args.self_check:
        self_check()
        return

    out_root = Path(args.out) / args.arm
    out_root.mkdir(parents=True, exist_ok=True)
    jsonl_path = Path(args.out) / f"{args.arm}.jsonl"

    task_ids = [t.strip() for t in args.tasks.split(",") if t.strip()] if args.tasks else list(ALL_TASKS.keys())
    print(f"=== Running arm={args.arm} model={args.model} url={args.base_url} tasks={len(task_ids)} ===", flush=True)

    for tid in task_ids:
        task = ALL_TASKS[tid]
        t_dir = out_root / tid
        t_dir.mkdir(parents=True, exist_ok=True)
        print(f"[{time.strftime('%H:%M:%S')}] START {args.arm} / {tid} ({task['domain']}/{task['kind']})", flush=True)
        if task["kind"] == "agentic":
            r = run_agentic_task(task, args.base_url, args.api_key, args.model, t_dir, max_turns=args.max_turns, reasoning_effort=args.reasoning_effort)
        else:
            r = run_singleshot_task(task, args.base_url, args.api_key, args.model, t_dir, reasoning_effort=args.reasoning_effort)
        r["arm"] = args.arm
        with open(jsonl_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(r) + "\n")
        status_s = "PASS" if r["passed"] else "FAIL"
        print(
            f"[{time.strftime('%H:%M:%S')}] END   {args.arm} / {tid:22s} => {status_s} "
            f"({r['tests_passed']}/{r['tests_total']}) wall={r['wall_s']}s ttft={r['med_ttft_s']}s "
            f"turns={r['turns']} comp_tok={r['completion_tokens']}",
            flush=True,
        )


if __name__ == "__main__":
    main()
