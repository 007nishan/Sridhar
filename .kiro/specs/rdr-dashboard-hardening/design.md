# Design Document — rdr-dashboard-hardening

## Overview

This document covers the technical design for five hardening areas of the RDR Dashboard Flask application. The changes are surgical — no new DB migrations, no new dependencies beyond the Python standard library, and no changes to auth/login flows.

The five areas are:

1. **SLA Timer Script Deduplication** — Extract all JavaScript from `_filters_and_table.html` into the parent templates (`auditor.html`, `manager.html`) so the timer, pagination, and modal logic execute exactly once per page load.
2. **APScheduler Job Isolation** — Wrap each scheduler job in top-level `try/except` blocks with per-item inner guards so a single failure cannot abort a job loop or propagate to APScheduler.
3. **Centralized Trace Logging** — Introduce `app/logger.py` with two `RotatingFileHandler`-backed loggers, a `TraceFilter` that injects per-request trace IDs, and a `before_request` hook that generates those IDs.
4. **Slack Notification Retry** — Add `_dm_with_retry()` with exponential backoff (2s → 4s → 8s) and replace all `_dm()` call sites.
5. **Pending SLA Spec Bug Fixes** — Fix the manager.html table include placement (P1), Phase 2 SLA deadline reset (P5), upload warning message (P6), and Final Judgement column visibility (P7).

---

## Architecture

The application is a monolithic Flask MVC app. All changes stay within the existing architecture:

```
Browser (Jinja2 HTML + Vanilla JS)
        ↕  HTTP GET / fetch() POST
Flask Application
  ├── app/__init__.py          ← adds before_request trace hook
  ├── app/logger.py            ← NEW: centralized loggers
  ├── app/blueprints/sla.py    ← uses _dm_with_retry, logs SLA actions
  ├── app/blueprints/upload.py ← logs upload events, resets Phase 2 SLA deadline
  ├── app/slack_notify.py      ← adds _dm_with_retry, replaces _dm calls
  ├── app/sla_scheduler.py     ← adds job isolation, timing logs
  └── app/templates/
      ├── dashboard/auditor.html          ← receives Timer_Script block
      ├── dashboard/manager.html          ← receives Timer_Script block, table include fix
      ├── dashboard/_filters_and_table.html ← loses <script>, gains Final Judgement column
      └── upload/index.html               ← updated warning text
```

No new routes, no new models, no new DB migrations.

---

## Components and Interfaces

### 1. SLA Timer Script Deduplication

**Root cause:** `_filters_and_table.html` is included twice in both `auditor.html` and `manager.html` — once with `show_filter_only=true` and once with `show_table_only=true`. Both includes emit the full `<script>` block, producing two competing `setInterval` calls and two `DOMContentLoaded` listeners. The two intervals fight each other and the timer appears frozen.

**Fix:** Remove the entire `<script>` block from `_filters_and_table.html`. Move the consolidated JS into `auditor.html` and `manager.html` respectively, placed at the bottom of `{% block content %}`.

**What moves to parent templates:**
- `updateSlaTimers()` — the single clean timer implementation (see below)
- `setInterval(updateSlaTimers, 1000)` — called exactly once
- `init()`, `filterTable()`, `sortTable()`, `changePageSize()`, `render()`, `resetFilters()`
- `toggleSpanDropdown()`, `updateSpanLabel()`, `selectAllSpans()`, `clearAllSpans()`
- `searchAlias()`, `submitAddAlias()`
- `openTakeActionModal()`, `selectTakeAction()`, `submitTakeAction()`, `closeTakeActionModal()`
- `openReviewModal()`, `closeReviewModal()`, `showApproveEdit()`, `showRejectArea()`, `submitReviewAction()`
- `openModal()`, `closeModal()` (case detail modal)
- `_cellViewer` div creation and its click handler
- `document.addEventListener('DOMContentLoaded', init)` — exactly once

**What stays in `_filters_and_table.html`:**
- All HTML markup: filter bar form, data table, pagination bar
- Take Action modal HTML (`<div id="take-action-modal-bg">`)
- Review modal HTML (`<div id="review-modal-bg">`)
- Add Alias modal HTML (`<div id="add-alias-modal">`)

**Single clean timer implementation:**

