# Implementation Plan: RDR Dashboard Hardening

## Overview

Implement five hardening areas in order of dependency: logger module first (everything depends on it), then Slack retry (depends on logger), then APScheduler hardening (depends on both), then SLA timer fix (independent but complex), then pending bug fixes last.

All changes are surgical — no new DB migrations, no new dependencies beyond the Python standard library.

## Tasks

- [x] 1. Create centralized logger module (`app/logger.py`)
  - Create `app/logger.py` with two named loggers: `app_logger` (→ `logs/app.log`) and `scheduler_logger` (→ `logs/scheduler.log`)
  - Add `TraceFilter` class that reads `g.trace_id` from Flask's `g` inside a `try/except RuntimeError`, falling back to `'scheduler'` outside request context
  - Attach `RotatingFileHandler` to each logger: `maxBytes=10*1024*1024`, `backupCount=5`
  - Set log format: `[%(asctime)s] [%(trace_id)s] [%(levelname)s] [%(module)s] %(message)s` with `datefmt='%Y-%m-%d %H:%M:%S'`
  - Call `os.makedirs(LOG_DIR, exist_ok=True)` at module level where `LOG_DIR = 'logs'`
  - Add `logs/` entry to `.gitignore` (append if not already present)
  - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5_

  - [x] 1.1 Write unit tests for logger module
    - Test that `logs/` directory is created on import if absent
    - Test that `app_logger` has exactly one `RotatingFileHandler` targeting `logs/app.log`
    - Test that `scheduler_logger` has exactly one `RotatingFileHandler` targeting `logs/scheduler.log`
    - Test that `TraceFilter` returns `'scheduler'` when called outside a Flask request context
    - _Requirements: 3.1, 3.2, 3.3, 3.4_

  - [x] 1.2 Write property test for log format (Property 7)
    - **Property 7: Log format matches the required pattern for any message**
    - Generate any string as the log message; assert the resulting log line matches `r'^\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\] \[[\w-]+\] \[\w+\] \[\w+\] .+'`
    - **Validates: Requirements 3.5, 3.7, 3.8**

- [x] 2. Register `before_request` trace ID hook in `app/__init__.py`
  - Import `uuid` and `g` at the top of `app/__init__.py`
  - Inside `create_app()`, register `@app.before_request` that sets `g.trace_id = str(uuid.uuid4())[:8]`
  - _Requirements: 3.6, 3.7_

  - [x] 2.1 Write unit test for trace ID hook
    - Test that `g.trace_id` is set to an 8-character string on each request via the Flask test client
    - _Requirements: 3.6_

- [x] 3. Checkpoint — Logger foundation complete
  - Ensure `app/logger.py` imports cleanly, `logs/` directory is created, and `g.trace_id` is set on test requests. Ask the user if questions arise.

- [x] 4. Add `_dm_with_retry()` to `app/slack_notify.py`
  - Add `import time as _time` at the top of `slack_notify.py`
  - Import `app_logger` from `app.logger`
  - Implement `_dm_with_retry(client, alias, text, max_retries=3)` with delays `[2, 4, 8]`:
    - Loop `max_retries` times; call `_dm(client, alias, text)` on each attempt
    - On success: log INFO `f'[Slack] DM sent to {alias} on attempt {attempt + 1}'`, return `True`
    - On failure: log WARNING `f'[Slack] Retry {attempt + 1}/{max_retries} for {alias} in {wait}s'`, sleep `delays[attempt]`
    - After all retries exhausted: log ERROR `f'[Slack] All {max_retries} retries failed for {alias}'`, return `False`
  - Keep the original `_dm()` function unchanged as the single-attempt implementation
  - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 4.7, 4.8_

  - [x] 4.1 Write property test for `_dm_with_retry` stop-on-success (Property 8)
    - **Property 8: `_dm_with_retry` stops on first success and returns True**
    - Generate `success_on_attempt` in `{1, 2, 3}`; mock `_dm` to fail for attempts < `success_on_attempt`, succeed on `success_on_attempt`
    - Assert: returns `True`, `_dm` called exactly `success_on_attempt` times
    - **Validates: Requirements 4.5**

  - [x] 4.2 Write property test for exponential backoff delays (Property 9)
    - **Property 9: `_dm_with_retry` uses correct exponential backoff delays**
    - Generate `num_failures` in `{1, 2, 3}`; mock `_dm` to fail `num_failures` times then succeed (or always fail)
    - Assert: `time.sleep` called with `[2, 4, 8][:num_failures]` in order
    - **Validates: Requirements 4.2, 4.3, 4.4**

