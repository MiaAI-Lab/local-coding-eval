"""Real multi-file Frontend Agentic Tasks (3 JS/DOM repos tested in Node 22 + JSDOM)."""

AGENTIC_FRONTEND_TASKS = {}

# ============================================================================
# FE-1: Interactive Data Grid (DOM + Sort + Filter + Undo/Redo + CSV + Shift-Select)
# ============================================================================
FE1_FILES = {
    "README.md": "# Interactive Data Grid\nRun `node --test tests/smoke.test.js`.\n",
    "src/csv.js": """// BUG: naive CSV join, doesn't escape quotes/commas/newlines (RFC 4180)
function toCSV(columns, rows) {
  const header = columns.map(c => c.label).join(",");
  const body = rows.map(r => columns.map(c => r[c.key] ?? "").join(","));
  return [header, ...body].join("\\n");
}
module.exports = { toCSV };
""",
    "src/store.js": """class GridStore {
  constructor(columns, initialRows) {
    this.columns = columns;
    // BUG: shallow reference; filter mutates rows in place
    this.rows = initialRows;
    this.sortKey = null;
    this.sortDir = "asc";
    this.filters = {};
    this.undoStack = [];
    this.redoStack = [];
    this.selectedIds = new Set();
    this.lastSelectedId = null;
  }

  getVisibleRows() {
    let out = this.rows;
    // BUG: mutating filter & non-numeric / unstable sort
    for (const [k, q] of Object.entries(this.filters)) {
      if (q) {
        const lq = String(q).toLowerCase();
        out = out.filter(r => String(r[k] ?? "").toLowerCase().includes(lq));
      }
    }
    this.rows = out; // BUG: clobbers master rows!
    if (this.sortKey) {
      const k = this.sortKey;
      const dir = this.sortDir === "asc" ? 1 : -1;
      out = [...out].sort((a, b) => {
        // BUG: lexicographic sort for numbers, nulls not always last
        return String(a[k]).localeCompare(String(b[k])) * dir;
      });
    }
    return out;
  }

  setSort(key, dir = "asc") {
    this.sortKey = key;
    this.sortDir = dir;
  }

  setFilter(key, query) {
    this.filters[key] = query;
  }

  editCell(rowId, key, newValue) {
    const row = this.rows.find(r => r.id === rowId);
    if (!row) return;
    const oldValue = row[key];
    if (oldValue === newValue) return;
    this.undoStack.push({ rowId, key, oldValue, newValue });
    // BUG: forgets to clear redoStack on new edit!
    row[key] = newValue;
  }

  undo() {
    const op = this.undoStack.pop();
    if (!op) return false;
    const row = this.rows.find(r => r.id === op.rowId);
    if (row) row[op.key] = op.oldValue;
    this.redoStack.push(op);
    return true;
  }

  redo() {
    const op = this.redoStack.pop();
    if (!op) return false;
    const row = this.rows.find(r => r.id === op.rowId);
    if (row) row[op.key] = op.newValue;
    this.undoStack.push(op);
    return true;
  }

  selectRow(rowId, { shiftKey = false } = {}) {
    // BUG: shiftKey range selection not implemented
    this.selectedIds.clear();
    this.selectedIds.add(rowId);
    this.lastSelectedId = rowId;
  }

  selectAllVisible() {
    // BUG: not implemented properly
  }
}

module.exports = { GridStore };
""",
    "src/grid.js": """const { toCSV } = require("./csv");

class DataGrid {
  constructor(container, store) {
    this.container = container;
    this.store = store;
    this.activeRowIndex = 0;
    this.editing = null; // { rowId, key, originalValue }
    this.render();
  }

  render() {
    const doc = this.container.ownerDocument;
    this.container.innerHTML = "";
    const table = doc.createElement("table");
    table.setAttribute("role", "grid");
    const thead = doc.createElement("thead");
    const hr = doc.createElement("tr");
    for (const col of this.store.columns) {
      const th = doc.createElement("th");
      th.textContent = col.label;
      th.dataset.key = col.key;
      hr.appendChild(th);
    }
    thead.appendChild(hr);
    table.appendChild(thead);

    const tbody = doc.createElement("tbody");
    const rows = this.store.getVisibleRows();
    rows.forEach((row, idx) => {
      const tr = doc.createElement("tr");
      tr.dataset.rowId = String(row.id);
      tr.dataset.index = String(idx);
      if (idx === this.activeRowIndex) tr.classList.add("active");
      if (this.store.selectedIds.has(row.id)) tr.classList.add("selected");
      tr.addEventListener("click", (e) => {
        this.activeRowIndex = idx;
        this.store.selectRow(row.id, { shiftKey: !!e.shiftKey });
        this.render();
      });
      for (const col of this.store.columns) {
        const td = doc.createElement("td");
        td.dataset.key = col.key;
        if (this.editing && this.editing.rowId === row.id && this.editing.key === col.key) {
          const inp = doc.createElement("input");
          inp.value = row[col.key] ?? "";
          td.appendChild(inp);
        } else {
          td.textContent = row[col.key] == null ? "" : String(row[col.key]);
        }
        tr.appendChild(td);
      }
      tbody.appendChild(tr);
    });
    table.appendChild(tbody);
    this.container.appendChild(table);
  }

  handleKeyDown(event) {
    // BUG: doesn't clamp activeRowIndex to visible rows, doesn't handle Enter/Escape in edit mode
    if (event.key === "ArrowDown") {
      this.activeRowIndex++;
      this.render();
    } else if (event.key === "ArrowUp") {
      this.activeRowIndex--;
      this.render();
    }
  }

  startEdit(rowId, key) {
    const row = this.store.rows.find(r => r.id === rowId);
    if (!row) return;
    this.editing = { rowId, key, originalValue: row[key] };
    this.render();
  }

  exportCSV() {
    // BUG: exports store.rows instead of visible filtered+sorted rows
    return toCSV(this.store.columns, this.store.rows);
  }
}

module.exports = { DataGrid };
""",
    "tests/smoke.test.js": """const test = require("node:test");
const assert = require("node:assert/strict");
const { JSDOM } = require("jsdom");
const { GridStore } = require("../src/store");
const { DataGrid } = require("../src/grid");

test("renders initial rows", () => {
  const dom = new JSDOM("<div id='app'></div>");
  const store = new GridStore([{ key: "name", label: "Name" }], [{ id: 1, name: "Alice" }]);
  const grid = new DataGrid(dom.window.document.getElementById("app"), store);
  assert.equal(dom.window.document.querySelectorAll("tbody tr").length, 1);
});
""",
}