```javascript
function updateSlaTimers() {
  const now = Date.now();
  const h3ms = 3 * 3600 * 1000;
  const h6ms = 6 * 3600 * 1000;

  document.querySelectorAll('.sla-timer').forEach(el => {
    const ms = parseInt(el.dataset.slaMs || '0', 10);
    const status = el.dataset.slaStatus || 'pending';
    const isMgr = el.classList.contains('mgr-sla-timer');
    const base = isMgr ? 'sla-timer mgr-sla-timer' : 'sla-timer';

    // Terminal states
    if (status === 'no_action') {
      const tr = el.closest('tr');
      const stage = tr ? tr.dataset.cycleStage : '';
      if (stage && stage.includes('breached')) {
        el.textContent = '🔴 SLA Breached'; el.className = base + ' sla-breached';
      } else {
        el.textContent = '✅ No Action'; el.className = base + ' sla-disposed';
      }
      return;
    }
    if (status === 'sla_breached') {
      el.textContent = '🔴 SLA Breached'; el.className = base + ' sla-breached'; return;
    }
    if (!ms) { el.textContent = '—'; return; }

    const remaining = ms - now;
    if (remaining <= 0) {
      el.textContent = '🔴 SLA Breached'; el.className = base + ' sla-breached'; return;
    }

    const showSec = remaining <= h3ms;
    const totalSec = Math.floor(remaining / 1000);
    const h = Math.floor(totalSec / 3600);
    const m = Math.floor((totalSec % 3600) / 60);
    const s = totalSec % 60;
    const pad = n => String(n).padStart(2, '0');
    let timeStr = showSec ? `${pad(h)}:${pad(m)}:${pad(s)}` : `${pad(h)}:${pad(m)}`;
    if (status === 'appealed' || status === 'reappealed') timeStr = '🔔 ' + timeStr + ' (Mgr)';

    el.textContent = timeStr;
    el.className = base + (remaining <= h3ms ? ' sla-red' : remaining <= h6ms ? ' sla-orange' : '');
  });
}
updateSlaTimers();
setInterval(updateSlaTimers, 1000);
```

**P1 fix (manager.html table include placement):** The `{% set show_table_only = true %}{% include ... %}` block must be placed after the closing `{% endif %}` of the `{% if stats.total == 0 %}...{% else %}...{% endif %}` block that wraps KPIs, charts, and leaderboard. Currently it is placed inside the `{% else %}` branch before the leaderboard `{% endfor %}{% endif %}`, causing the table to render before the leaderboard.

### 2. APScheduler Job Isolation

Each of the four job functions in `sla_scheduler.py` gets:

1. **Top-level `try/except Exception`** wrapping the entire job body — catches any unhandled exception, logs it to `scheduler_logger`, and returns without re-raising.
2. **Per-item inner `try/except`** around each Slack send call — so one failed DM does not abort the loop over remaining auditors/managers.
3. **Job timing** — record `start = datetime.utcnow()` before the job body, `end = datetime.utcnow()` after, log both plus job name and counts to `scheduler_logger`.

Structure for each job:

```python
def run_auditor_reminders(app):
    start = datetime.utcnow()
    success_count = 0
    fail_count = 0
    try:
        with app.app_context():
            # ... job body ...
            for auditor, cases in auditor_6h.items():
                try:
                    success = _dm_with_retry(client, auditor, msg)
                    if success:
                        success_count += 1
                    else:
                        fail_count += 1
                except Exception as e:
                    scheduler_logger.warning(f'[run_auditor_reminders] Per-item error for {auditor}: {e}')
                    fail_count += 1
    except Exception as e:
        scheduler_logger.error(f'[run_auditor_reminders] Job failed: {e}')
    finally:
        end = datetime.utcnow()
        scheduler_logger.info(
            f'[run_auditor_reminders] start={start.isoformat()} end={end.isoformat()} '
            f'success={success_count} fail={fail_count}'
        )
```

The `_run_breach_check` wrapper in `app/__init__.py` also gets a top-level `try/except`.

### 3. Logger Module (`app/logger.py`)

New file providing two named loggers:

- `app_logger` — writes to `logs/app.log`, used by blueprints and `slack_notify.py`
- `scheduler_logger` — writes to `logs/scheduler.log`, used exclusively by `sla_scheduler.py`

Both use a `RotatingFileHandler` (10 MB, 5 backups) and a shared `TraceFilter`.

**`TraceFilter`** reads `g.trace_id` from Flask's application context. Outside a request context (scheduler jobs), it falls back to the string `'scheduler'`.

**Log format:** `[YYYY-MM-DD HH:MM:SS] [TRACE_ID] [LEVEL] [module] message`

```python
_fmt = logging.Formatter(
    '[%(asctime)s] [%(trace_id)s] [%(levelname)s] [%(module)s] %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
```

