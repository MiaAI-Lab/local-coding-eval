"""6 Hard Single-Shot Backend & Frontend Tasks (no caller tools -> triggers 3-wave DeepConf + run_python on Arm B)."""

SINGLESHOT_TASKS = {}

# 1. Backend: Cron Expression Parser & Next-Runs Calculator
SINGLESHOT_TASKS["ss_be_cron_parser"] = {
    "id": "ss_be_cron_parser",
    "domain": "backend",
    "kind": "singleshot",
    "lang": "python",
    "module_file": "cron_parser.py",
    "prompt": """Write a complete, self-contained Python 3 module (standard library only) implementing a 5-field Cron expression parser and scheduler:

Required public API:
- `class CronError(ValueError): pass`
- `def next_runs(expr: str, start: datetime, count: int = 1) -> list[datetime]:`
  Returns the next `count` datetimes STRICTLY AFTER `start` (truncated/aligned to whole minutes, `second=0, microsecond=0`, preserving `start.tzinfo`) that match `expr`.

5 fields: `minute hour day_of_month month day_of_week`
- Ranges: minute `0-59`, hour `0-23`, day_of_month `1-31`, month `1-12` (also `JAN`..`DEC` case-insensitive), day_of_week `0-7` (both `0` and `7` = Sunday; `SUN,MON,TUE,WED,THU,FRI,SAT` case-insensitive).
- Syntax: `*`, single values, ranges `a-b`, steps `*/n`, `a-b/n`, `a/n` (meaning `a` to max of field by `n`), comma-separated lists.
- Special day_of_month: `L` (last day of that month, handling leap years!), `L-n` (n days before last day of month).
- Special day_of_week: `dL` (last weekday `d` of the month, e.g., `5L` = last Friday), `d#k` (k-th weekday `d` of the month, e.g., `1#3` = 3rd Monday, `k` in `1..5`).
- Standard Vixie Cron DOM-vs-DOW semantics:
  - If BOTH day_of_month and day_of_week are restricted (neither is `*`), a date matches if EITHER day_of_month OR day_of_week matches!
  - If only one is restricted (the other is `*`), only the restricted one must match.
- Raise `CronError` on invalid syntax, wrong field count, out-of-range values, step `<= 0`, or invalid `#k`.
- Must handle leap years (e.g., `0 0 29 2 *` -> 2028-02-29) efficiently without minute-by-minute brute force over years.

Output ONLY the complete Python module in a single ```python ... ``` code block.""",
    "hidden_test_file": "test_cron.py",
    "hidden_test_content": """from datetime import datetime, timezone
import pytest
from cron_parser import next_runs, CronError

def test_basic_steps_and_lists():
    start = datetime(2026, 1, 1, 10, 14, 30, tzinfo=timezone.utc)
    res = next_runs("*/15 10-11 * * *", start, 4)
    assert res == [
        datetime(2026, 1, 1, 10, 15, tzinfo=timezone.utc),
        datetime(2026, 1, 1, 10, 30, tzinfo=timezone.utc),
        datetime(2026, 1, 1, 10, 45, tzinfo=timezone.utc),
        datetime(2026, 1, 1, 11, 0, tzinfo=timezone.utc),
    ]

def test_named_months_and_days_and_sun7():
    start = datetime(2026, 3, 1, 0, 0)
    # 2026-03-01 is Sunday; strictly after 00:00 -> next Sunday is 2026-03-08
    res = next_runs("0 0 * MAR 7", start, 2)
    assert res == [datetime(2026, 3, 8, 0, 0), datetime(2026, 3, 15, 0, 0)]

def test_last_day_and_leap_year():
    start = datetime(2026, 1, 31, 12, 0)
    res = next_runs("0 0 L 2 *", start, 3)
    assert res == [datetime(2026, 2, 28, 0, 0), datetime(2027, 2, 28, 0, 0), datetime(2028, 2, 29, 0, 0)]
    res2 = next_runs("0 0 29 2 *", datetime(2026, 1, 1, 0, 0), 2)
    assert res2 == [datetime(2028, 2, 29, 0, 0), datetime(2032, 2, 29, 0, 0)]

def test_last_weekday_and_nth_weekday():
    # Last Friday (5L) of Jan 2026 -> Jan 30, 2026 (Fri)
    assert next_runs("30 9 * 1 5L", datetime(2026, 1, 1, 0, 0), 1) == [datetime(2026, 1, 30, 9, 30)]
    # 3rd Monday (1#3) of Jan 2026 -> Jan 19, 2026
    assert next_runs("0 8 * 1 MON#3", datetime(2026, 1, 1, 0, 0), 1) == [datetime(2026, 1, 19, 8, 0)]

def test_dom_dow_or_semantics():
    # Both DOM (15) and DOW (MON=1) restricted in Jan 2026: Jan 5(Mon), 12(Mon), 15(Thu), 19(Mon)
    res = next_runs("0 0 15 1 MON", datetime(2026, 1, 1, 0, 0), 4)
    assert res == [
        datetime(2026, 1, 5, 0, 0),
        datetime(2026, 1, 12, 0, 0),
        datetime(2026, 1, 15, 0, 0),
        datetime(2026, 1, 19, 0, 0),
    ]

def test_invalid_expressions():
    for bad in ["* * *", "60 * * * *", "* 24 * * *", "*/0 * * * *", "* * * * 1#6", "* * 32 * *"]:
        with pytest.raises(CronError):
            next_runs(bad, datetime(2026, 1, 1, 0, 0), 1)
""",
    "grade_cmd": "pytest -q test_cron.py",
}

