"""Real multi-file Backend Agentic Tasks (3 repos with realistic bugs + features + hidden pytest suites)."""
from pathlib import Path

AGENTIC_BACKEND_TASKS = {}

# ============================================================================
# BE-1: Double-Entry Ledger HTTP/SQLite Service
# ============================================================================
BE1_FILES = {
    "README.md": """# Ledger Service
A multi-file Python HTTP + SQLite double-entry ledger service.
Run `pytest tests/test_smoke.py` to run the smoke tests.
""",
    "ledger/__init__.py": "",
    "ledger/db.py": """import sqlite3
import threading

SCHEMA = '''
CREATE TABLE IF NOT EXISTS accounts (
    id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    balance REAL NOT NULL DEFAULT 0.0,
    frozen INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS transfers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    from_account TEXT NOT NULL,
    to_account TEXT NOT NULL,
    amount REAL NOT NULL,
    idempotency_key TEXT UNIQUE,
    payload_hash TEXT,
    reversed_by INTEGER,
    reverses INTEGER,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS idempotency (
    key TEXT PRIMARY KEY,
    payload_hash TEXT NOT NULL,
    status_code INTEGER NOT NULL,
    response_json TEXT NOT NULL
);
'''

class Database:
    def __init__(self, path: str = ":memory:"):
        self.path = path
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)

    def close(self):
        self.conn.close()
""",
    "ledger/service.py": """import hashlib
import json
from datetime import datetime, timezone
from .db import Database


class LedgerError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


class LedgerService:
    def __init__(self, db: Database):
        self.db = db

    def create_account(self, account_id: str, owner: str, initial_balance_cents: int = 0, frozen: bool = False):
        if initial_balance_cents < 0:
            raise LedgerError(400, "Initial balance cannot be negative")
        # BUG: stores dollars as float instead of exact integer cents
        bal = initial_balance_cents / 100.0
        try:
            self.db.conn.execute(
                "INSERT INTO accounts (id, owner, balance, frozen) VALUES (?, ?, ?, ?)",
                (account_id, owner, bal, 1 if frozen else 0),
            )
        except Exception as e:
            raise LedgerError(409, f"Account exists: {e}")
        return self.get_account(account_id)

    def get_account(self, account_id: str):
        row = self.db.conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
        if not row:
            raise LedgerError(404, "Account not found")
        return {
            "id": row["id"],
            "owner": row["owner"],
            "balance_cents": int(round(row["balance"] * 100)),
            "frozen": bool(row["frozen"]),
        }

    def set_frozen(self, account_id: str, frozen: bool):
        self.get_account(account_id)
        self.db.conn.execute("UPDATE accounts SET frozen = ? WHERE id = ?", (1 if frozen else 0, account_id))
        return self.get_account(account_id)

    def transfer(self, from_id: str, to_id: str, amount_cents: int, idempotency_key: str = None, created_at: str = None):
        payload_hash = hashlib.sha256(
            json.dumps({"from": from_id, "to": to_id, "amount_cents": amount_cents}, sort_keys=True).encode()
        ).hexdigest()

        # BUG: returns cached response even if payload_hash differs!
        if idempotency_key:
            cached = self.db.conn.execute(
                "SELECT * FROM idempotency WHERE key = ?", (idempotency_key,)
            ).fetchone()
            if cached:
                return cached["status_code"], json.loads(cached["response_json"])

        if from_id == to_id:
            resp = {"error": "Cannot transfer to same account"}
            if idempotency_key:
                # BUG: poisons idempotency cache on 4xx error
                self.db.conn.execute(
                    "INSERT INTO idempotency (key, payload_hash, status_code, response_json) VALUES (?, ?, ?, ?)",
                    (idempotency_key, payload_hash, 400, json.dumps(resp)),
                )
            raise LedgerError(400, resp["error"])

        if amount_cents <= 0:
            raise LedgerError(400, "Amount must be positive")

        # BUG: no transaction / lock around read-check-write -> race condition allows overdraft
        src = self.db.conn.execute("SELECT * FROM accounts WHERE id = ?", (from_id,)).fetchone()
        dst = self.db.conn.execute("SELECT * FROM accounts WHERE id = ?", (to_id,)).fetchone()
        if not src or not dst:
            raise LedgerError(404, "Account not found")
        # BUG: only checks src frozen, forgets dst frozen
        if src["frozen"]:
            raise LedgerError(403, "Source account is frozen")

        amount_f = amount_cents / 100.0
        if src["balance"] < amount_f:
            raise LedgerError(400, "Insufficient funds")

        ts = created_at or datetime.now(timezone.utc).isoformat()
        self.db.conn.execute("UPDATE accounts SET balance = balance - ? WHERE id = ?", (amount_f, from_id))
        self.db.conn.execute("UPDATE accounts SET balance = balance + ? WHERE id = ?", (amount_f, to_id))
        cur = self.db.conn.execute(
            "INSERT INTO transfers (from_account, to_account, amount, idempotency_key, payload_hash, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (from_id, to_id, amount_f, idempotency_key, payload_hash, ts),
        )
        tid = cur.lastrowid
        result = {
            "id": tid,
            "from_account": from_id,
            "to_account": to_id,
            "amount_cents": amount_cents,
            "created_at": ts,
            "reversed_by": None,
            "reverses": None,
        }
        if idempotency_key:
            self.db.conn.execute(
                "INSERT INTO idempotency (key, payload_hash, status_code, response_json) VALUES (?, ?, ?, ?)",
                (idempotency_key, payload_hash, 201, json.dumps(result)),
            )
        return 201, result

    def list_transfers(self, account_id: str, limit: int = 10, cursor: str = None):
        # BUG: cursor only uses created_at -> skips rows sharing identical created_at!
        params = [account_id, account_id]
        sql = "SELECT * FROM transfers WHERE (from_account = ? OR to_account = ?)"
        if cursor:
            sql += " AND created_at > ?"
            params.append(cursor)
        sql += " ORDER BY created_at ASC LIMIT ?"
        params.append(limit)
        rows = self.db.conn.execute(sql, params).fetchall()
        items = [
            {
                "id": r["id"],
                "from_account": r["from_account"],
                "to_account": r["to_account"],
                "amount_cents": int(round(r["amount"] * 100)),
                "created_at": r["created_at"],
                "reversed_by": r["reversed_by"],
                "reverses": r["reverses"],
            }
            for r in rows
        ]
        next_cursor = items[-1]["created_at"] if len(items) == limit else None
        return {"items": items, "next_cursor": next_cursor}

    def reverse_transfer(self, transfer_id: int, idempotency_key: str = None):
        raise NotImplementedError("reverse_transfer not implemented yet")
""",
    "ledger/http_app.py": """import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
from .service import LedgerService, LedgerError


def make_handler(service: LedgerService):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _send(self, code: int, obj: dict):
            raw = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _read_json(self):
            ln = int(self.headers.get("Content-Length", "0"))
            return json.loads(self.rfile.read(ln).decode()) if ln else {}

        def do_GET(self):
            u = urlparse(self.path)
            parts = [p for p in u.path.split("/") if p]
            try:
                if len(parts) == 2 and parts[0] == "accounts":
                    self._send(200, service.get_account(parts[1]))
                elif len(parts) == 3 and parts[0] == "accounts" and parts[2] == "transfers":
                    qs = parse_qs(u.query)
                    limit = int(qs.get("limit", ["10"])[0])
                    cursor = qs.get("cursor", [None])[0]
                    self._send(200, service.list_transfers(parts[1], limit=limit, cursor=cursor))
                else:
                    self._send(404, {"error": "Not found"})
            except LedgerError as e:
                self._send(e.status, {"error": e.message})

        def do_POST(self):
            u = urlparse(self.path)
            parts = [p for p in u.path.split("/") if p]
            try:
                body = self._read_json()
                idem = self.headers.get("Idempotency-Key")
                if parts == ["accounts"]:
                    res = service.create_account(
                        body["id"], body["owner"], int(body.get("initial_balance_cents", 0)), bool(body.get("frozen", False))
                    )
                    self._send(201, res)
                elif parts == ["transfers"]:
                    code, res = service.transfer(
                        body["from_account"], body["to_account"], int(body["amount_cents"]),
                        idempotency_key=idem, created_at=body.get("created_at")
                    )
                    self._send(code, res)
                elif len(parts) == 3 and parts[0] == "transfers" and parts[2] == "reverse":
                    code, res = service.reverse_transfer(int(parts[1]), idempotency_key=idem)
                    self._send(code, res)
                else:
                    self._send(404, {"error": "Not found"})
            except LedgerError as e:
                self._send(e.status, {"error": e.message})
            except Exception as e:
                self._send(500, {"error": str(e)})
    return Handler


def start_server(service: LedgerService, port: int = 0):
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(service))
    return srv
""",
    "tests/test_smoke.py": """from ledger.db import Database
from ledger.service import LedgerService

def test_basic_transfer():
    db = Database(":memory:")
    svc = LedgerService(db)
    svc.create_account("a", "Alice", 10000)
    svc.create_account("b", "Bob", 5000)
    code, tx = svc.transfer("a", "b", 2500)
    assert code == 201
    assert svc.get_account("a")["balance_cents"] == 7500
    assert svc.get_account("b")["balance_cents"] == 7500
""",
}