FE1_PROMPT = """Fix all bugs and implement the missing features in this multi-file JS Data Grid (`src/store.js`, `src/grid.js`, `src/csv.js`):

1. **Non-destructive filtering (`GridStore`):** `getVisibleRows()` must NEVER mutate `this.rows`. Clearing a filter (`setFilter(k, "")` or `null`) must restore all original rows. Clone `initialRows` safely on construction so external mutation doesn't corrupt the store.
2. **Typed, stable sorting with nulls-last (`GridStore`):**
   - If a column has `type: "number"` (or both compared values are finite numbers), sort numerically (`20 < 100`), NOT lexicographically.
   - `null` and `undefined` values MUST always sort LAST regardless of whether `sortDir` is `"asc"` or `"desc"`.
   - Ties must preserve original row order (stable sort).
3. **Undo/Redo correctness (`GridStore`):** Calling `editCell` after an `undo()` must clear `redoStack`.
4. **Shift+Click range selection & `selectAllVisible()` (`GridStore`):**
   - `selectRow(rowId, { shiftKey })`: when `shiftKey` is true and `lastSelectedId` is in the current visible rows, select all visible rows inclusively between `lastSelectedId` and `rowId` (adding to selection). Without `shiftKey`, select only `rowId` and update `lastSelectedId`.
   - `selectAllVisible()` selects all currently visible (filtered) row IDs (and does not include filtered-out rows).
5. **Keyboard navigation & inline editing (`DataGrid`):**
   - `ArrowDown` / `ArrowUp` must clamp `activeRowIndex` within `[0, max(0, visibleRows.length - 1)]`.
   - When `this.editing` is active: pressing `Enter` commits the current `<input>` value via `store.editCell(...)` (converting to `Number` if column `type === "number"` and non-empty), clears `this.editing`, and re-renders. Pressing `Escape` cancels editing without calling `editCell`, clears `this.editing`, and re-renders.
6. **RFC 4180 CSV export (`src/csv.js` & `DataGrid.exportCSV`):**
   - Quote any cell/header containing `,`, `"`, `\\n`, or `\\r`, doubling internal `"` as `""`.
   - `DataGrid.exportCSV()` must export `this.store.getVisibleRows()` (respecting active filters and sort order).

Verify with `node --test` before finishing."""