# 2. Backend: MVCC Transactional KV Store with Snapshot Isolation & WAL Recovery
SINGLESHOT_TASKS["ss_be_lsm_kv"] = {
    "id": "ss_be_lsm_kv",
    "domain": "backend",
    "kind": "singleshot",
    "lang": "python",
    "module_file": "mvcc_kv.py",
    "prompt": """Write a complete, self-contained Python 3 module (standard library only) implementing an MVCC transactional key-value store with Snapshot Isolation, write-write conflict detection, range scans with tombstones, and WAL crash recovery:

Required public API:
- `class ConflictError(Exception): pass`
- `class MVCCStore:`
  - `__init__(self, wal_path: str | None = None)`: if `wal_path` exists on disk, replay all committed transactions from the WAL on startup (ignoring any truncated/uncommitted tail line).
  - `begin() -> Tx`: starts a transaction with a snapshot at the current latest committed version.
  - `compact()`: garbage-collects obsolete versions older than the oldest active (uncommitted/unaborted) transaction's snapshot version, while preserving the latest visible value for each key (and dropping tombstones only when no active transaction can see older versions).
  - `close()`: closes any WAL file handle cleanly.
- `class Tx:`
  - `get(key: str) -> str | None`: reads own buffered writes first (including own deletes -> `None`), else latest committed version `<= snapshot_ver`.
  - `put(key: str, value: str) -> None`
  - `delete(key: str) -> None`
  - `scan(start_key: str, end_key: str) -> list[tuple[str, str]]`: returns sorted `(key, value)` pairs with `start_key <= key < end_key`, respecting own buffered writes/deletes and snapshot isolation (excluding tombstones).
  - `commit() -> int`:
    - First-committer-wins write-write conflict detection: if ANY key written/deleted by this tx was committed by another transaction with `commit_ver > self.snapshot_ver`, abort this tx and raise `ConflictError`.
    - Otherwise atomically assign a new monotonic `commit_ver`, persist to WAL (if `wal_path` set, flushed to disk), apply writes/tombstones, mark tx closed, and return `commit_ver`.
    - Calling `commit()` or `abort()` on an already finished tx raises `RuntimeError`.
  - `abort() -> None`: discards buffered writes and marks tx closed.

Output ONLY the complete Python module in a single ```python ... ``` code block.""",
    "hidden_test_file": "test_mvcc.py",
    "hidden_test_content": """import pytest
from mvcc_kv import MVCCStore, ConflictError

def test_snapshot_isolation_and_read_your_writes():
    s = MVCCStore()
    t1 = s.begin()
    t1.put("a", "1")
    t1.put("b", "2")
    assert t1.get("a") == "1"
    t1.commit()

    t2 = s.begin()
    t3 = s.begin()
    t2.put("a", "10")
    t2.delete("b")
    t2.put("c", "30")
    t2.commit()

    # t3 must still see snapshot before t2
    assert t3.get("a") == "1"
    assert t3.get("b") == "2"
    assert t3.get("c") is None
    assert t3.scan("a", "d") == [("a", "1"), ("b", "2")]
    t3.abort()

    t4 = s.begin()
    assert t4.scan("a", "d") == [("a", "10"), ("c", "30")]
    t4.abort()

def test_write_write_conflict_first_committer_wins():
    s = MVCCStore()
    t0 = s.begin(); t0.put("k", "v0"); t0.commit()
    t1 = s.begin()
    t2 = s.begin()
    t1.put("k", "v1")
    t2.put("k", "v2")
    t1.commit()
    with pytest.raises(ConflictError):
        t2.commit()
    # Non-overlapping keys must NOT conflict
    t3 = s.begin()
    t4 = s.begin()
    t3.put("x", "1")
    t4.put("y", "2")
    t3.commit()
    t4.commit()
    t5 = s.begin()
    assert t5.get("x") == "1" and t5.get("y") == "2"

def test_compaction_preserves_active_snapshot():
    s = MVCCStore()
    t = s.begin(); t.put("k", "v1"); t.commit()
    snap = s.begin()
    for i in range(2, 6):
        w = s.begin(); w.put("k", f"v{i}"); w.commit()
    w = s.begin(); w.delete("k"); w.commit()
    s.compact()
    assert snap.get("k") == "v1"
    snap.abort()
    s.compact()
    t_after = s.begin()
    assert t_after.get("k") is None

def test_wal_recovery_with_corrupt_tail(tmp_path):
    wal = str(tmp_path / "store.wal")
    s1 = MVCCStore(wal)
    t1 = s1.begin(); t1.put("a", "1"); t1.put("b", "2"); t1.commit()
    t2 = s1.begin(); t2.delete("a"); t2.put("c", "3"); t2.commit()
    t3 = s1.begin(); t3.put("z", "uncommitted"); t3.abort()
    s1.close()

    # Simulate partial crash write at end of WAL
    with open(wal, "a") as f:
        f.write('{"partial_corrupt_json": ')

    s2 = MVCCStore(wal)
    r = s2.begin()
    assert r.get("a") is None
    assert r.get("b") == "2"
    assert r.get("c") == "3"
    assert r.get("z") is None
    s2.close()
""",
    "grade_cmd": "pytest -q test_mvcc.py",
}