**`before_request` hook** in `app/__init__.py`:

```python
import uuid
from flask import g

@app.before_request
def _set_trace_id():
    g.trace_id = str(uuid.uuid4())[:8]
```

**Logging call sites added:**
- `sla.py` — INFO on every auditor/manager action: `action_type`, `case_id`, `current_user.username`
- `upload.py` — INFO on successful upload: `filename`, `row_count`, `auditor_count`, `duplicate_count`
- `slack_notify.py` — INFO on successful DM, WARNING on each retry, ERROR on exhausted retries

### 4. Slack Retry (`_dm_with_retry`)

New function in `app/slack_notify.py`:

```python
import time as _time

def _dm_with_retry(client, alias, text, max_retries=3):
    delays = [2, 4, 8]
    for attempt in range(max_retries):
        success = _dm(client, alias, text)
        if success:
            app_logger.info(f'[Slack] DM sent to {alias} on attempt {attempt + 1}')
            return True
        wait = delays[attempt] if attempt < len(delays) else 8
        app_logger.warning(f'[Slack] Retry {attempt + 1}/{max_retries} for {alias} in {wait}s')
        _time.sleep(wait)
    app_logger.error(f'[Slack] All {max_retries} retries failed for {alias}')
    return False
```

All call sites of `_dm(client, alias, msg)` in `slack_notify.py` and `sla.py` are replaced with `_dm_with_retry(client, alias, msg)`. The original `_dm()` function is kept as the underlying single-attempt implementation.

### 5. Pending Bug Fixes

**P5 — Phase 2 SLA deadline reset:**

In `upload.py`, `_stream_parse_and_insert()`, after the upsert block for an existing case, add:

```python
# Reset SLA deadline for Phase 2 upserts (open cases only)
lc_check = CaseLifecycle.query.filter_by(
    address_id=address_id,
    audit_date=audit_date,
    auditor_login=auditor
).first()
if row_phase == 'phase2' and existing and not (lc_check and lc_check.is_closed):
    existing.sla_deadline = upload_obj.uploaded_at + timedelta(hours=48)
    existing.sla_status = 'pending'
```

In `_upsert_lifecycle()`, when promoting `phase1 → phase2`, also update the `RevertCase.sla_deadline`:

```python
if lc.current_phase == 'phase1' and row_phase == 'phase2':
    lc.current_phase = 'phase2'
    lc.phase2_upload_id = upload_id
    lc.phase2_sla_deadline = sla_deadline
    # Also reset the RevertCase deadline
    rc = RevertCase.query.get(revert_case_id)
    if rc:
        rc.sla_deadline = sla_deadline
        rc.sla_status = 'pending'
```

**P6 — Upload warning message:**

In `upload/index.html`, replace any text saying "Previous data is replaced" or "replaces active dataset" with:
> "New cases are added, existing cases are updated, and duplicates are skipped."

**P7 — Final Judgement column:**

In `_filters_and_table.html`, add a `<th>` and `<td>` for "Final Judgement" as a fixed column in the SLA cycle columns group, after the "Manager Decision" column:

```html
{# thead #}
<th style="min-width:160px;white-space:nowrap">Final Judgement</th>

{# tbody #}
<td onclick="event.stopPropagation()" style="white-space:nowrap">
  {% if lc and lc.final_judgement %}
    {{ lc.final_judgement }}
  {% else %}
    —
  {% endif %}
</td>
```

This column is hardcoded in the partial and does not depend on `visible_cols` or `ColumnConfig`.

---

## Data Models

No new models or migrations. The existing models are used as-is:

- `RevertCase.sla_deadline` — reset on Phase 2 upload (P5)
- `RevertCase.sla_status` — reset to `'pending'` on Phase 2 upload (P5)
- `CaseLifecycle.final_judgement` — surfaced in the new Final Judgement column (P7)
- `CaseLifecycle.is_closed` — guards the Phase 2 SLA reset (P5)

The `logs/` directory is created at runtime by `app/logger.py` using `os.makedirs(LOG_DIR, exist_ok=True)`. It is added to `.gitignore`.

---

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

The `updateSlaTimers` function and the `_dm_with_retry` function are pure or near-pure functions with clear input/output behavior and large input spaces. Property-based testing is appropriate for these. The scheduler job isolation, logging format, and Phase 2 SLA reset also have universal properties worth testing.

### Property 1: SLA timer displays HH:MM for pending cases with >6h remaining