- [x] 5. Replace all `_dm()` call sites with `_dm_with_retry()`
  - In `app/slack_notify.py`: replace every `_dm(client, alias, msg)` call with `_dm_with_retry(client, alias, msg)` — covers `send_upload_notifications` (auditor loop and manager loop) and `notify_auditor_of_manager_decision`
  - In `app/blueprints/sla.py` `_send_breach_notifications()`: replace the two `_dm(client, auditor_alias, ...)` and `_dm(client, mgr_alias, ...)` calls with `_dm_with_retry(client, auditor_alias, ...)` and `_dm_with_retry(client, mgr_alias, ...)`; add `from app.slack_notify import _dm_with_retry` import inside `_run()` alongside the existing imports
  - _Requirements: 4.9, 4.10, 4.11_

- [x] 6. Harden APScheduler jobs in `app/sla_scheduler.py`
  - Import `scheduler_logger` from `app.logger` at the top of `sla_scheduler.py`
  - Replace all `_dm(...)` imports/calls with `_dm_with_retry(...)` in the scheduler imports
  - For `run_auditor_reminders(app)`:
    - Add `start = datetime.utcnow()`, `success_count = 0`, `fail_count = 0` before the `with app.app_context()` block
    - Wrap the entire `with app.app_context()` body in `try/except Exception as e` → log error to `scheduler_logger`
    - Wrap each individual Slack send (6h loop and 3h loop) in per-item `try/except Exception` → log warning, increment `fail_count`; on success increment `success_count`
    - Add `finally` block logging: `scheduler_logger.info(f'[run_auditor_reminders] start={start.isoformat()} end={end.isoformat()} success={success_count} fail={fail_count}')`
    - Replace `print(...)` statements with `scheduler_logger.info/warning/error` calls
  - Apply the same pattern to `run_manager_reminders(app)` and `run_manager_digest(app)`
  - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.6, 2.7, 2.8_

  - [x] 6.1 Write property test for scheduler loop isolation (Property 5)
    - **Property 5: Scheduler job loop continues after individual DM failure**
    - Generate a list of N aliases (1–20) with a random failing subset; mock `_dm_with_retry` to fail for the failing subset
    - Assert: all N items are attempted, `success + fail == N`, no exception propagates out of the job function
    - **Validates: Requirements 2.2, 2.3, 2.4**

  - [x] 6.2 Write property test for scheduler log entry (Property 6)
    - **Property 6: Scheduler job always writes a structured log entry**
    - For any combination of job success/failure, assert `scheduler_logger` emits exactly one entry per job run containing `start=`, `end=`, `success=`, `fail=`
    - **Validates: Requirements 2.6**

- [x] 7. Harden `_run_breach_check` in `app/__init__.py`
  - Import `scheduler_logger` from `app.logger` in `app/__init__.py`
  - In `_run_breach_check(app)`: add `start = datetime.utcnow()` before the `with app.app_context()` block
  - Wrap the existing `try/except Exception` body to log errors via `scheduler_logger.error` instead of `print`
  - Add `finally` block: `scheduler_logger.info(f'[_run_breach_check] start={start.isoformat()} end={datetime.utcnow().isoformat()}')`
  - _Requirements: 2.1, 2.5, 2.6_

- [x] 8. Checkpoint — Scheduler and Slack hardening complete
  - Ensure all scheduler jobs import cleanly, `_dm_with_retry` is used everywhere `_dm` was called, and `scheduler_logger` receives entries. Ask the user if questions arise.