FE1_HIDDEN_TESTS = """const test = require("node:test");
const assert = require("node:assert/strict");
const { JSDOM } = require("jsdom");
const { GridStore } = require("../src/store");
const { DataGrid } = require("../src/grid");
const { toCSV } = require("../src/csv");

const COLS = [
  { key: "name", label: "Name" },
  { key: "age", label: "Age", type: "number" },
  { key: "dept", label: "Dept" },
];

const ROWS = [
  { id: 1, name: "Charlie", age: 100, dept: "Eng" },
  { id: 2, name: "Alice", age: 20, dept: "Eng" },
  { id: 3, name: "Bob", age: null, dept: "Sales" },
  { id: 4, name: "Dana", age: 20, dept: "Sales" },
  { id: 5, name: "Eve", age: 5, dept: "Eng" },
];

test("filter is non-destructive and restores rows", () => {
  const s = new GridStore(COLS, ROWS);
  s.setFilter("dept", "eng");
  assert.equal(s.getVisibleRows().length, 3);
  s.setFilter("dept", "");
  assert.equal(s.getVisibleRows().length, 5);
});

test("numeric sort and nulls always last asc/desc", () => {
  const s = new GridStore(COLS, ROWS);
  s.setSort("age", "asc");
  assert.deepEqual(s.getVisibleRows().map(r => r.id), [5, 2, 4, 1, 3]);
  s.setSort("age", "desc");
  assert.deepEqual(s.getVisibleRows().map(r => r.id), [1, 2, 4, 5, 3]);
});

test("undo redo clears redo branch on new edit", () => {
  const s = new GridStore(COLS, ROWS);
  s.editCell(1, "name", "C1");
  s.editCell(1, "name", "C2");
  assert.equal(s.undo(), true);
  assert.equal(s.rows.find(r => r.id === 1).name, "C1");
  s.editCell(1, "name", "C3");
  assert.equal(s.redo(), false);
  assert.equal(s.rows.find(r => r.id === 1).name, "C3");
});

test("shift-click range selection and selectAllVisible", () => {
  const s = new GridStore(COLS, ROWS);
  s.setFilter("dept", "eng"); // visible: 1, 2, 5
  s.selectRow(1);
  s.selectRow(5, { shiftKey: true });
  assert.deepEqual([...s.selectedIds].sort(), [1, 2, 5]);
  s.selectedIds.clear();
  s.selectAllVisible();
  assert.deepEqual([...s.selectedIds].sort(), [1, 2, 5]);
});

test("keyboard clamping and inline edit Enter/Escape", () => {
  const dom = new JSDOM("<div id='app'></div>");
  const s = new GridStore(COLS, ROWS);
  s.setFilter("dept", "sales"); // 2 rows: id 3, 4
  const grid = new DataGrid(dom.window.document.getElementById("app"), s);
  grid.handleKeyDown({ key: "ArrowUp" });
  assert.equal(grid.activeRowIndex, 0);
  grid.handleKeyDown({ key: "ArrowDown" });
  grid.handleKeyDown({ key: "ArrowDown" });
  grid.handleKeyDown({ key: "ArrowDown" });
  assert.equal(grid.activeRowIndex, 1);

  // Start edit and cancel with Escape
  grid.startEdit(4, "age");
  let inp = dom.window.document.querySelector("input");
  assert.ok(inp);
  inp.value = "99";
  grid.handleKeyDown({ key: "Escape" });
  assert.equal(grid.editing, null);
  assert.equal(s.rows.find(r => r.id === 4).age, 20);

  // Start edit and commit with Enter
  grid.startEdit(4, "age");
  inp = dom.window.document.querySelector("input");
  inp.value = "42";
  grid.handleKeyDown({ key: "Enter" });
  assert.equal(grid.editing, null);
  assert.equal(s.rows.find(r => r.id === 4).age, 42);
});

test("RFC 4180 CSV quoting and filtered export", () => {
  const csv = toCSV(
    [{ key: "a", label: 'Col, "1"' }, { key: "b", label: "B" }],
    [{ a: 'hello, "world"', b: "line1\\nline2" }]
  );
  const expectedCsv = ['"Col, ""1""' + '",B', '"hello, ""world""' + '","line1\\nline2"'].join("\\n");
  assert.equal(csv, expectedCsv);

  const dom = new JSDOM("<div id='app'></div>");
  const s = new GridStore(COLS, ROWS);
  s.setFilter("dept", "sales");
  s.setSort("age", "asc"); // id 4 (20), then id 3 (null)
  const grid = new DataGrid(dom.window.document.getElementById("app"), s);
  const lines = grid.exportCSV().split("\\n");
  assert.equal(lines.length, 3);
  assert.ok(lines[1].startsWith("Dana,20,Sales"));
  assert.ok(lines[2].startsWith("Bob,,Sales"));
});
"""