*For any* remaining time in milliseconds that is greater than 6 hours (> 21,600,000 ms) and a `sla_status` of `'pending'`, the `updateSlaTimers` function SHALL produce a display string matching the pattern `HH:MM` (no seconds component) and SHALL apply no color class (`sla-red` or `sla-orange`).

**Validates: Requirements 1.6**

### Property 2: SLA timer displays HH:MM:SS with sla-red for pending cases with ≤3h remaining

*For any* remaining time in milliseconds that is greater than 0 and at most 3 hours (≤ 10,800,000 ms) and a `sla_status` of `'pending'`, the `updateSlaTimers` function SHALL produce a display string matching the pattern `HH:MM:SS` (with seconds) and SHALL apply the `sla-red` CSS class.

**Validates: Requirements 1.7**

### Property 3: SLA timer displays HH:MM with sla-orange for pending cases with 3h < remaining ≤ 6h

*For any* remaining time in milliseconds strictly greater than 3 hours and at most 6 hours and a `sla_status` of `'pending'`, the `updateSlaTimers` function SHALL produce a display string matching the pattern `HH:MM` and SHALL apply the `sla-orange` CSS class.

**Validates: Requirements 1.8**

### Property 4: SLA timer prefixes 🔔 and suffixes (Mgr) for appealed/reappealed status

*For any* remaining time greater than 0 and a `sla_status` of `'appealed'` or `'reappealed'`, the `updateSlaTimers` function SHALL produce a display string that starts with `'🔔 '` and ends with `' (Mgr)'`, with the time portion following the same color-threshold rules as Properties 1–3.

**Validates: Requirements 1.9**

### Property 5: Scheduler job loop continues after individual DM failure

*For any* list of N auditors (or managers) where a subset of DM sends fail, the scheduler job SHALL process all N items and the count of successful sends plus failed sends SHALL equal N. No exception SHALL propagate out of the job function.

**Validates: Requirements 2.2, 2.3, 2.4**

### Property 6: Scheduler job always writes a structured log entry

*For any* scheduler job execution (whether it succeeds, partially fails, or fully fails), the `scheduler_logger` SHALL emit exactly one log entry containing the job name, a start timestamp, an end timestamp, and numeric success/failure counts.

**Validates: Requirements 2.6**

### Property 7: Log format matches the required pattern for any message

*For any* log message string logged via `app_logger` or `scheduler_logger`, the resulting log line SHALL match the pattern `[YYYY-MM-DD HH:MM:SS] [TRACE_ID] [LEVEL] [module] message` where `TRACE_ID` is either an 8-character hex string (during a request) or the literal string `scheduler` (outside a request).

**Validates: Requirements 3.5, 3.7, 3.8**

### Property 8: _dm_with_retry stops on first success and returns True

*For any* attempt index K (1 ≤ K ≤ max_retries) where `_dm()` succeeds, `_dm_with_retry` SHALL return `True` and SHALL have called `_dm()` exactly K times (no further attempts after success).

**Validates: Requirements 4.5**

### Property 9: _dm_with_retry uses correct exponential backoff delays

*For any* sequence of consecutive failures followed by either a success or exhaustion, the sleep durations between attempts SHALL be exactly [2, 4, 8] seconds for attempts 1→2, 2→3, and 3→4 respectively.

**Validates: Requirements 4.2, 4.3, 4.4**

### Property 10: Phase 2 upload resets sla_deadline to upload_time + 48h for open cases

*For any* Phase 2 upload event with an existing open `RevertCase` (where `CaseLifecycle.is_closed` is `False`), the `sla_deadline` on that `RevertCase` after processing SHALL equal `upload_obj.uploaded_at + timedelta(hours=48)`, regardless of the previous `sla_deadline` value.

**Validates: Requirements 5.3, 5.4, 5.5**

### Property 11: Final Judgement cell reflects lifecycle.final_judgement for any case

*For any* case row rendered in the data table where a `CaseLifecycle` entry exists in `lifecycle_map`, the "Final Judgement" cell SHALL display the value of `lifecycle.final_judgement` if non-empty, or `'—'` if null/empty. For cases with no lifecycle entry, the cell SHALL always display `'—'`.

**Validates: Requirements 5.10, 5.11**

---

## Error Handling

### SLA Timer (JS)
- If `data-sla-ms` is missing or `0`, display `'—'` (no crash).
- If `remaining <= 0` for a pending case, display `'🔴 SLA Breached'` (graceful expiry).
- The timer function is wrapped in `document.querySelectorAll` iteration — a single malformed element does not break the loop.