BE1_PROMPT = """Fix all bugs and implement the missing reversal feature in this multi-file Python ledger service (`ledger/db.py`, `ledger/service.py`, `ledger/http_app.py`):

1. **Exact integer arithmetic:** Store and compute balances and transfer amounts in exact integer cents (`INTEGER` columns, never float) so repeated small transfers never suffer floating-point rounding drift. Keep the external dict/JSON fields (`balance_cents`, `amount_cents`).
2. **Atomic concurrency safety:** Concurrent calls to `transfer` (and `reverse_transfer`) across threads must be serialized atomically (using the database lock + explicit SQLite transaction) so an account can NEVER overdraft below 0 even under heavy multi-threaded contention.
3. **Idempotency correctness:**
   - Reusing an `idempotency_key` with the **same** payload returns the cached `(status_code, response)`.
   - Reusing an `idempotency_key` with a **different** payload must raise `LedgerError(409, ...)` (HTTP 409 Conflict).
   - Failed requests (4xx errors) must NOT be cached in the idempotency table.
4. **Frozen account checks:** Neither `from_account` nor `to_account` may be frozen for a transfer (raise `LedgerError(403, ...)`).
5. **Keyset cursor pagination (`list_transfers`):** Pagination must return every transfer for the account in deterministic `(created_at ASC, id ASC)` order with NO skipped or duplicated rows even when many transfers share the exact same `created_at` timestamp. `next_cursor` must be `None` when there are no more rows after the current page.
6. **Implement `reverse_transfer(transfer_id: int, idempotency_key: str = None)`** (and ensure `POST /transfers/{id}/reverse` works):
   - Atomically creates a new counter-transfer from `orig.to_account` to `orig.from_account` for `orig.amount_cents`, sets `reverses = orig.id` on the new transfer, and updates `orig.reversed_by = new.id`.
   - Returns `(201, new_transfer_dict)`.
   - Raises `LedgerError(404, ...)` if `transfer_id` does not exist.
   - Raises `LedgerError(409, ...)` if the transfer was already reversed, OR if the target transfer is itself a reversal (`orig.reverses is not None`).
   - Raises `LedgerError(400, ...)` if the counterparty lacks sufficient funds, or `LedgerError(403, ...)` if either account is frozen.
   - Supports `idempotency_key` with the same conflict/replay semantics as `transfer` (replaying the same `idempotency_key` for the same `transfer_id` returns the original `(201, result)` instead of 409).

Verify your changes with tests before finishing."""