AGENTIC_FRONTEND_TASKS["fe_datagrid"] = {
    "id": "fe_datagrid",
    "domain": "frontend",
    "kind": "agentic",
    "files": FE1_FILES,
    "prompt": FE1_PROMPT,
    "hidden_test_path": "tests/hidden_grid.test.js",
    "hidden_test_content": FE1_HIDDEN_TESTS,
    "grade_cmd": "node --test tests/hidden_grid.test.js",
}

# ============================================================================
# FE-2: Optimistic State Store & Form UI with Out-of-Order Sync & Rollback
# ============================================================================
FE2_FILES = {
    "README.md": "# Optimistic Store & Form UI\nRun `node --test tests/smoke.test.js`.\n",
    "src/store.js": """class OptimisticStore {
  constructor(initialData, apiSave) {
    this.confirmed = { ...initialData };
    this.state = { ...initialData };
    this.apiSave = apiSave; // async (patch, meta) => serverFullState
    this.pending = [];
    this.isDirty = false;
    this.listeners = new Set();
  }

  subscribe(fn) {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  }

  _emit() {
    for (const fn of this.listeners) fn(this.getSnapshot());
  }

  getSnapshot() {
    return { state: { ...this.state }, confirmed: { ...this.confirmed }, isDirty: this.isDirty, pendingCount: this.pending.length };
  }

  async mutate(patch) {
    const prev = { ...this.state };
    this.state = { ...this.state, ...patch };
    this.isDirty = true; // BUG: never checks if state equals confirmed!
    const entry = { patch };
    this.pending.push(entry);
    this._emit();
    try {
      const serverState = await this.apiSave(patch);
      // BUG: out-of-order server response overwrites newer optimistic edits!
      this.confirmed = { ...serverState };
      this.state = { ...serverState };
      this.pending = this.pending.filter(p => p !== entry);
      this._emit();
      return serverState;
    } catch (err) {
      // BUG: naive rollback to `prev` clobbers newer in-flight mutations!
      this.pending = this.pending.filter(p => p !== entry);
      this.state = prev;
      this._emit();
      throw err;
    }
  }
}

module.exports = { OptimisticStore };
""",
    "src/form.js": """class BoundForm {
  constructor(container, store, asyncValidator) {
    this.container = container;
    this.store = store;
    this.asyncValidator = asyncValidator; // async (field, value) => string|null (error message)
    this.errors = {};
    this._setup();
  }

  _setup() {
    const doc = this.container.ownerDocument;
    this.container.innerHTML = "";
    this.inputs = {};
    this.errorEls = {};
    for (const key of Object.keys(this.store.state)) {
      const wrap = doc.createElement("div");
      const inp = doc.createElement("input");
      inp.name = key;
      inp.id = `field-${key}`;
      inp.value = this.store.state[key] ?? "";
      const err = doc.createElement("span");
      err.id = `err-${key}`;
      err.className = "error";
      wrap.appendChild(inp);
      wrap.appendChild(err);
      this.container.appendChild(wrap);
      this.inputs[key] = inp;
      this.errorEls[key] = err;
    }
    this.unsub = this.store.subscribe(() => this.syncDOM());
  }

  syncDOM() {
    // BUG: recreates innerHTML? No, updates values, but doesn't update aria-invalid/aria-describedby or preserve focus when unchanged
    for (const [k, inp] of Object.entries(this.inputs)) {
      inp.value = this.store.state[k] ?? "";
    }
  }

  async validateField(field, value) {
    // BUG: race condition! Slow earlier validation overwrites newer validation result
    const msg = await this.asyncValidator(field, value);
    this.errors[field] = msg;
    this.errorEls[field].textContent = msg || "";
  }

  destroy() {
    if (this.unsub) this.unsub();
  }
}

module.exports = { BoundForm };
""",
    "tests/smoke.test.js": """const test = require("node:test");
const assert = require("node:assert/strict");
const { OptimisticStore } = require("../src/store");

test("basic optimistic mutate", async () => {
  const s = new OptimisticStore({ name: "A" }, async (p) => ({ name: p.name }));
  await s.mutate({ name: "B" });
  assert.equal(s.getSnapshot().state.name, "B");
});
""",
}

