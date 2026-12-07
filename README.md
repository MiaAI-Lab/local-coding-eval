# local-coding-eval

Reproducible, isolated, objectively graded **Backend + Frontend** coding evaluation suite for comparing local inference stacks (TensorFold, vLLM, SGLang, llama.cpp, proxies) against frontier cloud models (`agy` / OpenAI-compatible endpoints).

## What's Inside

1. **Suite 12 — Real Multi-File Agentic + Hard Single-Shot Tasks** (`harness.py`, `run_agy_arm.py`):
   - **3 Backend Agentic Repos** (`tasks_agentic_backend.py`, Python + `pytest`):
     - `be_ledger_api`: HTTP/SQLite double-entry ledger (concurrency/overdraft, idempotency, keyset pagination, reversals)
     - `be_dag_scheduler`: Async DAG workflow scheduler (cycle detection, diamond once, retry/backoff, subtree cancel, WAL)
     - `be_rbac_query`: Multi-tenant RBAC + query engine (deny-wins, segment wildcards, role cycles, HMAC/revocation, NULL SQL)
   - **3 Frontend Agentic Repos** (`tasks_agentic_frontend.py`, JS + Node 22 + JSDOM):
     - `fe_datagrid`: Interactive DataGrid (typed/null-last sort, non-destructive filter, undo/redo, shift-select, keyboard, RFC 4180 CSV)
     - `fe_optimistic_store`: Optimistic state store + bound form (out-of-order sync, rebase rollback, async validator ARIA)
     - `fe_command_palette`: Accessible command palette (fuzzy ranking, XSS-free highlights, AbortController race guard, ARIA/recents)
   - **6 Hard Single-Shot Modules** (`tasks_singleshot.py`, no caller tools):
     - Backend: `ss_be_cron_parser`, `ss_be_lsm_kv`, `ss_be_rate_limiter`
     - Frontend: `ss_fe_vdom_diff`, `ss_fe_reactive_signals`, `ss_fe_css_selector`
2. **Official SWE-bench Pro V2 `HARD-51` 8-Task Stratified Subset** (`run_hard51.py`):
   - Runs 8 stratified real-world GitHub repos (`ansible` ×2, `openlibrary`, `qutebrowser`, `flipt`, `navidrome`, `NodeBB`, `element-web`) and grades patches in pristine containers with Scale's official `/tests/test.sh` fresh-sandbox verifier.
3. **Saved Baselines** (`results/suite12/*.jsonl`, `results/hard51_subset/*.jsonl`, `RESULTS.md`):
   - Includes all measured runs for `Inkling-2-Mini` (stock vs `v6h` + proxy magic, `xhigh` vs `medium`), `Zero-Cool-Mini` (`v6h` + `Consensus v5.5` on RTX PRO 6000), and `Claude Sonnet 5.5 (High)`.

## Quick Start

### 1. Build the Isolated Grading Sandbox (Once)

```bash
docker build -t bench-runner:latest ./runner
python3 harness.py --self-check
```

### 2. Run Any OpenAI-Compatible Model on Suite 12 (or the 6-Task Core Subset)

```bash
python3 harness.py \
  --arm my_model_medium \
  --base-url http://127.0.0.1:8888/v1 \
  --api-key "$API_KEY" \
  --model my-model-id \
  --reasoning-effort medium \
  --tasks be_ledger_api,be_dag_scheduler,be_rbac_query,fe_datagrid,fe_optimistic_store,ss_be_cron_parser \
  --out results/suite12
```

### 3. Run Any `agy` Cloud Model on the Exact Same Tasks

```bash
python3 run_agy_arm.py \
  --arm sonnet55_high \
  --model claude-sonnet-5-5-high \
  --out results/suite12
```

### 4. Compare All Arms Side-by-Side

```bash
python3 compare.py
```

### 5. Run the 8-Task Official SWE-bench Pro V2 `HARD-51` Subset

Clone Scale's official `SWE-bench_Pro-os` (`https://github.com/scaleapi/SWE-bench_Pro-os.git`) and set `SWEBENCH_TASKS=/path/to/SWE-bench_Pro-os/v2/tasks`:

```bash
SWEBENCH_TASKS=/path/to/SWE-bench_Pro-os/v2/tasks python3 run_hard51.py \
  --arm my_model_hard8 \
  --runner openai \
  --model my-model-id \
  --base-url http://127.0.0.1:8888/v1 \
  --api-key "$API_KEY" \
  --effort max \
  --workers 2 \
  --out results/hard51_subset
```