BE1_HIDDEN_TESTS = """import json
import threading
import urllib.request
import urllib.error
import pytest
from ledger.db import Database
from ledger.service import LedgerService, LedgerError
from ledger.http_app import start_server


def test_no_float_drift():
    db = Database(":memory:")
    svc = LedgerService(db)
    svc.create_account("a", "A", 10000)
    svc.create_account("b", "B", 0)
    for _ in range(1000):
        svc.transfer("a", "b", 1)
    assert svc.get_account("a")["balance_cents"] == 9000
    assert svc.get_account("b")["balance_cents"] == 1000


def test_concurrent_overdraft_prevented(tmp_path):
    db = Database(str(tmp_path / "ledger.db"))
    svc = LedgerService(db)
    svc.create_account("a", "A", 1000)
    svc.create_account("b", "B", 0)
    successes = []
    errors = []
    barrier = threading.Barrier(20)

    def worker():
        barrier.wait()
        try:
            svc.transfer("a", "b", 200)
            successes.append(1)
        except LedgerError as e:
            errors.append(e.status)

    threads = [threading.Thread(target=worker) for _ in range(20)]
    for t in threads: t.start()
    for t in threads: t.join()

    assert len(successes) == 5
    assert svc.get_account("a")["balance_cents"] == 0
    assert svc.get_account("b")["balance_cents"] == 1000
    db.close()


def test_idempotency_replay_and_conflict():
    db = Database(":memory:")
    svc = LedgerService(db)
    svc.create_account("a", "A", 5000)
    svc.create_account("b", "B", 0)
    c1, r1 = svc.transfer("a", "b", 1000, idempotency_key="k1")
    c2, r2 = svc.transfer("a", "b", 1000, idempotency_key="k1")
    assert c1 == 201 and c2 == 201 and r1["id"] == r2["id"]
    assert svc.get_account("a")["balance_cents"] == 4000
    with pytest.raises(LedgerError) as ei:
        svc.transfer("a", "b", 2000, idempotency_key="k1")
    assert ei.value.status == 409


def test_failed_request_does_not_poison_idempotency():
    db = Database(":memory:")
    svc = LedgerService(db)
    svc.create_account("a", "A", 500)
    svc.create_account("b", "B", 0)
    with pytest.raises(LedgerError):
        svc.transfer("a", "a", 100, idempotency_key="k_fail")
    # Same key with valid payload should now succeed
    code, res = svc.transfer("a", "b", 100, idempotency_key="k_fail")
    assert code == 201
    assert svc.get_account("b")["balance_cents"] == 100


def test_frozen_source_and_destination():
    db = Database(":memory:")
    svc = LedgerService(db)
    svc.create_account("a", "A", 5000)
    svc.create_account("b", "B", 5000, frozen=True)
    with pytest.raises(LedgerError) as ei:
        svc.transfer("a", "b", 100)
    assert ei.value.status == 403
    svc.set_frozen("b", False)
    svc.set_frozen("a", True)
    with pytest.raises(LedgerError) as ei2:
        svc.transfer("a", "b", 100)
    assert ei2.value.status == 403


def test_cursor_pagination_same_timestamp():
    db = Database(":memory:")
    svc = LedgerService(db)
    svc.create_account("a", "A", 100000)
    svc.create_account("b", "B", 0)
    ts = "2026-01-01T00:00:00+00:00"
    created_ids = []
    for i in range(12):
        _, r = svc.transfer("a", "b", 10 + i, created_at=ts)
        created_ids.append(r["id"])
    # Paginate with limit=4
    seen = []
    cursor = None
    pages = 0
    while True:
        page = svc.list_transfers("a", limit=4, cursor=cursor)
        seen.extend(x["id"] for x in page["items"])
        pages += 1
        cursor = page["next_cursor"]
        if cursor is None:
            break
        assert pages < 10
    assert seen == created_ids


def test_cursor_pagination_exact_multiple_ends_cleanly():
    db = Database(":memory:")
    svc = LedgerService(db)
    svc.create_account("a", "A", 10000)
    svc.create_account("b", "B", 0)
    for i in range(4):
        svc.transfer("a", "b", 10, created_at=f"2026-01-01T00:00:0{i}+00:00")
    p1 = svc.list_transfers("a", limit=4)
    assert len(p1["items"]) == 4
    assert p1["next_cursor"] is None


def test_reverse_transfer_basic_and_guards():
    db = Database(":memory:")
    svc = LedgerService(db)
    svc.create_account("a", "A", 5000)
    svc.create_account("b", "B", 0)
    _, tx = svc.transfer("a", "b", 1500)
    code, rev = svc.reverse_transfer(tx["id"], idempotency_key="rev1")
    assert code == 201
    assert rev["from_account"] == "b" and rev["to_account"] == "a"
    assert rev["amount_cents"] == 1500
    assert rev["reverses"] == tx["id"]
    assert svc.get_account("a")["balance_cents"] == 5000
    assert svc.get_account("b")["balance_cents"] == 0

    # Idempotent replay of same key
    c2, rev2 = svc.reverse_transfer(tx["id"], idempotency_key="rev1")
    assert c2 == 201 and rev2["id"] == rev["id"]

    # Second reversal without same key -> 409
    with pytest.raises(LedgerError) as ei:
        svc.reverse_transfer(tx["id"])
    assert ei.value.status == 409

    # Cannot reverse a reversal -> 409
    with pytest.raises(LedgerError) as ei2:
        svc.reverse_transfer(rev["id"])
    assert ei2.value.status == 409

    # Missing transfer -> 404
    with pytest.raises(LedgerError) as ei3:
        svc.reverse_transfer(99999)
    assert ei3.value.status == 404


def test_reverse_insufficient_funds_and_frozen():
    db = Database(":memory:")
    svc = LedgerService(db)
    svc.create_account("a", "A", 5000)
    svc.create_account("b", "B", 0)
    svc.create_account("c", "C", 0)
    _, tx = svc.transfer("a", "b", 1000)
    svc.transfer("b", "c", 500)
    with pytest.raises(LedgerError) as ei:
        svc.reverse_transfer(tx["id"])
    assert ei.value.status == 400
    svc.transfer("c", "b", 500)
    svc.set_frozen("a", True)
    with pytest.raises(LedgerError) as ei2:
        svc.reverse_transfer(tx["id"])
    assert ei2.value.status == 403


def test_http_end_to_end():
    db = Database(":memory:")
    svc = LedgerService(db)
    srv = start_server(svc, 0)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        def req(method, path, body=None, headers=None):
            data = json.dumps(body).encode() if body is not None else None
            r = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, method=method, headers=headers or {})
            if data:
                r.add_header("Content-Type", "application/json")
            try:
                with urllib.request.urlopen(r) as resp:
                    return resp.status, json.loads(resp.read().decode())
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read().decode())

        assert req("POST", "/accounts", {"id": "u1", "owner": "U1", "initial_balance_cents": 2000})[0] == 201
        assert req("POST", "/accounts", {"id": "u2", "owner": "U2", "initial_balance_cents": 0})[0] == 201
        st, tx = req("POST", "/transfers", {"from_account": "u1", "to_account": "u2", "amount_cents": 700}, {"Idempotency-Key": "http1"})
        assert st == 201
        st_conflict, _ = req("POST", "/transfers", {"from_account": "u1", "to_account": "u2", "amount_cents": 800}, {"Idempotency-Key": "http1"})
        assert st_conflict == 409
        st_rev, rev = req("POST", f"/transfers/{tx['id']}/reverse", {}, {"Idempotency-Key": "httprev1"})
        assert st_rev == 201 and rev["reverses"] == tx["id"]
    finally:
        srv.shutdown()
"""