- [x] 9. Add logging call sites in `app/blueprints/sla.py`
  - Import `app_logger` from `app.logger` at the top of `sla.py`
  - In `auditor_action()`: after `db.session.commit()` succeeds, add `app_logger.info(f'[auditor_action] action={action} case_id={case_id} user={current_user.username}')`
  - In `manager_action()`: after `db.session.commit()` succeeds, add `app_logger.info(f'[manager_action] action={action} case_id={case_id} user={current_user.username}')`
  - _Requirements: 3.9_

- [x] 10. Add logging call site in `app/blueprints/upload.py`
  - Import `app_logger` from `app.logger` at the top of `upload.py`
  - In the `index()` route, after `db.session.commit()` and `_update_auditor_manager_history(...)` succeed, add: `app_logger.info(f'[upload] filename={filename} row_count={row_count} auditor_count={auditor_count} duplicate_count={duplicate_count}')`
  - _Requirements: 3.10_

- [x] 11. Fix P7 — Add Final Judgement column to `_filters_and_table.html`
  - In the `<thead>` of the data table, after the `<th>` for "Mgr Re-Appeal Remarks", add: `<th style="min-width:160px;white-space:nowrap">Final Judgement</th>`
  - In the `<tbody>` `{% for c in cases %}` loop, after the "Mgr Re-Appeal Remarks" `<td>`, add the corresponding `<td>`:
    ```html
    <td onclick="event.stopPropagation()" style="white-space:nowrap">
      {% if lc and lc.final_judgement %}{{ lc.final_judgement }}{% else %}—{% endif %}
    </td>
    ```
  - This column is hardcoded and does NOT depend on `visible_cols` or `ColumnConfig`
  - _Requirements: 5.8, 5.9, 5.10, 5.11, 5.12_

  - [x] 11.1 Write unit test for Final Judgement column rendering
    - Test that `_filters_and_table.html` contains a `<th>` with text "Final Judgement"
    - Test that a rendered row with a non-null `lifecycle.final_judgement` displays that value
    - Test that a rendered row with `lifecycle=None` displays `'—'`
    - _Requirements: 5.10, 5.11_

- [x] 12. Fix P6 — Update upload warning message in `upload/index.html`
  - Find the text "Previous data is replaced." in `app/templates/upload/index.html`
  - Replace the entire description `<div>` text with: "Upload the RDR revert judgement Excel file. Only AUDITOR_INCORRECT and BOTH_INCORRECT rows are imported. New cases are added, existing cases are updated, and duplicates are skipped."
  - _Requirements: 5.7_

- [x] 13. Fix P5 — Phase 2 SLA deadline reset in `app/blueprints/upload.py`
  - In `_stream_parse_and_insert()`, in the `else` branch for an existing case (after `for field, vals in changed.items(): setattr(existing, field, vals['new'])`), add the Phase 2 SLA reset block:
    ```python
    # Reset SLA deadline for Phase 2 upserts (open cases only)
    lc_check = CaseLifecycle.query.filter_by(
        address_id=address_id,
        audit_date=audit_date,
        auditor_login=auditor
    ).first()
    if row_phase == 'phase2' and not (lc_check and lc_check.is_closed):
        existing.sla_deadline = upload_obj.uploaded_at + timedelta(hours=48)
        existing.sla_status = 'pending'
    ```
  - In `_upsert_lifecycle()`, in the `if lc.current_phase == 'phase1' and row_phase == 'phase2':` block, after setting `lc.phase2_sla_deadline`, also update the `RevertCase`:
    ```python
    rc = RevertCase.query.get(revert_case_id)
    if rc:
        rc.sla_deadline = sla_deadline
        rc.sla_status = 'pending'
    ```
  - _Requirements: 5.3, 5.4, 5.5, 5.6_

  - [x] 13.1 Write property test for Phase 2 SLA deadline reset (Property 10)
    - **Property 10: Phase 2 upload resets sla_deadline to upload_time + 48h for open cases**
    - Generate `upload_time` (any datetime), `existing_sla_deadline` (any datetime), `is_closed=False`
    - Assert: after processing, `sla_deadline == upload_time + timedelta(hours=48)`
    - Also assert: when `is_closed=True`, `sla_deadline` is NOT modified
    - **Validates: Requirements 5.3, 5.4, 5.5, 5.6**