FE2_PROMPT = """Fix all concurrency, rollback, dirty-tracking, and DOM/ARIA bugs in this frontend optimistic store & form UI (`src/store.js`, `src/form.js`):

1. **Rebase-based Optimistic State (`OptimisticStore`):**
   - Assign each `mutate(patch)` a monotonically increasing `seq` number.
   - Recompute `this.state` deterministically as: start from `this.confirmed`, then apply all remaining `this.pending` patches in `seq` order!
   - **Out-of-order server responses:** Only update `this.confirmed` from a resolved response if its `seq` is greater than the highest confirmed `seq` seen so far (ignore stale older server responses for `confirmed`, while still removing the completed entry from `pending` and recomputing `state`).
   - **Clean rollback without clobbering concurrent mutations:** If mutation #1 fails while mutation #2 is still pending (or already succeeded), removing #1 from `pending` and rebasing remaining pending mutations on top of `this.confirmed` must preserve #2's changes!
2. **Accurate `isDirty` tracking (`OptimisticStore`):**
   - `isDirty` must be `true` if and only if `this.state` differs (shallow key/value equality) from `this.confirmed`! If a user changes a field and changes it back to the confirmed value, `isDirty` must become `false`.
3. **Race-free async field validation & ARIA attributes (`BoundForm`):**
   - Track per-field validation request sequence numbers so a slow earlier `validateField(field, oldVal)` NEVER overwrites the result of a newer `validateField(field, newVal)`.
   - When a field has an error message, set `input.setAttribute("aria-invalid", "true")` and `input.setAttribute("aria-describedby", "err-" + field)` and populate `errorEl.textContent`. When valid (`null`/`""`), set `aria-invalid` to `"false"` (or remove it), remove `aria-describedby`, and clear `errorEl.textContent`.
   - `syncDOM()` must only assign `inp.value` when it actually differs from `String(this.store.state[k] ?? "")` so active focus/selection isn't unnecessarily clobbered.

Verify with `node --test` before finishing."""

FE2_HIDDEN_TESTS = """const test = require("node:test");
const assert = require("node:assert/strict");
const { JSDOM } = require("jsdom");
const { OptimisticStore } = require("../src/store");
const { BoundForm } = require("../src/form");

function deferred() {
  let resolve, reject;
  const promise = new Promise((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

test("out-of-order server responses do not clobber newer state", async () => {
  const d1 = deferred(), d2 = deferred();
  let call = 0;
  const store = new OptimisticStore({ title: "init", count: 0 }, () => (++call === 1 ? d1.promise : d2.promise));

  const p1 = store.mutate({ title: "first" });
  const p2 = store.mutate({ title: "second" });
  assert.equal(store.getSnapshot().state.title, "second");

  // p2 resolves first!
  d2.resolve({ title: "second", count: 2 });
  await p2;
  assert.equal(store.getSnapshot().state.title, "second");
  assert.equal(store.getSnapshot().confirmed.title, "second");

  // Stale p1 resolves later! Must NOT overwrite confirmed or state!
  d1.resolve({ title: "first", count: 1 });
  await p1;
  assert.equal(store.getSnapshot().confirmed.title, "second");
  assert.equal(store.getSnapshot().state.title, "second");
  assert.equal(store.getSnapshot().isDirty, false);
});

test("failed earlier mutation rolls back without clobbering newer pending mutation", async () => {
  const d1 = deferred(), d2 = deferred();
  let call = 0;
  const store = new OptimisticStore({ a: 1, b: 2 }, () => (++call === 1 ? d1.promise : d2.promise));

  const p1 = store.mutate({ a: 10 });
  const p2 = store.mutate({ b: 20 });
  assert.deepEqual(store.getSnapshot().state, { a: 10, b: 20 });

  d1.reject(new Error("boom"));
  await assert.rejects(p1);
  // a rolled back to 1, b MUST stay 20!
  assert.deepEqual(store.getSnapshot().state, { a: 1, b: 20 });
  assert.equal(store.getSnapshot().isDirty, true);

  d2.resolve({ a: 1, b: 20 });
  await p2;
  assert.deepEqual(store.getSnapshot().state, { a: 1, b: 20 });
  assert.equal(store.getSnapshot().isDirty, false);
});

test("isDirty resets to false when reverted to confirmed value", async () => {
  const d1 = deferred(), d2 = deferred();
  let call = 0;
  const store = new OptimisticStore({ x: "orig" }, () => (++call === 1 ? d1.promise : d2.promise));
  const p1 = store.mutate({ x: "changed" });
  assert.equal(store.getSnapshot().isDirty, true);
  const p2 = store.mutate({ x: "orig" });
  assert.equal(store.getSnapshot().isDirty, false);
  d1.resolve({ x: "changed" });
  d2.resolve({ x: "orig" });
  await Promise.all([p1, p2]);
  assert.equal(store.getSnapshot().isDirty, false);
});

test("async validation race condition and ARIA attributes", async () => {
  const dom = new JSDOM("<div id='f'></div>");
  const store = new OptimisticStore({ email: "" }, async (p) => p);
  const dOld = deferred(), dNew = deferred();
  let n = 0;
  const form = new BoundForm(dom.window.document.getElementById("f"), store, () => (++n === 1 ? dOld.promise : dNew.promise));

  const v1 = form.validateField("email", "bad");
  const v2 = form.validateField("email", "good@example.com");

  // Newer finishes first (valid)
  dNew.resolve(null);
  await v2;
  assert.equal(form.errorEls.email.textContent, "");
  assert.ok(form.inputs.email.getAttribute("aria-invalid") !== "true");

  // Stale older finishes later (invalid) -> MUST BE IGNORED
  dOld.resolve("Invalid email");
  await v1;
  assert.equal(form.errorEls.email.textContent, "");
  assert.ok(form.inputs.email.getAttribute("aria-invalid") !== "true");

  // Now an actual error sets ARIA properly
  const form2 = new BoundForm(dom.window.document.getElementById("f"), store, async () => "Required");
  await form2.validateField("email", "");
  assert.equal(form2.inputs.email.getAttribute("aria-invalid"), "true");
  assert.equal(form2.inputs.email.getAttribute("aria-describedby"), "err-email");
  assert.equal(form2.errorEls.email.textContent, "Required");
});
"""