# 3. Backend: Hierarchical Thread-Safe Rate Limiter
SINGLESHOT_TASKS["ss_be_rate_limiter"] = {
    "id": "ss_be_rate_limiter",
    "domain": "backend",
    "kind": "singleshot",
    "lang": "python",
    "module_file": "rate_limiter.py",
    "prompt": """Write a complete, self-contained Python 3 module (standard library only) implementing a thread-safe hierarchical Token Bucket rate limiter with weighted costs, atomic multi-level checks, and exact `retry_after` computation:

Required public API:
- `class Decision:` (dataclass or object with attributes `allowed: bool`, `remaining: float`, `retry_after: float`, `limited_by: str | None`)
- `class BucketConfig:` (`capacity: float`, `refill_rate: float` in tokens/second)
- `class HierarchicalRateLimiter:`
  - `__init__(self, clock=time.monotonic)`
  - `configure(self, key: str, config: BucketConfig, parent: str | None = None) -> None`: configures a bucket (e.g. `"global"`, `"tenant:acme"` with `parent="global"`, `"user:alice"` with `parent="tenant:acme"`). Reject cycles in parent chain with `ValueError`.
  - `allow(self, key: str, cost: float = 1.0) -> Decision`:
    - Checks `key` AND all its ancestor buckets up to the root **atomically** under a lock!
    - If `cost <= 0`, raise `ValueError`. If `key` is unknown, raise `KeyError`.
    - If ANY bucket in the chain cannot afford `cost` (even after refilling to `clock()`), **NO bucket in the chain may have tokens deducted**! Return `Decision(allowed=False, remaining=<min remaining along chain>, retry_after=<max wait time in seconds across all deficient buckets in chain>, limited_by=<key of the bottleneck bucket with largest retry_after>)`.
    - If `cost > bucket.capacity` for any bucket in chain, return `allowed=False`, `retry_after=float("inf")`, `limited_by=<that bucket>`.
    - If ALL buckets can afford `cost`, deduct `cost` from every bucket in the chain and return `Decision(allowed=True, remaining=<min remaining across chain after deduction>, retry_after=0.0, limited_by=None)`.

Output ONLY the complete Python module in a single ```python ... ``` code block.""",
    "hidden_test_file": "test_rl.py",
    "hidden_test_content": """import threading
import pytest
from rate_limiter import HierarchicalRateLimiter, BucketConfig

def test_atomic_hierarchy_no_partial_deduction():
    now = [0.0]
    rl = HierarchicalRateLimiter(clock=lambda: now[0])
    rl.configure("global", BucketConfig(capacity=10, refill_rate=1))
    rl.configure("t1", BucketConfig(capacity=5, refill_rate=1), parent="global")
    rl.configure("u1", BucketConfig(capacity=5, refill_rate=1), parent="t1")

    assert rl.allow("u1", 4).allowed is True
    # Now global=6, t1=1, u1=1. Requesting cost=3 must fail WITHOUT deducting from global!
    d = rl.allow("u1", 3)
    assert d.allowed is False
    assert d.retry_after == pytest.approx(2.0, abs=1e-6)
    assert d.limited_by in ("t1", "u1")

    # Verify global still has 6 tokens by testing another tenant
    rl.configure("t2", BucketConfig(capacity=10, refill_rate=1), parent="global")
    d2 = rl.allow("t2", 6)
    assert d2.allowed is True
    assert d2.remaining == pytest.approx(0.0, abs=1e-6)

def test_refill_and_bottleneck_retry_after():
    now = [0.0]
    rl = HierarchicalRateLimiter(clock=lambda: now[0])
    rl.configure("global", BucketConfig(capacity=10, refill_rate=0.5)) # slow refill
    rl.configure("u1", BucketConfig(capacity=10, refill_rate=5.0), parent="global")
    assert rl.allow("u1", 10).allowed is True
    d = rl.allow("u1", 2)
    assert d.allowed is False
    assert d.limited_by == "global"
    assert d.retry_after == pytest.approx(4.0, abs=1e-6)
    now[0] = 4.0
    assert rl.allow("u1", 2).allowed is True

def test_cost_exceeds_capacity_and_cycle_rejection():
    rl = HierarchicalRateLimiter(clock=lambda: 0.0)
    rl.configure("a", BucketConfig(capacity=5, refill_rate=1))
    d = rl.allow("a", 6)
    assert d.allowed is False and d.retry_after == float("inf")
    rl.configure("b", BucketConfig(capacity=5, refill_rate=1), parent="a")
    with pytest.raises(ValueError):
        rl.configure("a", BucketConfig(capacity=5, refill_rate=1), parent="b")

def test_thread_safety():
    rl = HierarchicalRateLimiter(clock=lambda: 0.0)
    rl.configure("g", BucketConfig(capacity=50, refill_rate=0))
    rl.configure("u", BucketConfig(capacity=50, refill_rate=0), parent="g")
    wins = []
    b = threading.Barrier(20)
    def w():
        b.wait()
        for _ in range(5):
            if rl.allow("u", 1).allowed:
                wins.append(1)
    ts = [threading.Thread(target=w) for _ in range(20)]
    for t in ts: t.start()
    for t in ts: t.join()
    assert len(wins) == 50
""",
    "grade_cmd": "pytest -q test_rl.py",
}