- [x] 14. Checkpoint — Python backend hardening complete
  - Ensure all Python changes import cleanly, no circular imports, and the app starts without errors. Ask the user if questions arise.

- [x] 15. Fix P1 — Move table include in `manager.html`
  - In `app/templates/dashboard/manager.html`, locate the `{% set show_table_only = true %}{% include 'dashboard/_filters_and_table.html' %}{% set show_table_only = false %}` block that is currently inside the `{% else %}` branch (before the leaderboard `{% endfor %}{% endif %}`)
  - Move this entire block to after the closing `{% endif %}` that ends the `{% if not active_upload %}...{% elif stats.total == 0 %}...{% else %}...{% endif %}` block
  - The leaderboard section must render fully before the data table
  - _Requirements: 5.1, 5.2_

- [x] 16. Extract Timer_Script from `_filters_and_table.html` into parent templates
  - Remove the entire `<script>...</script>` block from `app/templates/dashboard/_filters_and_table.html` (from the opening `<script>` tag after the Review modal `{% endif %}` to the closing `</script>` tag at end of file)
  - Keep all HTML in `_filters_and_table.html`: filter bar form, data table, pagination bar, Take Action modal, Review modal, Add Alias modal
  - _Requirements: 1.1, 1.2, 1.3_

- [x] 17. Add consolidated script block to `auditor.html`
  - In `app/templates/dashboard/auditor.html`, add a `<script>` block at the bottom of `{% block content %}` (before `{% endblock %}`), containing in this order:
    1. The `_cellViewer` div creation and its `document.addEventListener('click', ...)` handler
    2. The `document.addEventListener('keydown', ...)` Escape handler for `_cellViewer`
    3. The clean `updateSlaTimers()` function from the design doc (replacing the old `_tickTimers` / `updateSlaTimers` pair)
    4. `updateSlaTimers(); setInterval(updateSlaTimers, 1000);` — called exactly once
    5. `init()`, `filterTable()`, `sortTable()`, `changePageSize()`, `render()`, `resetFilters()`
    6. `toggleSpanDropdown()`, `updateSpanLabel()`, `selectAllSpans()`, `clearAllSpans()`
    7. The span dropdown outside-click listener
    8. `searchAlias()`, `submitAddAlias()`
    9. `openTakeActionModal()`, `selectTakeAction()`, `submitTakeAction()`, `closeTakeActionModal()`
    10. `document.addEventListener('DOMContentLoaded', init)` — exactly once
  - Do NOT add `openReviewModal`, `closeReviewModal`, `showApproveEdit`, `showRejectArea`, `submitReviewAction` — auditor view has no review modal
  - The existing `openModal()` and `closeModal()` functions already in `auditor.html` must be kept
  - _Requirements: 1.1, 1.4, 1.5, 1.13_