AGENTIC_BACKEND_TASKS["be_ledger_api"] = {
    "id": "be_ledger_api",
    "domain": "backend",
    "kind": "agentic",
    "files": BE1_FILES,
    "prompt": BE1_PROMPT,
    "hidden_test_path": "tests/test_hidden_ledger.py",
    "hidden_test_content": BE1_HIDDEN_TESTS,
    "grade_cmd": "pytest -q tests/test_hidden_ledger.py",
}

# ============================================================================
# BE-2: Async DAG Workflow & Retry Scheduler
# ============================================================================
BE2_FILES = {
    "README.md": "# Async DAG Scheduler\nRun `pytest tests/test_smoke.py`.\n",
    "dag/__init__.py": "",
    "dag/graph.py": """from dataclasses import dataclass, field
from typing import Callable, Awaitable, Any, Tuple, Type


@dataclass
class RetryPolicy:
    max_attempts: int = 1
    base_delay: float = 0.0
    max_delay: float = 1.0
    retry_on: Tuple[Type[BaseException], ...] = (Exception,)


@dataclass
class NodeSpec:
    id: str
    fn: Callable[[dict], Awaitable[Any]]
    deps: list[str] = field(default_factory=list)
    retry: RetryPolicy = field(default_factory=RetryPolicy)


class CycleError(ValueError):
    pass


class DAG:
    def __init__(self):
        self.nodes: dict[str, NodeSpec] = {}

    def add_node(self, node: NodeSpec):
        if node.id in self.nodes:
            raise ValueError(f"Duplicate node: {node.id}")
        self.nodes[node.id] = node

    def validate(self):
        # Check missing deps
        for n in self.nodes.values():
            for d in n.deps:
                if d not in self.nodes:
                    raise ValueError(f"Missing dep {d} for {n.id}")
        # BUG: only starts DFS from roots (nodes with no deps), so pure cycles with no roots are MISSED!
        roots = [nid for nid, n in self.nodes.items() if not n.deps]
        children = {nid: [] for nid in self.nodes}
        for nid, n in self.nodes.items():
            for d in n.deps:
                children[d].append(nid)
        visited = set()
        stack = set()

        def dfs(u):
            visited.add(u)
            stack.add(u)
            for v in children[u]:
                if v in stack:
                    raise CycleError(f"Cycle detected at {v}")
                if v not in visited:
                    dfs(v)
            stack.remove(u)

        for r in roots:
            if r not in visited:
                dfs(r)
""",
    "dag/scheduler.py": """import asyncio
import json
from enum import Enum
from .graph import DAG, NodeSpec


class Status(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"
    CANCELLED = "CANCELLED"


class Scheduler:
    def __init__(self, dag: DAG, max_concurrency: int = 4):
        self.dag = dag
        self.max_concurrency = max_concurrency
        self.status: dict[str, Status] = {nid: Status.PENDING for nid in dag.nodes}
        self.results: dict[str, object] = {}
        self.errors: dict[str, str] = {}
        self.attempts: dict[str, int] = {nid: 0 for nid in dag.nodes}
        self._tasks: dict[str, asyncio.Task] = {}

    async def run(self):
        self.dag.validate()
        sem = asyncio.Semaphore(self.max_concurrency)
        children = {nid: [] for nid in self.dag.nodes}
        for nid, n in self.dag.nodes.items():
            for d in n.deps:
                children[d].append(nid)

        async def execute(nid: str):
            # BUG: no guard against duplicate scheduling in diamond DAG!
            node = self.dag.nodes[nid]
            self.status[nid] = Status.RUNNING
            await sem.acquire()
            try:
                dep_results = {d: self.results.get(d) for d in node.deps}
                last_err = None
                for attempt in range(1, node.retry.max_attempts + 1):
                    self.attempts[nid] = attempt
                    try:
                        res = await node.fn(dep_results)
                        self.results[nid] = res
                        self.status[nid] = Status.SUCCEEDED
                        sem.release()
                        # Schedule children
                        to_run = []
                        for ch in children[nid]:
                            if all(self.status[p] == Status.SUCCEEDED for p in self.dag.nodes[ch].deps):
                                to_run.append(asyncio.create_task(execute(ch)))
                        if to_run:
                            await asyncio.gather(*to_run)
                        return
                    except Exception as e:
                        # BUG: ignores retry_on filter and backoff!
                        last_err = e
                self.status[nid] = Status.FAILED
                self.errors[nid] = str(last_err)
                # BUG: forgets sem.release() on failure & never skips downstream nodes!
            except asyncio.CancelledError:
                self.status[nid] = Status.CANCELLED
                raise

        roots = [nid for nid, n in self.dag.nodes.items() if not n.deps]
        await asyncio.gather(*(execute(r) for r in roots))
        return self.results

    def cancel_subtree(self, node_id: str):
        raise NotImplementedError("cancel_subtree not implemented")

    def save_state(self) -> str:
        raise NotImplementedError("save_state not implemented")

    def load_state(self, raw: str):
        raise NotImplementedError("load_state not implemented")
""",
    "tests/test_smoke.py": """import asyncio
from dag.graph import DAG, NodeSpec
from dag.scheduler import Scheduler, Status

def test_linear():
    dag = DAG()
    async def f1(d): return 10
    async def f2(d): return d["a"] + 5
    dag.add_node(NodeSpec("a", f1))
    dag.add_node(NodeSpec("b", f2, deps=["a"]))
    s = Scheduler(dag)
    res = asyncio.run(s.run())
    assert res["b"] == 15
    assert s.status["b"] == Status.SUCCEEDED
""",
}