AGENTIC_FRONTEND_TASKS["fe_optimistic_store"] = {
    "id": "fe_optimistic_store",
    "domain": "frontend",
    "kind": "agentic",
    "files": FE2_FILES,
    "prompt": FE2_PROMPT,
    "hidden_test_path": "tests/hidden_store.test.js",
    "hidden_test_content": FE2_HIDDEN_TESTS,
    "grade_cmd": "node --test tests/hidden_store.test.js",
}

# ============================================================================
# FE-3: Accessible Command Palette / Async Combobox (JSDOM + XSS + Race + ARIA)
# ============================================================================
FE3_FILES = {
    "README.md": "# Accessible Command Palette\nRun `node --test tests/smoke.test.js`.\n",
    "src/fuzzy.js": """// BUG: poor ranking (prefix not prioritized) & XSS in highlight!
function fuzzyScore(query, text) {
  if (!query) return 1;
  const q = query.toLowerCase();
  const t = text.toLowerCase();
  let qi = 0;
  for (let i = 0; i < t.length && qi < q.length; i++) {
    if (t[i] === q[qi]) qi++;
  }
  return qi === q.length ? 1 : 0;
}

function highlightHTML(query, text) {
  if (!query) return text; // BUG: unescaped HTML (XSS!)
  const re = new RegExp(`(${query})`, "ig"); // BUG: unescaped regex & unescaped HTML
  return text.replace(re, "<mark>$1</mark>");
}

module.exports = { fuzzyScore, highlightHTML };
""",
    "src/palette.js": """const { fuzzyScore, highlightHTML } = require("./fuzzy");

class CommandPalette {
  constructor({ container, trigger, fetchItems, storage = null, onSelect = () => {} }) {
    this.container = container;
    this.trigger = trigger;
    this.fetchItems = fetchItems; // async (query, { signal }) => [{ id, label, disabled? }]
    this.storage = storage; // optional { getItem(k), setItem(k, v) }
    this.onSelect = onSelect;
    this.isOpen = false;
    this.items = [];
    this.activeIndex = -1;
    this._setup();
  }

  _setup() {
    const doc = this.container.ownerDocument;
    this.container.innerHTML = "";
    this.input = doc.createElement("input");
    this.input.setAttribute("role", "combobox");
    this.input.setAttribute("aria-expanded", "false");
    this.list = doc.createElement("ul");
    this.list.setAttribute("role", "listbox");
    this.list.id = "palette-listbox";
    this.input.setAttribute("aria-controls", this.list.id);
    this.container.appendChild(this.input);
    this.container.appendChild(this.list);
  }

  async open() {
    this.isOpen = true;
    this.input.setAttribute("aria-expanded", "true");
    await this.search("");
  }

  close() {
    this.isOpen = false;
    this.input.setAttribute("aria-expanded", "false");
    // BUG: forgets to restore focus to this.trigger and clear aria-activedescendant
  }

  async search(query) {
    // BUG: no AbortController, no sequence guard -> race condition!
    const raw = await this.fetchItems(query, {});
    this.items = raw.filter(it => fuzzyScore(query, it.label) > 0);
    this.activeIndex = this.items.length ? 0 : -1;
    this.renderList(query);
  }

  renderList(query = "") {
    const doc = this.container.ownerDocument;
    this.list.innerHTML = "";
    this.items.forEach((it, idx) => {
      const li = doc.createElement("li");
      li.id = `opt-${it.id}`;
      li.setAttribute("role", "option");
      if (it.disabled) li.setAttribute("aria-disabled", "true");
      if (idx === this.activeIndex) li.setAttribute("aria-selected", "true");
      li.innerHTML = highlightHTML(query, it.label);
      this.list.appendChild(li);
    });
  }

  handleKeyDown(e) {
    // BUG: doesn't skip disabled items, no Home/End, doesn't update aria-activedescendant, no Enter/Escape
    if (e.key === "ArrowDown") {
      this.activeIndex = (this.activeIndex + 1) % Math.max(1, this.items.length);
      this.renderList(this.input.value);
    }
  }
}

module.exports = { CommandPalette };
""",
    "tests/smoke.test.js": """const test = require("node:test");
const assert = require("node:assert/strict");
const { JSDOM } = require("jsdom");
const { CommandPalette } = require("../src/palette");

test("opens and renders items", async () => {
  const dom = new JSDOM("<button id='t'>Open</button><div id='p'></div>");
  const pal = new CommandPalette({
    container: dom.window.document.getElementById("p"),
    trigger: dom.window.document.getElementById("t"),
    fetchItems: async () => [{ id: "1", label: "Save File" }],
  });
  await pal.open();
  assert.equal(dom.window.document.querySelectorAll("li").length, 1);
});
""",
}