- [x] 18. Add consolidated script block to `manager.html`
  - In `app/templates/dashboard/manager.html`, add a `<script>` block at the bottom of `{% block content %}` (before `{% endblock %}`), containing in this order:
    1. The `_cellViewer` div creation and its `document.addEventListener('click', ...)` handler
    2. The `document.addEventListener('keydown', ...)` Escape handler for `_cellViewer`
    3. The clean `updateSlaTimers()` function from the design doc
    4. `updateSlaTimers(); setInterval(updateSlaTimers, 1000);` — called exactly once
    5. `init()`, `filterTable()`, `sortTable()`, `changePageSize()`, `render()`, `resetFilters()`
    6. `toggleSpanDropdown()`, `updateSpanLabel()`, `selectAllSpans()`, `clearAllSpans()`
    7. The span dropdown outside-click listener
    8. `searchAlias()`, `submitAddAlias()`
    9. `openTakeActionModal()`, `selectTakeAction()`, `submitTakeAction()`, `closeTakeActionModal()`
    10. `openReviewModal()`, `closeReviewModal()`, `showApproveEdit()`, `showRejectArea()`, `submitReviewAction()` — manager-only review modal functions
    11. `document.addEventListener('DOMContentLoaded', init)` — exactly once
  - The existing `switchTab()`, `openMgrDrill()`, `closeMgrDetail()`, `filterToAuditor()`, `openModal()`, `closeModal()` functions already in `manager.html` must be kept
  - _Requirements: 1.2, 1.4, 1.5, 1.13_

  - [x] 18.1 Write unit tests for Timer_Script deduplication
    - Test that `_filters_and_table.html` contains no `<script>` tag
    - Test that `auditor.html` contains exactly one `setInterval` call
    - Test that `manager.html` contains exactly one `setInterval` call
    - Test that `auditor.html` contains exactly one `DOMContentLoaded` listener
    - Test that `manager.html` contains exactly one `DOMContentLoaded` listener
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5_

  - [x] 18.2 Write property tests for `updateSlaTimers` display logic (Properties 1–4)
    - **Property 1: SLA timer displays HH:MM for pending cases with >6h remaining**
      - Generate `remaining_ms` in `(21_600_000, 86_400_000]`, `status='pending'`; assert output matches `r'^\d{2}:\d{2}$'`, no `sla-red` or `sla-orange` class
      - **Validates: Requirements 1.6**
    - **Property 2: SLA timer displays HH:MM:SS with sla-red for pending cases with ≤3h remaining**
      - Generate `remaining_ms` in `(0, 10_800_000]`, `status='pending'`; assert output matches `r'^\d{2}:\d{2}:\d{2}$'`, class contains `sla-red`
      - **Validates: Requirements 1.7**
    - **Property 3: SLA timer displays HH:MM with sla-orange for 3h < remaining ≤ 6h**
      - Generate `remaining_ms` in `(10_800_001, 21_600_000]`, `status='pending'`; assert output matches `r'^\d{2}:\d{2}$'`, class contains `sla-orange`
      - **Validates: Requirements 1.8**
    - **Property 4: SLA timer prefixes 🔔 and suffixes (Mgr) for appealed/reappealed status**
      - Generate `remaining_ms > 0`, `status` in `{'appealed', 'reappealed'}`; assert output starts with `'🔔 '` and ends with `' (Mgr)'`
      - **Validates: Requirements 1.9**

- [x] 19. Final checkpoint — Ensure all tests pass
  - Verify the app starts without errors (`python run.py` or equivalent)
  - Verify `logs/` directory is created and `logs/app.log` / `logs/scheduler.log` are writable
  - Verify `_filters_and_table.html` contains no `<script>` tag
  - Verify `auditor.html` and `manager.html` each contain exactly one `setInterval` call
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for faster MVP
- Each task references specific requirements for traceability
- Checkpoints ensure incremental validation before moving to the next group
- Property tests validate universal correctness properties; unit tests validate specific examples and edge cases
- The logger module (Task 1) must be completed before Tasks 4, 6, 7, 9, and 10 — all depend on it
- The SLA timer extraction (Tasks 16–18) is the most complex change; read the existing `_filters_and_table.html` script block carefully before removing it to ensure all functions are preserved in the parent templates

---

## Phase 2 Tasks — Additional Features

- [x] 20. Create abstract storage layer (`app/storage.py`)
  - Create `app/storage.py` with `StorageBackend` ABC, `LocalStorage`, `S3Storage` stub, and `get_storage()` factory
  - `LocalStorage.__init__` accepts `upload_folder` string from `current_app.config['UPLOAD_FOLDER']`
  - `LocalStorage.save(filename, file_obj)` calls `file_obj.save(path)` and returns the path
  - `LocalStorage.get_path(filename)` returns `os.path.join(folder, filename)`
  - `LocalStorage.delete(filename)` calls `os.remove()` inside `try/except OSError`
  - `S3Storage` raises `NotImplementedError` on all methods
  - `get_storage()` reads `current_app.config.get('STORAGE_BACKEND', 'local')` and returns the appropriate instance
  - Add `STORAGE_BACKEND = os.environ.get('STORAGE_BACKEND', 'local')` to `config.py`
  - _Requirements: 9.1, 9.2, 9.3, 9.4, 9.7, 9.8, 9.9, 9.10, 9.11_