### APScheduler Jobs
- Top-level `try/except Exception` in each job function prevents propagation to APScheduler.
- Per-item `try/except` around each Slack send prevents one failure from aborting the loop.
- DB `session.rollback()` is called in the `except` branch of any DB operation that fails.
- If the Slack client is `None` (token not configured), jobs log a warning and return early — no exception.

### Logger Module
- `os.makedirs(LOG_DIR, exist_ok=True)` — safe even if directory already exists.
- `TraceFilter.filter()` wraps `from flask import g` in a `try/except RuntimeError` to handle the case where there is no active application context (scheduler threads).
- If `RotatingFileHandler` cannot write (permissions issue), Python's logging module silently drops the entry — the application continues running.

### Slack Retry
- `_dm_with_retry` never raises — it catches all exceptions inside `_dm()` (which already catches internally) and returns `False` after exhausting retries.
- Callers check the return value and log failures; they do not raise.

### Phase 2 SLA Reset
- The `CaseLifecycle` query before the reset is guarded: if `lc_check` is `None` (no lifecycle yet), the reset still applies (new case being inserted).
- If `lc_check.is_closed` is `True`, the reset is skipped entirely.
- All DB operations are inside the existing commit/rollback cycle in `_stream_parse_and_insert`.

---

## Testing Strategy

### Unit Tests (example-based)

These cover specific scenarios, edge cases, and integration points:

**Timer logic (Python-side, via Jinja2 rendering or JS unit tests):**
- `sla_status='no_action'` with non-breached `cycle_stage` → `'✅ No Action'` + `sla-disposed`
- `sla_status='sla_breached'` → `'🔴 SLA Breached'` + `sla-breached`
- `remaining <= 0` for pending → `'🔴 SLA Breached'` + `sla-breached`
- `data-sla-ms='0'` → `'—'`

**Logger:**
- `logs/` directory is created on import if absent
- `app_logger` has exactly one `RotatingFileHandler` for `app.log`
- `scheduler_logger` has exactly one `RotatingFileHandler` for `scheduler.log`
- `g.trace_id` is set to an 8-character string on each request
- Outside request context, `TraceFilter` returns `'scheduler'`

**Slack retry:**
- First attempt succeeds → returns `True`, `_dm` called once
- All attempts fail → returns `False`, no exception raised
- Correct delays: `time.sleep(2)`, `time.sleep(4)`, `time.sleep(8)` in sequence

**Upload / Phase 2 reset:**
- Closed case (`is_closed=True`) → `sla_deadline` not modified
- Phase 1 case → `sla_deadline` not modified by Phase 2 logic

**UI text:**
- `upload/index.html` contains the exact string "New cases are added, existing cases are updated, and duplicates are skipped."

**Template structure:**
- `_filters_and_table.html` contains no `<script>` tag
- `auditor.html` contains exactly one `setInterval` call
- `manager.html` contains exactly one `setInterval` call
- `_filters_and_table.html` contains a `<th>` with text "Final Judgement"

### Property-Based Tests

Use `hypothesis` (Python) for server-side properties and a JS property testing library (e.g., `fast-check`) for the timer function if a JS test harness is available. Minimum 100 iterations per property.

Each property test is tagged with a comment referencing the design property:
```python
# Feature: rdr-dashboard-hardening, Property 1: SLA timer HH:MM for >6h pending
```

**Property 1 — Timer HH:MM for >6h pending:**
Generate `remaining_ms` in `(21_600_000, 86_400_000]` (6h to 24h), `status='pending'`.
Assert: output matches `r'^\d{2}:\d{2}$'`, no `sla-red` or `sla-orange` class.

**Property 2 — Timer HH:MM:SS with sla-red for ≤3h pending:**
Generate `remaining_ms` in `(0, 10_800_000]` (0 to 3h), `status='pending'`.
Assert: output matches `r'^\d{2}:\d{2}:\d{2}$'`, class contains `sla-red`.

**Property 3 — Timer HH:MM with sla-orange for 3h < remaining ≤ 6h:**
Generate `remaining_ms` in `(10_800_001, 21_600_000]`, `status='pending'`.
Assert: output matches `r'^\d{2}:\d{2}$'`, class contains `sla-orange`.

**Property 4 — Timer 🔔 prefix/suffix for appealed/reappealed:**
Generate `remaining_ms > 0`, `status` in `{'appealed', 'reappealed'}`.
Assert: output starts with `'🔔 '`, ends with `' (Mgr)'`.

**Property 5 — Scheduler loop continues after DM failure:**
Generate a list of N aliases (1–20), a random subset that fails.
Mock `_dm_with_retry` to fail for the failing subset.
Assert: all N items are attempted, `success + fail == N`, no exception raised.