FE3_PROMPT = """Fix all bugs and implement the missing features in this accessible Command Palette (`src/fuzzy.js`, `src/palette.js`):

1. **Safe Fuzzy Ranking & XSS-Free Highlighting (`src/fuzzy.js`):**
   - `fuzzyScore(query, text)`: must rank exact match > prefix match > contiguous substring / word-boundary match > scattered subsequence match > 0 (no match).
   - `highlightHTML(query, text)`: MUST HTML-escape `&`, `<`, `>`, `"`, `'` in `text` so untrusted labels like `<img src=x onerror=alert(1)>` NEVER inject HTML tags or scripts, while safely wrapping matched characters/substrings in `<mark>...</mark>` without throwing on regex metacharacters like `(`, `[`, `*`, `+`, `?`.
2. **Async Search Race-Condition Prevention (`CommandPalette.search`):**
   - Abort any previous in-flight `fetchItems` call using an `AbortController` (passing `{ signal }` to `fetchItems`).
   - Also track a monotonic search sequence ID so even if a `fetchItems` implementation ignores `signal`, a stale older promise resolving later NEVER overwrites newer results or re-renders stale items.
   - Sort returned matching items by descending `fuzzyScore(query, item.label)`.
3. **Full Keyboard Navigation & ARIA (`CommandPalette`):**
   - Set initial `activeIndex` to the first non-disabled item (or `-1` if none).
   - `ArrowDown` / `ArrowUp`: move to next/previous **non-disabled** item (wrapping around).
   - `Home` / `End`: jump to first / last **non-disabled** item.
   - Always synchronize `this.input.setAttribute("aria-activedescendant", "opt-" + activeItem.id)` when `activeIndex >= 0`, and remove the attribute when `activeIndex < 0` or closed.
   - `Enter`: if active item exists and is not disabled, execute `this.onSelect(activeItem)`, record it in recents, and close.
   - `Escape`: close the palette and restore focus to `this.trigger` (call `this.trigger.focus()` if present).
4. **Recent Items Pinning (`storage`):**
   - When an item is selected, store its `id` at the front of a recents list (max 5 unique IDs, most-recent first; persist as JSON under key `"palette_recents"` if `this.storage` is provided).
   - When `search("")` (empty query) runs, pin matching recent items to the top of `this.items` in recency order, deduplicated against the rest of the list.

Verify with `node --test` before finishing."""