- [x] 21. Wire storage layer into `app/blueprints/upload.py`
  - Import `get_storage` from `app.storage` at the top of `upload.py`
  - In `index()` route: replace `f.save(filepath)` with `filepath = get_storage().save(filename, f)`
  - In `index()` route error path: replace `os.remove(filepath)` with `get_storage().delete(filename)`
  - In `confirm_phase()` route: replace `filepath = os.path.join(current_app.config['UPLOAD_FOLDER'], upload.filename)` with `filepath = get_storage().get_path(upload.filename)`
  - All calls to `_stream_parse_and_insert(filepath, ...)` and `_seed_auditor_profiles(filepath)` continue to receive the path string — no change needed inside those functions
  - _Requirements: 9.5, 9.6, 9.8, 9.9, 9.10_

- [x] 22. Checkpoint — Storage abstraction complete
  - Verify upload flow works end-to-end with `LocalStorage` (upload a file, parse it, delete on error)
  - Verify `get_storage()` returns `LocalStorage` by default and `S3Storage` when `STORAGE_BACKEND=s3`
  - Ask the user if questions arise.

- [x] 23. Create Holiday model and migration
  - Add `Holiday` model to `app/models.py`:
    - `id`, `date` (String 10, unique, indexed), `description` (String 255, nullable), `created_by` (FK user.id, nullable), `created_at` (DateTime default utcnow)
    - Relationship: `creator = db.relationship('User', foreign_keys=[created_by])`
  - Create `migrations/versions/008_archive_warned_at.py`:
    - Adds `archive_warned_at` (DateTime, nullable) to `upload` table using `batch_alter_table`
    - Implements `downgrade()` that drops the column
  - Create `migrations/versions/009_holiday_table.py`:
    - Creates `holiday` table with all columns, unique constraint on `date`, index on `date`
    - Implements `downgrade()` that drops the table
  - Add `archive_warned_at = db.Column(db.DateTime, nullable=True)` to `Upload` model in `app/models.py`
  - _Requirements: 7.4, 8.1, 8.2_

- [x] 24. Create admin blueprint with holiday management routes
  - Create `app/blueprints/admin.py` with blueprint `bp = Blueprint('admin', __name__)`
  - `GET /admin/holidays` — query all `Holiday` rows ordered by date, render `admin/holidays.html`; return 403 if role not `skip_manager`
  - `POST /admin/holidays` — validate `date` field (non-empty, matches `YYYY-MM-DD` pattern), insert `Holiday` row, redirect to `GET /admin/holidays`; return 403 if role not `skip_manager`
  - `POST /admin/holidays/delete/<int:id>` — delete `Holiday` by id, redirect to `GET /admin/holidays`; return 403 if role not `skip_manager`
  - Register blueprint in `app/__init__.py`: `app.register_blueprint(admin_bp, url_prefix='/admin')`
  - _Requirements: 8.3, 8.4, 8.5, 8.10, 8.11_

- [x] 25. Create holiday management template (`app/templates/admin/holidays.html`)
  - Extends `base.html`
  - Shows a table of existing holidays: Date, Description, Created By, Created At, Delete button
  - Shows a form to add a new holiday: date input (type=date), description input (text), Submit button
  - Only accessible to skip_manager (enforced server-side in route, template can assume authorized)
  - _Requirements: 8.3, 8.4, 8.5_

- [x] 26. Add holiday-aware SLA check to `app/sla_scheduler.py`
  - Add `_effective_deadline(sla_deadline, uploaded_at, holiday_dates)` helper function:
    - Iterates over `holiday_dates` (a set of `YYYY-MM-DD` strings)
    - For each holiday date that falls within `[uploaded_at.date(), sla_deadline.date()]`, adds `timedelta(hours=48)` to `sla_deadline`
    - Returns the adjusted deadline
    - Returns `sla_deadline` unchanged if either argument is None
  - In `_run_breach_check` (called from `app/__init__.py`), load holidays once before the breach queries:
    ```python
    from app.models import Holiday
    holiday_dates = {h.date for h in Holiday.query.all()}
    ```
  - Pass `holiday_dates` to `_effective_deadline()` when evaluating each case's breach status
  - Replace `RevertCase.sla_deadline < now` filter with Python-side check using `_effective_deadline()`
  - _Requirements: 8.6, 8.7, 8.8, 8.9_