**Property 6 — Scheduler log entry always written:**
Generate any combination of job success/failure.
Assert: `scheduler_logger` emits exactly one entry per job run containing `start=`, `end=`, `success=`, `fail=`.

**Property 7 — Log format matches pattern:**
Generate any string as the log message.
Assert: log line matches `r'^\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\] \[[\w-]+\] \[[\w]+\] \[\w+\] .+$'`.

**Property 8 — _dm_with_retry stops on first success:**
Generate `success_on_attempt` in `{1, 2, 3}`.
Mock `_dm` to fail for attempts < `success_on_attempt`, succeed on `success_on_attempt`.
Assert: `_dm_with_retry` returns `True`, `_dm` called exactly `success_on_attempt` times.

**Property 9 — Exponential backoff delays:**
Generate `num_failures` in `{1, 2, 3}`.
Mock `_dm` to fail `num_failures` times then succeed (or always fail).
Assert: `time.sleep` called with `[2, 4, 8][:num_failures]` in order.

**Property 10 — Phase 2 SLA deadline reset:**
Generate `upload_time` (any datetime), `existing_sla_deadline` (any datetime), `is_closed` in `{False}`.
Assert: after processing, `sla_deadline == upload_time + timedelta(hours=48)`.

**Property 11 — Final Judgement cell:**
Generate a `CaseLifecycle` with any `final_judgement` value (including `None`, `''`, and non-empty strings).
Render the table row.
Assert: cell text equals `final_judgement` if non-empty, else `'—'`.

### Integration Tests

- Upload a Phase 2 Excel file end-to-end and verify `sla_deadline` is updated in the DB.
- Submit an SLA action via the `/sla/action/<id>` endpoint and verify the log entry appears in `logs/app.log`.
- Start the scheduler and verify `logs/scheduler.log` receives entries after a job fires.
- Verify `_dm_with_retry` is called (not `_dm`) by checking the call graph in `slack_notify.py` and `sla.py`.

---

## Additional Features (Phase 2)

### 6. 5-Hour Scheduled CSV Export

**New file:** `app/export_job.py`

```python
import csv, os
from datetime import datetime
from app import db
from app.models import RevertCase, CaseLifecycle
from app.logger import scheduler_logger

EXPORT_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'exports')
EXPORT_COLS = [
    'address_id', 'audit_date', 'auditor_login', 'manager', 'week', 'month',
    'qc2_judgement', 'qc2_reason', 'qc2_sub_reason', 'auditresolution', 'criticality',
    'cycle_stage', 'final_judgement', 'auditor_action_type', 'auditor_action_at',
    'auditor_submitted_remarks', 'manager_action_type', 'manager_action_at',
    'manager_review_remarks', 'manager_rejection_remarks', 'sla_deadline', 'upload_id',
]
FINALIZED_STAGES = {'closed', 'sla_breached', 'reappeal_reviewed', 'appeal_reviewed'}

def run_export_job(app):
    start = datetime.utcnow()
    try:
        with app.app_context():
            os.makedirs(EXPORT_DIR, exist_ok=True)
            cases = RevertCase.query.filter(
                RevertCase.cycle_stage.in_(FINALIZED_STAGES)
            ).all()
            # Build lifecycle map for final_judgement
            lc_map = {}
            if cases:
                lc_rows = CaseLifecycle.query.filter(
                    CaseLifecycle.address_id.in_({c.address_id for c in cases if c.address_id})
                ).all()
                for lc in lc_rows:
                    lc_map[(lc.address_id, lc.audit_date, lc.auditor_login)] = lc

            fname = f'rdr_export_{start.strftime("%Y%m%d_%H%M%S")}.csv'
            fpath = os.path.join(EXPORT_DIR, fname)
            with open(fpath, 'w', newline='', encoding='utf-8') as f:
                w = csv.writer(f)
                w.writerow(EXPORT_COLS)
                for c in cases:
                    lc = lc_map.get((c.address_id, c.audit_date, c.auditor_login))
                    row = []
                    for col in EXPORT_COLS:
                        if col == 'final_judgement':
                            row.append(lc.final_judgement if lc else '')
                        else:
                            val = getattr(c, col, '') or ''
                            row.append(str(val) if val else '')
                    w.writerow(row)
            duration = (datetime.utcnow() - start).total_seconds()
            scheduler_logger.info(
                f'[run_export_job] file={fname} rows={len(cases)} duration={duration:.1f}s'
            )
    except Exception as e:
        scheduler_logger.error(f'[run_export_job] Failed: {e}')
```