FE3_HIDDEN_TESTS = """const test = require("node:test");
const assert = require("node:assert/strict");
const { JSDOM } = require("jsdom");
const { fuzzyScore, highlightHTML } = require("../src/fuzzy");
const { CommandPalette } = require("../src/palette");

function deferred() {
  let resolve, reject;
  const promise = new Promise((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

test("fuzzyScore ranks prefix over scattered and highlightHTML prevents XSS", () => {
  assert.ok(fuzzyScore("save", "Save File") > fuzzyScore("save", "Some Awesome View Editor"));
  assert.equal(fuzzyScore("xyz", "Save File"), 0);
  const html = highlightHTML("img", '<img src=x onerror="alert(1)">');
  assert.ok(!html.includes("<img"), "XSS tag must be escaped");
  assert.ok(html.includes("&lt;"));
  // Regex metacharacters must not throw
  assert.doesNotThrow(() => highlightHTML("[a+(", "test [a+( ok"));
});

test("async search aborts previous and ignores stale responses", async () => {
  const dom = new JSDOM("<button id='t'>Open</button><div id='p'></div>");
  const d1 = deferred(), d2 = deferred();
  let abortedFirst = false;
  let calls = 0;
  const pal = new CommandPalette({
    container: dom.window.document.getElementById("p"),
    trigger: dom.window.document.getElementById("t"),
    fetchItems: (q, { signal }) => {
      calls++;
      if (calls === 1) {
        if (signal) signal.addEventListener("abort", () => { abortedFirst = true; });
        return d1.promise;
      }
      return d2.promise;
    },
  });
  const p1 = pal.search("old");
  const p2 = pal.search("new");
  assert.equal(abortedFirst, true);
  d2.resolve([{ id: "n1", label: "New Item" }]);
  await p2;
  d1.resolve([{ id: "o1", label: "Old Item" }]);
  await p1;
  assert.deepEqual(pal.items.map(i => i.id), ["n1"]);
});

test("keyboard skips disabled, Home/End, aria-activedescendant, Escape focus", async () => {
  const dom = new JSDOM("<button id='t'>Open</button><div id='p'></div>");
  const trigger = dom.window.document.getElementById("t");
  let selected = null;
  const pal = new CommandPalette({
    container: dom.window.document.getElementById("p"),
    trigger,
    onSelect: (it) => { selected = it; },
    fetchItems: async () => [
      { id: "d1", label: "Disabled First", disabled: true },
      { id: "a", label: "Alpha" },
      { id: "d2", label: "Disabled Mid", disabled: true },
      { id: "b", label: "Beta" },
    ],
  });
  await pal.open();
  assert.equal(pal.activeIndex, 1);
  assert.equal(pal.input.getAttribute("aria-activedescendant"), "opt-a");

  pal.handleKeyDown({ key: "ArrowDown" });
  assert.equal(pal.activeIndex, 3);
  assert.equal(pal.input.getAttribute("aria-activedescendant"), "opt-b");

  pal.handleKeyDown({ key: "ArrowDown" }); // wrap to a
  assert.equal(pal.activeIndex, 1);

  pal.handleKeyDown({ key: "End" });
  assert.equal(pal.activeIndex, 3);
  pal.handleKeyDown({ key: "Home" });
  assert.equal(pal.activeIndex, 1);

  pal.handleKeyDown({ key: "Escape" });
  assert.equal(pal.isOpen, false);
  assert.equal(dom.window.document.activeElement, trigger);
  assert.equal(pal.input.getAttribute("aria-activedescendant"), null);

  await pal.open();
  pal.handleKeyDown({ key: "Enter" });
  assert.equal(selected.id, "a");
});

test("recent items pinned, deduplicated, capped at 5, persisted", async () => {
  const dom = new JSDOM("<button id='t'>Open</button><div id='p'></div>");
  const mem = {};
  const storage = { getItem: k => mem[k] ?? null, setItem: (k, v) => { mem[k] = v; } };
  const all = ["1", "2", "3", "4", "5", "6", "7"].map(id => ({ id, label: `Cmd ${id}` }));
  const pal = new CommandPalette({
    container: dom.window.document.getElementById("p"),
    trigger: dom.window.document.getElementById("t"),
    storage,
    fetchItems: async () => all,
  });
  for (const idx of [6, 5, 4, 3, 2, 1]) { // select 7,6,5,4,3,2 -> recents should be [2,3,4,5,6] (max 5)
    await pal.open();
    pal.activeIndex = pal.items.findIndex(x => x.id === all[idx].id);
    pal.handleKeyDown({ key: "Enter" });
  }
  await pal.open();
  const ids = pal.items.map(x => x.id);
  assert.deepEqual(ids.slice(0, 5), ["2", "3", "4", "5", "6"]);
  assert.equal(new Set(ids).size, 7);
  assert.equal(JSON.parse(mem["palette_recents"]).length, 5);
});
"""

AGENTIC_FRONTEND_TASKS["fe_command_palette"] = {
    "id": "fe_command_palette",
    "domain": "frontend",
    "kind": "agentic",
    "files": FE3_FILES,
    "prompt": FE3_PROMPT,
    "hidden_test_path": "tests/hidden_palette.test.js",
    "hidden_test_content": FE3_HIDDEN_TESTS,
    "grade_cmd": "node --test tests/hidden_palette.test.js",
}