BE2_PROMPT = """Fix all bugs and implement the missing features in this multi-file async DAG scheduler (`dag/graph.py`, `dag/scheduler.py`):

1. **Complete cycle detection (`DAG.validate`):** Must detect ALL cycles, including self-loops (`a -> a`) and disconnected cycles with no root nodes (`a -> b -> a`), raising `CycleError`.
2. **Diamond dependency & exactly-once execution:** Each node must execute at most once even when multiple parents finish concurrently in a diamond graph (`A -> B, A -> C, B+C -> D`).
3. **Semaphore / concurrency safety:** `max_concurrency` must be strictly respected at all times, and slots must NEVER leak on node failure, retry, or cancellation (use `async with sem:` around the actual execution, and release while sleeping between retries if appropriate, or cleanly release on exit).
4. **Retry policy & cascading skip:**
   - Honor `node.retry.retry_on`: if an exception is NOT an instance of `retry_on`, fail immediately without further retries.
   - Apply exponential backoff `min(base_delay * (2 ** (attempt - 1)), max_delay)` between failed attempts.
   - When a node permanently `FAILED` (or is `SKIPPED`), all transitive downstream dependents must be marked `Status.SKIPPED` (and never executed), while unrelated branches continue to completion.
5. **Implement `cancel_subtree(node_id: str)`:**
   - Cancels `node_id` (if currently `RUNNING`, cancels its running `asyncio.Task`; if `PENDING`, marks it `CANCELLED`) and marks `node_id` and all its transitive dependents `Status.CANCELLED` (cancelling any running descendant tasks too) WITHOUT affecting unrelated branches.
   - `run()` must still complete cleanly (not crash with `CancelledError`) when a subtree is cancelled.
6. **Implement JSON checkpoint/resume (`save_state() -> str` and `load_state(raw: str)`):**
   - `save_state()` serializes `status` (enum string values), `results` (JSON-serializable values), `errors`, and `attempts` to a JSON string.
   - `load_state(raw)` restores them; calling `await run()` afterward must **skip re-executing** nodes already in `Status.SUCCEEDED` (preserving their cached `results` and `attempts`) and run only the remaining `PENDING` nodes whose dependencies are satisfied!

Verify with tests before finishing."""