Register in `_start_scheduler()`:
```python
scheduler.add_job(
    lambda: run_export_job(app), 'interval', hours=5,
    id='export_job', replace_existing=True
)
```

Add `exports/` to `.gitignore`.

---

### 7. 1-Year Archiving with 11-Month Warning

**New migration:** `migrations/versions/008_archive_warned_at.py`
- Adds `archive_warned_at` (DateTime, nullable) to `upload` table.

**Model change:** `app/models.py` — add `archive_warned_at = db.Column(db.DateTime, nullable=True)` to `Upload`.

**New file:** `app/archiving_job.py`

```python
from datetime import datetime, timedelta
from app import db
from app.models import Upload, RevertCase, CaseLifecycle, CaseVersionHistory, AuditorManagerHistory
from app.logger import scheduler_logger
from app.slack_notify import _dm_with_retry, _get_slack_client

SKIP_MANAGER_ALIASES = ['shobhb', 'sowkatta', 'rchettri']
WARN_DAYS = 335   # ~11 months
DELETE_DAYS = 365  # 1 year

def run_archiving_check(app):
    start = datetime.utcnow()
    warned = 0
    deleted = 0
    try:
        with app.app_context():
            now = datetime.utcnow()
            warn_cutoff = now - timedelta(days=WARN_DAYS)
            delete_cutoff = now - timedelta(days=DELETE_DAYS)

            # 11-month warnings
            uploads_to_warn = Upload.query.filter(
                Upload.uploaded_at <= warn_cutoff,
                Upload.uploaded_at > delete_cutoff,
                Upload.archive_warned_at == None
            ).all()
            if uploads_to_warn:
                client = _get_slack_client()
                for upload in uploads_to_warn:
                    msg = (
                        f"⚠️ *Archive Warning*\n\n"
                        f"Upload `{upload.filename}` (ID {upload.id}, uploaded {upload.uploaded_at.date()}) "
                        f"will be automatically deleted in ~30 days as part of the 1-year data retention policy.\n"
                        f"Row count: {upload.row_count}"
                    )
                    if client:
                        for alias in SKIP_MANAGER_ALIASES:
                            _dm_with_retry(client, alias, msg)
                    upload.archive_warned_at = now
                    warned += 1
                db.session.commit()

            # 12-month deletions
            uploads_to_delete = Upload.query.filter(
                Upload.uploaded_at <= delete_cutoff
            ).all()
            for upload in uploads_to_delete:
                upload_id = upload.id
                CaseVersionHistory.query.filter_by(upload_id=upload_id).delete()
                AuditorManagerHistory.query.filter_by(upload_id=upload_id).delete()
                # CaseLifecycle rows linked to this upload
                CaseLifecycle.query.filter(
                    (CaseLifecycle.phase1_upload_id == upload_id) |
                    (CaseLifecycle.phase2_upload_id == upload_id)
                ).delete(synchronize_session=False)
                RevertCase.query.filter_by(upload_id=upload_id).delete()
                db.session.delete(upload)
                db.session.commit()
                scheduler_logger.info(
                    f'[run_archiving_check] Deleted upload_id={upload_id} filename={upload.filename}'
                )
                deleted += 1
    except Exception as e:
        scheduler_logger.error(f'[run_archiving_check] Failed: {e}')
        db.session.rollback()
    finally:
        scheduler_logger.info(
            f'[run_archiving_check] start={start.isoformat()} warned={warned} deleted={deleted}'
        )
```

Register in `_start_scheduler()`:
```python
scheduler.add_job(
    lambda: run_archiving_check(app), 'interval', hours=24,
    id='archiving_check', replace_existing=True
)
```

---

### 8. Holiday Calendar

**New migration:** `migrations/versions/009_holiday_table.py`
- Creates `holiday` table: `id`, `date` (String 10, unique, indexed), `description` (String 255, nullable), `created_by` (FK user.id), `created_at` (DateTime).

**New model:** `app/models.py`
```python
class Holiday(db.Model):
    __tablename__ = 'holiday'
    id          = db.Column(db.Integer, primary_key=True)
    date        = db.Column(db.String(10), unique=True, index=True, nullable=False)  # YYYY-MM-DD
    description = db.Column(db.String(255), nullable=True)
    created_by  = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    created_at  = db.Column(db.DateTime, default=datetime.utcnow)
    creator     = db.relationship('User', foreign_keys=[created_by])
```