# 4. Frontend: Keyed Virtual DOM Diff & Patch Engine (JSDOM)
SINGLESHOT_TASKS["ss_fe_vdom_diff"] = {
    "id": "ss_fe_vdom_diff",
    "domain": "frontend",
    "kind": "singleshot",
    "lang": "js",
    "module_file": "vdom.js",
    "prompt": """Write a complete, self-contained CommonJS Node.js module implementing a keyed Virtual DOM engine (`h`, `mount`, `patch`) that works with any DOM `document` (including JSDOM):

Required exports (`module.exports = { h, mount, patch }`):
- `h(tag, props, ...children)`: creates a VNode `{ tag, props: props || {}, key: props?.key ?? null, children: flattenedChildren }` where strings/numbers become text VNodes (`{ tag: null, text: String(c) }`) and `null`/`undefined`/`false`/`true` children are ignored. Flatten nested arrays of children.
- `mount(vnode, container, doc)`: creates real DOM nodes (using `doc || container.ownerDocument`), attaches props/attributes, `style` object properties, `className` / `class`, boolean properties (`disabled`, `checked`, `value`), and event listeners (`onClick` -> `click`, etc.), appends to `container`, and returns the created DOM node.
- `patch(oldVNode, newVNode, domNode, doc)`:
  - Updates `domNode` in place and returns the resulting DOM node.
  - If `oldVNode` and `newVNode` have different `tag` (or one is text and one is element), replaces the DOM node in its parent.
  - For same-tag elements: diffs attributes/properties (removing old ones no longer present), diffs `style` keys, updates/removes event listeners cleanly (no duplicate handlers!), and reconciles children.
  - **Keyed child reconciliation:** When children have `key != null`, MUST reuse existing DOM nodes with matching keys across reorders, insertions, and deletions WITHOUT recreating them (preserving DOM node identity `===` and internal state like `input.value` / custom properties)!

Output ONLY the complete JavaScript module in a single ```javascript ... ``` code block.""",
    "hidden_test_file": "test_vdom.js",
    "hidden_test_content": """const test = require("node:test");
const assert = require("node:assert/strict");
const { JSDOM } = require("jsdom");
const { h, mount, patch } = require("./vdom");

test("keyed reorder preserves DOM node identity and state", () => {
  const dom = new JSDOM("<div id='root'></div>");
  const doc = dom.window.document;
  const root = doc.getElementById("root");

  const v1 = h("ul", {},
    h("li", { key: "a" }, "A"),
    h("li", { key: "b" }, "B"),
    h("li", { key: "c" }, "C"),
    h("li", { key: "d" }, "D"),
  );
  const el = mount(v1, root, doc);
  const [liA, liB, liC, liD] = [...el.children];
  liB._customTag = "kept";

  // Reverse + remove c + insert e
  const v2 = h("ul", {},
    h("li", { key: "d" }, "D!"),
    h("li", { key: "e" }, "E"),
    h("li", { key: "b" }, "B"),
    h("li", { key: "a" }, "A"),
  );
  patch(v1, v2, el, doc);
  const kids = [...el.children];
  assert.equal(kids.length, 4);
  assert.equal(kids[0], liD);
  assert.equal(kids[0].textContent, "D!");
  assert.equal(kids[1].textContent, "E");
  assert.equal(kids[2], liB);
  assert.equal(kids[2]._customTag, "kept");
  assert.equal(kids[3], liA);
});

test("event listeners update without leaking old handlers", () => {
  const dom = new JSDOM("<div id='root'></div>");
  const doc = dom.window.document;
  const root = doc.getElementById("root");
  let log = [];
  const v1 = h("button", { onClick: () => log.push("v1"), style: { color: "red", fontSize: "12px" }, "data-x": "1" }, "Go");
  const el = mount(v1, root, doc);
  el.click();
  const v2 = h("button", { onClick: () => log.push("v2"), style: { color: "blue" } }, "Go2");
  patch(v1, v2, el, doc);
  el.click();
  assert.deepEqual(log, ["v1", "v2"]);
  assert.equal(el.style.color, "blue");
  assert.equal(el.style.fontSize, "");
  assert.equal(el.getAttribute("data-x"), null);
  assert.equal(el.textContent, "Go2");
});
""",
    "grade_cmd": "node --test test_vdom.js",
}