BE2_HIDDEN_TESTS = """import asyncio
import time
import pytest
from dag.graph import DAG, NodeSpec, RetryPolicy, CycleError
from dag.scheduler import Scheduler, Status


def test_disconnected_cycle_and_self_loop():
    d1 = DAG()
    async def noop(x): return 1
    d1.add_node(NodeSpec("a", noop, deps=["b"]))
    d1.add_node(NodeSpec("b", noop, deps=["a"]))
    with pytest.raises(CycleError):
        d1.validate()

    d2 = DAG()
    d2.add_node(NodeSpec("x", noop, deps=["x"]))
    with pytest.raises(CycleError):
        d2.validate()


def test_diamond_runs_once():
    calls = {"d": 0}
    dag = DAG()
    async def fa(x): return 1
    async def fb(x): await asyncio.sleep(0.02); return x["a"] + 10
    async def fc(x): await asyncio.sleep(0.02); return x["a"] + 20
    async def fd(x):
        calls["d"] += 1
        return x["b"] + x["c"]
    dag.add_node(NodeSpec("a", fa))
    dag.add_node(NodeSpec("b", fb, deps=["a"]))
    dag.add_node(NodeSpec("c", fc, deps=["a"]))
    dag.add_node(NodeSpec("d", fd, deps=["b", "c"]))
    s = Scheduler(dag, max_concurrency=4)
    res = asyncio.run(s.run())
    assert calls["d"] == 1
    assert res["d"] == 32


def test_concurrency_limit_and_no_leak_on_failure():
    active = 0
    peak = 0
    dag = DAG()
    async def work(x):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.03)
        active -= 1
        return 1
    async def boom(x):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.01)
        active -= 1
        raise RuntimeError("fail")
    for i in range(6):
        dag.add_node(NodeSpec(f"ok{i}", work))
    for i in range(3):
        dag.add_node(NodeSpec(f"bad{i}", boom))
    s = Scheduler(dag, max_concurrency=2)
    asyncio.run(s.run())
    assert peak <= 2
    assert all(s.status[f"ok{i}"] == Status.SUCCEEDED for i in range(6))
    assert all(s.status[f"bad{i}"] == Status.FAILED for i in range(3))


def test_retry_on_filter_and_backoff_and_cascading_skip():
    dag = DAG()
    ts = []
    async def flaky(x):
        ts.append(time.monotonic())
        if len(ts) < 3:
            raise ValueError("transient")
        return "ok"
    async def fatal(x):
        raise KeyError("not retryable")
    async def child(x):
        return "should_not_run"
    async def grandchild(x):
        return "should_not_run"

    dag.add_node(NodeSpec("flaky", flaky, retry=RetryPolicy(max_attempts=4, base_delay=0.02, max_delay=0.03, retry_on=(ValueError,))))
    dag.add_node(NodeSpec("fatal", fatal, retry=RetryPolicy(max_attempts=4, base_delay=0.01, retry_on=(ValueError,))))
    dag.add_node(NodeSpec("child", child, deps=["fatal"]))
    dag.add_node(NodeSpec("grand", grandchild, deps=["child"]))

    s = Scheduler(dag, max_concurrency=4)
    asyncio.run(s.run())
    assert s.status["flaky"] == Status.SUCCEEDED
    assert s.attempts["flaky"] == 3
    assert (ts[2] - ts[0]) >= 0.04
    assert s.status["fatal"] == Status.FAILED
    assert s.attempts["fatal"] == 1
    assert s.status["child"] == Status.SKIPPED
    assert s.status["grand"] == Status.SKIPPED


def test_cancel_subtree_isolates_unrelated():
    async def scenario():
        dag = DAG()
        started = asyncio.Event()
        async def slow_a(x):
            started.set()
            await asyncio.sleep(5)
            return "a"
        async def dep_b(x):
            return "b"
        async def indep_c(x):
            await asyncio.sleep(0.05)
            return "c"
        dag.add_node(NodeSpec("a", slow_a))
        dag.add_node(NodeSpec("b", dep_b, deps=["a"]))
        dag.add_node(NodeSpec("c", indep_c))
        s = Scheduler(dag, max_concurrency=3)
        run_task = asyncio.create_task(s.run())
        await started.wait()
        s.cancel_subtree("a")
        res = await asyncio.wait_for(run_task, timeout=2.0)
        assert s.status["a"] == Status.CANCELLED
        assert s.status["b"] == Status.CANCELLED
        assert s.status["c"] == Status.SUCCEEDED
        assert res["c"] == "c"
    asyncio.run(scenario())


def test_checkpoint_and_resume():
    calls = {"a": 0, "b": 0, "c": 0}
    fail_b = True

    def make_dag():
        d = DAG()
        async def fa(x):
            calls["a"] += 1
            return 10
        async def fb(x):
            calls["b"] += 1
            if fail_b:
                raise RuntimeError("temp")
            return x["a"] * 2
        async def fc(x):
            calls["c"] += 1
            return x["b"] + 1
        d.add_node(NodeSpec("a", fa))
        d.add_node(NodeSpec("b", fb, deps=["a"]))
        d.add_node(NodeSpec("c", fc, deps=["b"]))
        return d

    s1 = Scheduler(make_dag())
    asyncio.run(s1.run())
    assert s1.status["a"] == Status.SUCCEEDED
    assert s1.status["b"] == Status.FAILED
    assert s1.status["c"] == Status.SKIPPED
    snap = s1.save_state()

    # Reset failed/skipped to PENDING for resume or let load_state + manual retry work
    fail_b = False
    s2 = Scheduler(make_dag())
    s2.load_state(snap)
    # Mark b and c pending to resume from checkpoint
    s2.status["b"] = Status.PENDING
    s2.status["c"] = Status.PENDING
    res = asyncio.run(s2.run())
    assert calls["a"] == 1  # NOT re-executed!
    assert calls["b"] == 2
    assert calls["c"] == 1
    assert res["c"] == 21
"""

AGENTIC_BACKEND_TASKS["be_dag_scheduler"] = {
    "id": "be_dag_scheduler",
    "domain": "backend",
    "kind": "agentic",
    "files": BE2_FILES,
    "prompt": BE2_PROMPT,
    "hidden_test_path": "tests/test_hidden_dag.py",
    "hidden_test_content": BE2_HIDDEN_TESTS,
    "grade_cmd": "pytest -q tests/test_hidden_dag.py",
}