**New blueprint:** `app/blueprints/admin.py` registered at `/admin`

Routes:
- `GET /admin/holidays` — list holidays, render form (skip_manager only)
- `POST /admin/holidays` — add holiday (skip_manager only)
- `POST /admin/holidays/delete/<id>` — delete holiday (skip_manager only)

**Holiday-aware SLA helper** in `app/sla_scheduler.py`:
```python
def _effective_deadline(sla_deadline, uploaded_at, holiday_dates):
    """
    Extend sla_deadline by 48h for each holiday that falls within
    the window [uploaded_at, original sla_deadline].
    """
    if not sla_deadline or not uploaded_at:
        return sla_deadline
    from datetime import timedelta, date
    start_date = uploaded_at.date()
    end_date = sla_deadline.date()
    extension = timedelta(0)
    for hd in holiday_dates:
        try:
            hdate = date.fromisoformat(hd)
            if start_date <= hdate <= end_date:
                extension += timedelta(hours=48)
        except ValueError:
            pass
    return sla_deadline + extension
```

The `sla_breach_check` job loads holidays once at the start:
```python
from app.models import Holiday
holiday_dates = {h.date for h in Holiday.query.all()}
```
Then passes `holiday_dates` to `_effective_deadline()` for each case evaluation.

---

### 9. Abstract Storage Layer

**New file:** `app/storage.py`

```python
import os
from abc import ABC, abstractmethod
from flask import current_app

class StorageBackend(ABC):
    @abstractmethod
    def save(self, filename: str, file_obj) -> str: ...
    @abstractmethod
    def get_path(self, filename: str) -> str: ...
    @abstractmethod
    def delete(self, filename: str) -> None: ...

class LocalStorage(StorageBackend):
    def __init__(self, upload_folder: str):
        self.folder = upload_folder

    def save(self, filename: str, file_obj) -> str:
        path = os.path.join(self.folder, filename)
        file_obj.save(path)
        return path

    def get_path(self, filename: str) -> str:
        return os.path.join(self.folder, filename)

    def delete(self, filename: str) -> None:
        try:
            os.remove(os.path.join(self.folder, filename))
        except OSError:
            pass

class S3Storage(StorageBackend):
    def save(self, filename: str, file_obj) -> str:
        raise NotImplementedError('S3Storage not yet configured')
    def get_path(self, filename: str) -> str:
        raise NotImplementedError('S3Storage requires local temp file for openpyxl')
    def delete(self, filename: str) -> None:
        raise NotImplementedError('S3Storage not yet configured')

def get_storage() -> StorageBackend:
    backend = current_app.config.get('STORAGE_BACKEND', 'local')
    if backend == 's3':
        return S3Storage()
    return LocalStorage(current_app.config['UPLOAD_FOLDER'])
```

**`config.py` change:** Add `STORAGE_BACKEND = os.environ.get('STORAGE_BACKEND', 'local')`.

**`upload.py` changes:**
- Replace `f.save(filepath)` with `get_storage().save(filename, f)` — returns the path
- Replace `os.remove(filepath)` with `get_storage().delete(filename)`
- Replace `filepath = os.path.join(...)` with `filepath = get_storage().get_path(filename)` when passing to parsers

---

## Updated Architecture Diagram

```
Browser (Jinja2 HTML + Vanilla JS)
        ↕  HTTP GET / fetch() POST
Flask Application
  ├── app/__init__.py          ← trace hook, 6 scheduler jobs
  ├── app/logger.py            ← centralized loggers
  ├── app/storage.py           ← NEW: StorageBackend abstraction
  ├── app/export_job.py        ← NEW: 5-hour CSV export
  ├── app/archiving_job.py     ← NEW: 1-year archiving
  ├── app/blueprints/admin.py  ← NEW: holiday calendar routes
  ├── app/blueprints/sla.py    ← uses _dm_with_retry, logs SLA actions
  ├── app/blueprints/upload.py ← uses StorageBackend, logs upload events
  ├── app/slack_notify.py      ← _dm_with_retry
  ├── app/sla_scheduler.py     ← hardened jobs, holiday-aware SLA check
  └── app/templates/
      ├── dashboard/auditor.html
      ├── dashboard/manager.html
      ├── dashboard/_filters_and_table.html
      ├── admin/holidays.html  ← NEW
      └── upload/index.html
```

**New DB tables:** `holiday`, `upload.archive_warned_at` column
**New migrations:** `008_archive_warned_at.py`, `009_holiday_table.py`
**New directories:** `exports/` (gitignored), `logs/` (gitignored)