# 5. Frontend: Glitch-Free Reactive Signals Library
SINGLESHOT_TASKS["ss_fe_reactive_signals"] = {
    "id": "ss_fe_reactive_signals",
    "domain": "frontend",
    "kind": "singleshot",
    "lang": "js",
    "module_file": "signals.js",
    "prompt": """Write a complete, self-contained CommonJS Node.js module implementing a glitch-free fine-grained reactive Signals library:

Required exports (`module.exports = { signal, computed, effect, batch, untrack }`):
- `signal(initialValue)`: returns `{ get value(), set value(v) }`. Setting the same value (`Object.is(old, next)`) is a no-op.
- `computed(fn)`: lazy, memoized derived signal `{ get value() }`. Recomputes ONLY when read AND at least one dependency actually changed. Must be **glitch-free** on diamond graphs (`a -> b, a -> c, b+c -> d`: reading/observing `d` must never observe inconsistent `(old b, new c)` and must evaluate `d` only once per update). Must detect cyclic computed dependencies and throw an `Error`.
- `effect(fn)`: runs `fn` immediately, automatically tracks signals/computeds read during execution, re-runs when dependencies change, and returns a `dispose()` function that stops future runs. Supports dynamic branching (if a branch stops reading signal `x`, later writes to `x` MUST NOT re-trigger the effect!). If `fn` returns a cleanup function, run that cleanup before the next re-run and on `dispose()`.
- `batch(fn)`: coalesces multiple signal writes inside `fn` (supports nested `batch()` calls!) so effects run at most once after the outermost batch completes.
- `untrack(fn)`: executes `fn` without tracking any signal reads in the enclosing computed/effect, returning `fn()`'s result.

Output ONLY the complete JavaScript module in a single ```javascript ... ``` code block.""",
    "hidden_test_file": "test_signals.js",
    "hidden_test_content": """const test = require("node:test");
const assert = require("node:assert/strict");
const { signal, computed, effect, batch, untrack } = require("./signals");

test("diamond dependency is glitch-free and runs once", () => {
  const a = signal(1);
  const b = computed(() => a.value * 2);
  const c = computed(() => a.value * 3);
  let dRuns = 0;
  const d = computed(() => { dRuns++; return b.value + c.value; });
  const seen = [];
  const dispose = effect(() => { seen.push(d.value); });
  assert.deepEqual(seen, [5]);
  assert.equal(dRuns, 1);

  a.value = 2;
  assert.deepEqual(seen, [5, 10]);
  assert.equal(dRuns, 2);
  dispose();
});

test("dynamic dependency cleanup on conditional branch", () => {
  const cond = signal(true);
  const a = signal("A");
  const b = signal("B");
  let runs = 0;
  let last = "";
  const dispose = effect(() => {
    runs++;
    last = cond.value ? a.value : b.value;
  });
  assert.equal(runs, 1);
  b.value = "B2";
  assert.equal(runs, 1); // b not tracked!
  cond.value = false;
  assert.equal(runs, 2);
  assert.equal(last, "B2");
  a.value = "A2";
  assert.equal(runs, 2); // a must be unsubscribed!
  dispose();
});

test("nested batch, untrack, cleanup, and cycle detection", () => {
  const x = signal(1);
  const y = signal(2);
  let runs = 0, cleanups = 0;
  const dispose = effect(() => {
    runs++;
    const _ = x.value + y.value + untrack(() => x.value);
    return () => { cleanups++; };
  });
  assert.equal(runs, 1);
  batch(() => {
    x.value = 10;
    batch(() => { y.value = 20; });
    x.value = 11;
  });
  assert.equal(runs, 2);
  assert.equal(cleanups, 1);
  dispose();
  assert.equal(cleanups, 2);
  x.value = 99;
  assert.equal(runs, 2);

  // Cycle detection
  let c1, c2;
  c1 = computed(() => c2.value + 1);
  c2 = computed(() => c1.value + 1);
  assert.throws(() => c1.value);
});
""",
    "grade_cmd": "node --test test_signals.js",
}