# ============================================================================
# BE-3: Multi-Tenant RBAC + Filter Query Engine
# ============================================================================
BE3_FILES = {
    "README.md": "# Multi-Tenant RBAC & Query Service\nRun `pytest tests/test_smoke.py`.\n",
    "secapp/__init__.py": "",
    "secapp/auth.py": """import base64
import hashlib
import hmac
import json
import time


class AuthError(Exception):
    pass


class TokenManager:
    def __init__(self, secret: str, clock=time.time):
        self.secret = secret.encode()
        self.clock = clock
        self.revoked: set[str] = set()

    def _sign(self, data: bytes) -> str:
        return base64.urlsafe_b64encode(hmac.new(self.secret, data, hashlib.sha256).digest()).decode()

    def issue(self, user_id: str, tenant_id: str, roles: list[str], ttl: int = 3600, jti: str = "t1") -> str:
        payload = {"sub": user_id, "tid": tenant_id, "roles": roles, "exp": int(self.clock()) + ttl, "jti": jti}
        raw = base64.urlsafe_b64encode(json.dumps(payload, sort_keys=True).encode())
        sig = self._sign(raw)
        return f"{raw.decode()}.{sig}"

    def revoke(self, jti: str):
        self.revoked.add(jti)

    def verify(self, token: str) -> dict:
        try:
            raw_s, sig = token.split(".", 1)
        except ValueError:
            raise AuthError("Malformed token")
        expected = self._sign(raw_s.encode())
        # BUG: non-constant-time comparison
        if sig != expected:
            raise AuthError("Bad signature")
        payload = json.loads(base64.urlsafe_b64decode(raw_s.encode()).decode())
        # BUG: treats exp == 0 as never-expiring and doesn't check revoked!
        if payload.get("exp") and payload["exp"] < self.clock():
            raise AuthError("Token expired")
        return payload

    def refresh(self, token: str, ttl: int = 3600, new_jti: str = "t2") -> str:
        # BUG: doesn't check revocation
        p = self.verify(token)
        return self.issue(p["sub"], p["tid"], p["roles"], ttl=ttl, jti=new_jti)
""",
    "secapp/rbac.py": """from dataclasses import dataclass, field


@dataclass
class Rule:
    effect: str  # "ALLOW" or "DENY"
    action: str  # e.g. "docs:read", "docs:*", "*"
    resource: str  # e.g. "proj/alpha/*", "*"


@dataclass
class Role:
    name: str
    rules: list[Rule] = field(default_factory=list)
    inherits: list[str] = field(default_factory=list)


def _match_action(pattern: str, value: str) -> bool:
    if pattern == "*":
        return True
    if pattern.endswith("*"):
        # BUG: "docs:*" matches "docs_admin:delete" if strip("*") is "docs:"? Wait: "docs*" matches "docs_admin"
        return value.startswith(pattern[:-1])
    return pattern == value


def _match_resource(pattern: str, value: str) -> bool:
    if pattern == "*":
        return True
    if pattern.endswith("*"):
        return value.startswith(pattern[:-1])
    return pattern == value


class RBAC:
    def __init__(self):
        self.roles: dict[str, Role] = {}

    def add_role(self, role: Role):
        self.roles[role.name] = role

    def check(self, role_names: list[str], action: str, resource: str) -> bool:
        # BUG: ignores role inheritance and lets later ALLOW override earlier DENY!
        allowed = False
        for rn in role_names:
            role = self.roles.get(rn)
            if not role:
                continue
            for rule in role.rules:
                if _match_action(rule.action, action) and _match_resource(rule.resource, resource):
                    allowed = (rule.effect == "ALLOW")
        return allowed

    def explain_access(self, role_names: list[str], action: str, resource: str) -> dict:
        raise NotImplementedError("explain_access not implemented")
""",
    "secapp/query.py": """# Simple filter evaluator for records (list of dicts)
# Filter AST:
#   {"op": "eq"|"ne"|"gt"|"lt"|"in"|"not_in", "field": str, "value": any}
#   {"op": "and"|"or", "args": [expr, ...]}
#   {"op": "not", "arg": expr}

def eval_expr(expr: dict, row: dict) -> bool:
    if not expr:
        return True
    op = expr["op"]
    if op == "and":
        return all(eval_expr(a, row) for a in expr["args"])
    if op == "or":
        return any(eval_expr(a, row) for a in expr["args"])
    if op == "not":
        return not eval_expr(expr["arg"], row)
    field = expr["field"]
    val = row.get(field)
    target = expr["value"]
    if op == "eq":
        return val == target
    if op == "ne":
        # BUG: if field is missing / None, None != "archived" returns True!
        return val != target
    if op == "gt":
        return val is not None and val > target
    if op == "lt":
        return val is not None and val < target
    if op == "in":
        return val in target
    if op == "not_in":
        # BUG: if field is None, None not in ["a"] returns True!
        return val not in target
    raise ValueError(f"Unknown op: {op}")


def filter_records(records: list[dict], tenant_id: str, user_filter: dict = None) -> list[dict]:
    # BUG: merges OR filter at top level without wrapping tenant_id in an outer AND!
    if user_filter and user_filter.get("op") == "or":
        combined = {"op": "or", "args": [{"op": "eq", "field": "tenant_id", "value": tenant_id}, *user_filter["args"]]}
    elif user_filter:
        combined = {"op": "and", "args": [{"op": "eq", "field": "tenant_id", "value": tenant_id}, user_filter]}
    else:
        combined = {"op": "eq", "field": "tenant_id", "value": tenant_id}
    return [r for r in records if eval_expr(combined, r)]
""",
    "tests/test_smoke.py": """from secapp.auth import TokenManager
from secapp.rbac import RBAC, Role, Rule
from secapp.query import filter_records

def test_smoke():
    tm = TokenManager("secret")
    tok = tm.issue("u1", "t1", ["viewer"])
    p = tm.verify(tok)
    assert p["sub"] == "u1"
    rbac = RBAC()
    rbac.add_role(Role("viewer", [Rule("ALLOW", "docs:read", "*")]))
    assert rbac.check(["viewer"], "docs:read", "proj/a")
    recs = [{"id": 1, "tenant_id": "t1", "status": "open"}, {"id": 2, "tenant_id": "t2", "status": "open"}]
    assert len(filter_records(recs, "t1")) == 1
""",
}

BE3_PROMPT = """Fix all security & logic bugs and implement `explain_access` in this multi-file RBAC + Auth + Query service (`secapp/auth.py`, `secapp/rbac.py`, `secapp/query.py`):

1. **TokenManager (`secapp/auth.py`):**
   - Use constant-time `hmac.compare_digest` for signature verification.
   - Reject tokens with `exp <= clock()` (including `exp == 0` or missing `exp`).
   - Enforce `self.revoked` (by `jti`) in BOTH `verify()` and `refresh()`, raising `AuthError`.
2. **RBAC (`secapp/rbac.py`):**
   - **Deny-wins:** If ANY matching rule across the user's effective roles has `effect == "DENY"`, access MUST be denied regardless of rule/role order. Default is deny if no `ALLOW` matches.
   - **Segment-boundary wildcard matching:**
     - Action format is `colon`-separated segments (`namespace:verb` or `a:b:c`). `*` matches any action; `docs:*` matches `docs:read` and `docs:a:b`, NOT `docs_admin:read`. A non-wildcard pattern like `docs*` must NOT match across segment names unless segment matches (`*` only acts as a whole-segment or trailing-after-separator wildcard).
     - Resource format is `/`-separated paths (`proj/alpha/file`). `*` matches everything; `proj/alpha/*` matches `proj/alpha/x` and `proj/alpha/x/y`, NOT `proj/alpha_2/x` and NOT `proj/alpha` itself unless pattern is `proj/alpha` or `proj/*`.
   - **Role inheritance with cycle protection:** Follow `Role.inherits` transitively without infinite recursion on cyclic role graphs (e.g., `A -> B -> A`).
   - **Implement `explain_access(role_names, action, resource) -> dict`:** Returns `{"allowed": bool, "effective_roles": list[str], "matched_allow": list[str], "matched_deny": list[str]}` where `matched_allow`/`matched_deny` list strings of the form `"{role_name}:{rule.action}:{rule.resource}"` for every matching rule.
3. **Query Engine (`secapp/query.py`):**
   - **Multi-tenant isolation:** `filter_records(records, tenant_id, user_filter)` MUST ALWAYS enforce `tenant_id == record["tenant_id"]` via an outer `AND`, regardless of `OR` / `NOT` expressions in `user_filter`.
   - **SQL-style NULL semantics:** For `ne` and `not_in`, if the field is missing or `None` in `row`, `eval_expr` must return `False` (null does not satisfy `!=` or `NOT IN`). For `eq` with `target is None`, `val is None` returns `True`.

Verify with tests before finishing."""