- [x] 27. Checkpoint — Holiday calendar complete
  - Verify skip_manager can add and delete holidays via `/admin/holidays`
  - Verify non-skip_manager gets 403
  - Verify `_effective_deadline()` correctly extends deadline by 48h per holiday in window
  - Ask the user if questions arise.

- [x] 28. Create 5-hour export job (`app/export_job.py`)
  - Create `app/export_job.py` with `run_export_job(app)` function
  - `EXPORT_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'exports')`
  - `FINALIZED_STAGES = {'closed', 'sla_breached', 'reappeal_reviewed', 'appeal_reviewed'}`
  - `EXPORT_COLS` list as specified in Requirement 6.6
  - Query `RevertCase.query.filter(RevertCase.cycle_stage.in_(FINALIZED_STAGES)).all()`
  - Build `lifecycle_map` from `CaseLifecycle` for `final_judgement` column
  - Write CSV to `exports/rdr_export_YYYYMMDD_HHMMSS.csv`
  - Log INFO on success (filename, row count, duration), ERROR on failure
  - Wrap entire job body in `try/except Exception` with `finally` log block
  - Add `exports/` to `.gitignore`
  - _Requirements: 6.1, 6.2, 6.3, 6.4, 6.5, 6.6, 6.7, 6.8, 6.9_

- [x] 29. Register export job in `app/__init__.py`
  - Import `run_export_job` from `app.export_job`
  - In `_start_scheduler()`, add:
    ```python
    scheduler.add_job(
        lambda: run_export_job(app), 'interval', hours=5,
        id='export_job', replace_existing=True
    )
    ```
  - _Requirements: 6.10_

- [x] 30. Create 1-year archiving job (`app/archiving_job.py`)
  - Create `app/archiving_job.py` with `run_archiving_check(app)` function
  - `WARN_DAYS = 335`, `DELETE_DAYS = 365`
  - `SKIP_MANAGER_ALIASES = ['shobhb', 'sowkatta', 'rchettri']`
  - 11-month warning logic:
    - Query `Upload` rows where `uploaded_at <= now - 335 days` AND `uploaded_at > now - 365 days` AND `archive_warned_at IS NULL`
    - For each: send Slack DM to all skip_manager aliases via `_dm_with_retry()`
    - Set `upload.archive_warned_at = now` after successful send
    - Commit after all warnings
  - 12-month deletion logic:
    - Query `Upload` rows where `uploaded_at <= now - 365 days`
    - For each: delete `CaseVersionHistory`, `AuditorManagerHistory`, `CaseLifecycle` (phase1 or phase2 upload_id match), `RevertCase`, then the `Upload` row itself
    - Commit after each upload deletion
    - Log INFO per deleted upload
  - Wrap entire job in `try/except Exception` with `finally` log block
  - _Requirements: 7.1, 7.2, 7.3, 7.5, 7.6, 7.7, 7.8, 7.10_

- [x] 31. Register archiving job in `app/__init__.py`
  - Import `run_archiving_check` from `app.archiving_job`
  - In `_start_scheduler()`, add:
    ```python
    scheduler.add_job(
        lambda: run_archiving_check(app), 'interval', hours=24,
        id='archiving_check', replace_existing=True
    )
    ```
  - _Requirements: 7.9_

- [x] 32. Final checkpoint — All features complete
  - Run `flask db upgrade` to apply migrations 008 and 009
  - Verify app starts with all 6 scheduler jobs registered
  - Verify `/admin/holidays` is accessible to skip_manager and returns 403 for others
  - Verify `exports/` directory is created and export job produces a valid CSV
  - Verify `app/storage.py` imports cleanly and `LocalStorage` upload flow works end-to-end
  - Ask the user if questions arise.