# 6. Frontend: CSS Selector Parser, Specificity Calculator & DOM Matcher
SINGLESHOT_TASKS["ss_fe_css_selector"] = {
    "id": "ss_fe_css_selector",
    "domain": "frontend",
    "kind": "singleshot",
    "lang": "js",
    "module_file": "css_selector.js",
    "prompt": """Write a complete, self-contained CommonJS Node.js module implementing a CSS selector parser, specificity calculator, and custom DOM matcher (DO NOT delegate to `element.matches()` or `querySelectorAll()` — implement matching directly against DOM nodes!):

Required exports (`module.exports = { specificity, matches, queryAll }`):
- `specificity(selector: string) -> [a, b, c]`:
  Returns `[idCount, classAttrPseudoCount, tagCount]` for a single complex selector (or the maximum specificity tuple among a comma-separated selector list).
  - `#id` adds to `a`.
  - `.class`, `[attr...]`, `:first-child`, `:last-child`, `:nth-child(...)`, `:empty` add to `b`.
  - `tag` adds to `c`. `*` adds `[0, 0, 0]`.
  - `:not(...)` and `:is(...)` take the highest specificity of their argument selector(s) (do NOT add `b` for `:not`/`:is` themselves).
- `matches(element, selector: string) -> boolean`:
  Supports:
  - Selector lists (`a, b`)
  - Type (`div`, `*`), `#id`, `.class`
  - Attribute selectors: `[attr]`, `[attr=val]`, `[attr~=val]`, `[attr|=val]`, `[attr^=val]`, `[attr$=val]`, `[attr*=val]` (with quoted or unquoted values)
  - Combinators: descendant (` `), child (`>`), adjacent sibling (`+`), general sibling (`~`)
  - Pseudo-classes: `:first-child`, `:last-child`, `:empty`, `:nth-child(an+b)` (including `odd`, `even`, `2n+1`, `-n+3`, `3`), `:not(subselector)`, `:is(subselectorList)`
- `queryAll(root, selector: string) -> Element[]`: returns all descendant elements of `root` matching `selector` in document order (without duplicates).

Output ONLY the complete JavaScript module in a single ```javascript ... ``` code block.""",
    "hidden_test_file": "test_css.js",
    "hidden_test_content": """const test = require("node:test");
const assert = require("node:assert/strict");
const { JSDOM } = require("jsdom");
const { specificity, matches, queryAll } = require("./css_selector");

test("specificity calculations including :not and :is", () => {
  assert.deepEqual(specificity("div"), [0, 0, 1]);
  assert.deepEqual(specificity("#nav .item > a[href^='https']:first-child"), [1, 3, 1]);
  assert.deepEqual(specificity("ul > li:not(.disabled)"), [0, 1, 2]);
  assert.deepEqual(specificity(":is(#app, .box) > span"), [1, 0, 1]);
});

test("combinators, attributes, nth-child, :not, :is without element.matches", () => {
  const dom = new JSDOM(`
    <div id="app" data-env="prod-us">
      <ul class="list main">
        <li class="item active" data-tags="alpha beta">1</li>
        <li class="item" data-tags="gamma">2</li>
        <li class="item disabled" data-url="https://example.com/a">3</li>
        <li class="item">4</li>
      </ul>
    </div>
  `);
  const doc = dom.window.document;
  // Sabotage native matches/querySelectorAll to ensure real implementation!
  for (const el of doc.querySelectorAll("*")) {
    el.matches = () => { throw new Error("Do not call native matches()"); };
  }
  const app = doc.getElementById("app");
  assert.equal(matches(app, '[data-env|="prod"]'), true);
  assert.equal(matches(app, '[data-env^="prod"]'), true);

  const items = queryAll(app, "ul.list > li.item:not(.disabled)");
  assert.deepEqual(items.map(e => e.textContent), ["1", "2", "4"]);

  const odd = queryAll(app, "li:nth-child(2n+1)");
  assert.deepEqual(odd.map(e => e.textContent), ["1", "3"]);

  const firstTwo = queryAll(app, "li:nth-child(-n+2)");
  assert.deepEqual(firstTwo.map(e => e.textContent), ["1", "2"]);

  const adj = queryAll(app, "li.active + li");
  assert.deepEqual(adj.map(e => e.textContent), ["2"]);

  const gen = queryAll(app, "li.active ~ li[data-url$='/a']");
  assert.deepEqual(gen.map(e => e.textContent), ["3"]);

  const tilde = queryAll(app, '[data-tags~="beta"]');
  assert.deepEqual(tilde.map(e => e.textContent), ["1"]);
});
""",
    "grade_cmd": "node --test test_css.js",
}