BE3_HIDDEN_TESTS = """import pytest
from secapp.auth import TokenManager, AuthError
from secapp.rbac import RBAC, Role, Rule
from secapp.query import eval_expr, filter_records


def test_auth_expiry_zero_and_revocation():
    now = [1000]
    tm = TokenManager("s3cr3t", clock=lambda: now[0])
    tok = tm.issue("u1", "t1", ["viewer"], ttl=100, jti="j1")
    assert tm.verify(tok)["sub"] == "u1"
    tm.revoke("j1")
    with pytest.raises(AuthError):
        tm.verify(tok)
    with pytest.raises(AuthError):
        tm.refresh(tok)

    # Expired at exact boundary
    tok2 = tm.issue("u1", "t1", ["viewer"], ttl=10, jti="j2")
    now[0] = 1010
    with pytest.raises(AuthError):
        tm.verify(tok2)

    # exp == 0 must fail
    now[0] = 0
    tok3 = tm.issue("u1", "t1", ["viewer"], ttl=0, jti="j3")
    now[0] = 5
    with pytest.raises(AuthError):
        tm.verify(tok3)


def test_rbac_deny_wins_and_inheritance_cycle():
    rbac = RBAC()
    rbac.add_role(Role("base", [Rule("ALLOW", "docs:*", "proj/alpha/*")], inherits=["cyclic"]))
    rbac.add_role(Role("cyclic", [Rule("DENY", "docs:delete", "proj/alpha/*")], inherits=["base"]))
    rbac.add_role(Role("override_allow", [Rule("ALLOW", "*", "*")]))

    assert rbac.check(["base"], "docs:read", "proj/alpha/readme.md") is True
    assert rbac.check(["base"], "docs:delete", "proj/alpha/readme.md") is False
    # Even with wildcard ALLOW after DENY, deny must win
    assert rbac.check(["cyclic", "override_allow"], "docs:delete", "proj/alpha/secret") is False


def test_rbac_segment_boundaries():
    rbac = RBAC()
    rbac.add_role(Role("r1", [Rule("ALLOW", "docs:*", "proj/alpha/*")]))
    assert rbac.check(["r1"], "docs:read", "proj/alpha/a.txt") is True
    assert rbac.check(["r1"], "docs_admin:read", "proj/alpha/a.txt") is False
    assert rbac.check(["r1"], "docs:read", "proj/alpha_2/a.txt") is False
    assert rbac.check(["r1"], "docs:read", "proj/alpha") is False


def test_rbac_explain_access():
    rbac = RBAC()
    rbac.add_role(Role("parent", [Rule("ALLOW", "docs:*", "proj/*")]))
    rbac.add_role(Role("child", [Rule("DENY", "docs:delete", "proj/secret/*")], inherits=["parent"]))
    ex = rbac.explain_access(["child"], "docs:delete", "proj/secret/x")
    assert ex["allowed"] is False
    assert "parent" in ex["effective_roles"] and "child" in ex["effective_roles"]
    assert "parent:docs:*:proj/*" in ex["matched_allow"]
    assert "child:docs:delete:proj/secret/*" in ex["matched_deny"]


def test_query_multitenant_or_isolation():
    recs = [
        {"id": 1, "tenant_id": "t1", "status": "open", "tag": "a"},
        {"id": 2, "tenant_id": "t2", "status": "open", "tag": "b"},
        {"id": 3, "tenant_id": "t2", "status": "closed", "tag": "a"},
    ]
    # Attacker tries OR filter to leak t2
    flt = {"op": "or", "args": [{"op": "eq", "field": "status", "value": "open"}, {"op": "eq", "field": "tag", "value": "a"}]}
    out = filter_records(recs, "t1", flt)
    assert [r["id"] for r in out] == [1]


def test_query_null_semantics():
    recs = [
        {"id": 1, "tenant_id": "t1", "status": "open"},
        {"id": 2, "tenant_id": "t1", "status": None},
        {"id": 3, "tenant_id": "t1"},
        {"id": 4, "tenant_id": "t1", "status": "archived"},
    ]
    out_ne = filter_records(recs, "t1", {"op": "ne", "field": "status", "value": "archived"})
    assert [r["id"] for r in out_ne] == [1]
    out_nin = filter_records(recs, "t1", {"op": "not_in", "field": "status", "value": ["archived"]})
    assert [r["id"] for r in out_nin] == [1]
    out_eq_none = filter_records(recs, "t1", {"op": "eq", "field": "status", "value": None})
    assert [r["id"] for r in out_eq_none] == [2, 3]
"""

AGENTIC_BACKEND_TASKS["be_rbac_query"] = {
    "id": "be_rbac_query",
    "domain": "backend",
    "kind": "agentic",
    "files": BE3_FILES,
    "prompt": BE3_PROMPT,
    "hidden_test_path": "tests/test_hidden_secapp.py",
    "hidden_test_content": BE3_HIDDEN_TESTS,
    "grade_cmd": "pytest -q tests/test_hidden_secapp.py",
}
