# Requirements Document

## Introduction

This document covers five hardening areas for the RDR Dashboard Flask application. The dashboard manages revert cases with a two-phase SLA lifecycle, Slack notifications, and role-based views for auditors and managers.

The five areas are:

1. **Live SLA Timer Fix** — The countdown timer in the data table is not ticking because `_filters_and_table.html` is included twice in both `auditor.html` and `manager.html`, causing duplicate `setInterval` calls, duplicate `DOMContentLoaded` listeners, duplicate `<span class="sla-timer">` elements per row, and `init()` running twice (overwriting `allRows` and breaking pagination). The fix extracts all JavaScript from the shared partial into the parent templates so it executes exactly once.

2. **APScheduler Hardening** — The four background jobs share no isolation. Exceptions can propagate and affect the scheduler. Error handling is inconsistent and Slack failures can abort job loops.

3. **Centralized Trace Logging** — There is no structured logging. `print()` statements are scattered across the codebase with no trace correlation, rotation, or consistent format.

4. **Slack Notification Retry Logic** — `_dm()` in `slack_notify.py` makes a single attempt with no retry. A transient Slack API error silently drops a notification.

5. **Pending SLA Spec Fixes** — Four known bugs from the `sla-revert-cycle` spec: manager.html table include placement (P1), Phase 2 SLA deadline reset (P5), upload warning message (P6), and Final Judgement column visibility (P7).

---

## Glossary

- **Dashboard**: The RDR Dashboard Flask application (`app/`).
- **SLA_Timer**: The `<span class="sla-timer">` element in each data table row that displays a live countdown.
- **Timer_Script**: The JavaScript block responsible for `_tickTimers`, `updateSlaTimers`, `init`, pagination, and modal logic — currently embedded in `_filters_and_table.html`.
- **Parent_Template**: Either `auditor.html` or `manager.html` — the Jinja2 templates that extend `base.html` and include `_filters_and_table.html`.
- **Shared_Partial**: `app/templates/dashboard/_filters_and_table.html` — the Jinja2 partial that renders the filter bar and data table.
- **Scheduler**: The APScheduler `BackgroundScheduler` instance started in `app/__init__.py`.
- **Scheduler_Job**: One of the four APScheduler jobs: `auditor_sla_reminders`, `manager_sla_reminders`, `manager_digest`, `sla_breach_check`.
- **Logger**: The centralized Python `logging.Logger` instance created in `app/logger.py`.
- **Trace_ID**: An 8-character prefix of a UUID4 string, generated per HTTP request and stored in Flask's `g` object.
- **Slack_Client**: The `slack_sdk.WebClient` instance returned by `_get_slack_client()`.
- **DM_Function**: The `_dm()` function in `app/slack_notify.py` that resolves an alias, opens a DM channel, and sends a message.
- **Retry_Function**: The `_dm_with_retry()` function that wraps `_dm()` with exponential backoff.
- **RevertCase**: The SQLAlchemy model representing a single revert case row.
- **CaseLifecycle**: The SQLAlchemy model tracking the two-phase lifecycle for a unique case (address_id + audit_date + auditor_login).
- **Upload**: The SQLAlchemy model representing a single Excel upload event.
- **Phase_2_Upload**: An upload where the same AID + AuditDate + Auditor combination appears with `auditor_appeal_judgement` populated and `auditor_reappeal_judgement` blank, indicating Phase 2.
- **sla_deadline**: The `DateTime` column on `RevertCase` storing the UTC deadline for the 48-hour SLA window.
- **lifecycle_map**: The dict passed to Jinja2 templates mapping `(address_id, audit_date, auditor_login)` tuples to `CaseLifecycle` objects.
- **final_judgement**: The `CaseLifecycle.final_judgement` string column holding the outcome of the full two-phase lifecycle.
- **Export_Job**: The APScheduler job `run_export_job` that generates a CSV of finalized cases every 5 hours.
- **Archiving_Job**: The APScheduler job `run_archiving_check` that runs daily to send 11-month warnings and delete 12-month-old data.
- **Holiday**: The SQLAlchemy model representing a single holiday date that pauses SLA timers.
- **StorageBackend**: The abstract base class in `app/storage.py` defining the file storage interface.
- **LocalStorage**: The concrete `StorageBackend` implementation that writes to the local `UPLOAD_FOLDER`.
- **S3Storage**: The stub `StorageBackend` implementation for future AWS S3 deployment.
- **Finalized_Case**: A `RevertCase` where `cycle_stage` is `'closed'`, `'sla_breached'`, `'reappeal_reviewed'`, or `'appeal_reviewed'`.

---

## Requirements

---

### Requirement 1: SLA Timer Script Deduplication

**User Story:** As an auditor or manager, I want the SLA countdown timer in the data table to tick every second, so that I can see accurate time remaining for each case without the timer freezing or showing stale values.

#### Acceptance Criteria

1. WHEN `auditor.html` is rendered, THE Dashboard SHALL include the Timer_Script exactly once, in a `<script>` block inside `auditor.html`'s `{% block content %}`, not inside `_filters_and_table.html`.

2. WHEN `manager.html` is rendered, THE Dashboard SHALL include the Timer_Script exactly once, in a `<script>` block inside `manager.html`'s `{% block content %}`, not inside `_filters_and_table.html`.

3. THE Shared_Partial SHALL render only HTML markup (filter bar form and data table) and SHALL NOT contain any `<script>` block.

4. WHEN the data table page loads, THE Dashboard SHALL call `setInterval` exactly once for the SLA timer update function, producing a single interval that fires every 1000 milliseconds.

5. WHEN the data table page loads, THE Dashboard SHALL register the `DOMContentLoaded` listener for `init()` exactly once, so that `allRows` is populated from a single pass over `#tbl-body tr` elements.

6. WHEN a case row has `sla_status = 'pending'` and more than 6 hours remain on `sla_deadline`, THE SLA_Timer SHALL display the remaining time in `HH:MM` format with no color class applied.

7. WHEN a case row has `sla_status = 'pending'` and 3 hours or fewer remain on `sla_deadline`, THE SLA_Timer SHALL display the remaining time in `HH:MM:SS` format and SHALL apply the `sla-red` CSS class.

8. WHEN a case row has `sla_status = 'pending'` and between 3 hours and 6 hours remain on `sla_deadline`, THE SLA_Timer SHALL display the remaining time in `HH:MM` format and SHALL apply the `sla-orange` CSS class.

9. WHEN a case row has `sla_status` of `'appealed'` or `'reappealed'`, THE SLA_Timer SHALL display `🔔 HH:MM (Mgr)` using the same deadline and color thresholds defined in criteria 6–8.

10. WHEN a case row has `sla_status = 'no_action'` and `cycle_stage` does not contain `'breached'`, THE SLA_Timer SHALL display `✅ No Action` and SHALL apply the `sla-disposed` CSS class.

11. WHEN a case row has `sla_status = 'sla_breached'` or `cycle_stage` contains `'breached'`, THE SLA_Timer SHALL display `🔴 SLA Breached` and SHALL apply the `sla-breached` CSS class.

12. WHEN the SLA deadline has passed (remaining milliseconds ≤ 0) for a case with `sla_status = 'pending'`, THE SLA_Timer SHALL display `🔴 SLA Breached` and SHALL apply the `sla-breached` CSS class.

13. THE Dashboard SHALL preserve all existing pagination, search, sort, and modal JavaScript behavior after the Timer_Script is moved to the Parent_Template.

---

### Requirement 2: APScheduler Job Isolation and Error Handling

**User Story:** As a system operator, I want each APScheduler job to be fully isolated from exceptions, so that a single job failure or Slack API outage does not crash the scheduler or prevent other jobs from running.

#### Acceptance Criteria

1. WHEN a Scheduler_Job raises any exception during execution, THE Scheduler SHALL catch the exception at the top-level `try/except Exception` block, log the error using the Logger, and continue running without re-raising.

2. WHEN the `run_auditor_reminders` job processes multiple auditors and a Slack DM fails for one auditor, THE Scheduler SHALL log the failure and continue processing the remaining auditors in the same job run.

3. WHEN the `run_manager_reminders` job processes multiple managers and a Slack DM fails for one manager, THE Scheduler SHALL log the failure and continue processing the remaining managers in the same job run.

4. WHEN the `run_manager_digest` job processes multiple managers and a Slack DM fails for one manager, THE Scheduler SHALL log the failure and continue processing the remaining managers in the same job run.

5. WHEN the `sla_breach_check` job runs and the Slack API is completely unavailable, THE Scheduler SHALL complete the database breach-close operations and log the Slack failure without raising an exception.

6. WHEN any Scheduler_Job completes, THE Scheduler SHALL write a structured log entry to `logs/scheduler.log` containing: job name, start time (UTC ISO-8601), end time (UTC ISO-8601), and a success/failure count.

7. THE Scheduler SHALL use the rotating file handler for `logs/scheduler.log` so that log entries persist across restarts and are rotated at 10 MB with 5 backups retained.

8. WHEN the Slack API is completely unavailable for the entire duration of a job run, THE Scheduler SHALL complete the job run without any unhandled exception propagating to APScheduler.

---

### Requirement 3: Centralized Trace Logging

**User Story:** As a developer or operator, I want all application events to be written to rotating log files with a consistent format and per-request trace IDs, so that I can correlate log entries across a single HTTP request and diagnose issues without reading scattered `print()` output.

#### Acceptance Criteria

1. THE Dashboard SHALL create a `logs/` directory at the workspace root if it does not already exist, and the `logs/` directory SHALL be listed in `.gitignore`.

2. THE Dashboard SHALL provide a `app/logger.py` module that creates a named Python `logging.Logger` using the standard `logging` module with no external logging libraries.

3. THE Logger SHALL attach a `RotatingFileHandler` for `logs/app.log` that rotates at 10 MB and retains 5 backup files.

4. THE Logger SHALL attach a second `RotatingFileHandler` for `logs/scheduler.log` that rotates at 10 MB and retains 5 backup files, used exclusively by Scheduler_Job log entries.

5. THE Logger SHALL format every log entry as: `[YYYY-MM-DD HH:MM:SS] [TRACE_ID] [LEVEL] [module] message`.

6. WHEN an HTTP request is received, THE Dashboard SHALL generate a Trace_ID (first 8 characters of a UUID4 string) and store it in Flask's `g` object via a `before_request` hook registered in `app/__init__.py`.

7. WHILE an HTTP request is being processed, THE Logger SHALL include the Trace_ID from `g` in every log entry produced during that request.

8. WHEN a Scheduler_Job runs (outside an HTTP request context), THE Logger SHALL use a fixed Trace_ID of `scheduler` in log entries produced by that job.

9. WHEN an auditor or manager submits an SLA action (`no_action`, `appeal`, `reappeal`, `approve`, `approve_edit`, `reject`), THE Logger SHALL write a log entry at INFO level containing: action type, `case_id`, and the acting user's alias.

10. WHEN an Excel file is successfully uploaded and parsed, THE Logger SHALL write a log entry at INFO level containing: filename, `row_count`, `auditor_count`, and `duplicate_count`.

11. WHEN a Slack DM is attempted via the Retry_Function, THE Logger SHALL write a log entry at INFO level on success and at WARNING level on each retry attempt, including the recipient alias and attempt number.

12. WHEN all retries for a Slack DM are exhausted, THE Logger SHALL write a log entry at ERROR level containing the recipient alias and the Trace_ID of the originating request or job.

---

### Requirement 4: Slack Notification Retry Logic

**User Story:** As a system operator, I want Slack DM delivery to be retried with exponential backoff on transient failures, so that a brief Slack API outage does not silently drop notifications.

#### Acceptance Criteria

1. THE Dashboard SHALL provide a `_dm_with_retry(client, alias, text, max_retries=3)` function in `app/slack_notify.py` that wraps the existing `_dm()` logic.

2. WHEN `_dm_with_retry` is called and the first attempt fails, THE Retry_Function SHALL wait 2 seconds before the second attempt.

3. WHEN `_dm_with_retry` is called and the second attempt fails, THE Retry_Function SHALL wait 4 seconds before the third attempt.

4. WHEN `_dm_with_retry` is called and the third attempt fails, THE Retry_Function SHALL wait 8 seconds before the fourth attempt.

5. WHEN `_dm_with_retry` succeeds on any attempt, THE Retry_Function SHALL return `True` and SHALL NOT make further attempts.

6. WHEN all `max_retries` attempts are exhausted and every attempt has failed, THE Retry_Function SHALL return `False` and SHALL NOT raise an exception.

7. WHEN `_dm_with_retry` is called and any attempt fails, THE Logger SHALL write a WARNING log entry containing the recipient alias and the current attempt number.

8. WHEN all retries are exhausted, THE Logger SHALL write an ERROR log entry containing the recipient alias and the Trace_ID.

9. THE Dashboard SHALL replace all calls to `_dm()` in `app/slack_notify.py` with calls to `_dm_with_retry()`.

10. THE Dashboard SHALL replace all calls to `_dm()` in `app/blueprints/sla.py` with calls to `_dm_with_retry()`.

11. IF `_dm_with_retry` returns `False` after all retries, THEN THE calling code SHALL log the failure and continue execution without raising an exception.

---

### Requirement 5: Pending SLA Spec Bug Fixes

**User Story:** As a manager or auditor, I want the dashboard data table, upload flow, and SLA deadline logic to behave correctly, so that Phase 2 deadlines are accurate, the Final Judgement column is visible, and the upload page shows the correct behavior description.

#### Acceptance Criteria

**P1 — manager.html table-only include placement**

1. WHEN `manager.html` is rendered, THE Dashboard SHALL place the `{% set show_table_only = true %}{% include 'dashboard/_filters_and_table.html' %}` block after the closing `{% endfor %}{% endif %}` of the leaderboard section, not before it.

2. WHEN `manager.html` is rendered with an active upload, THE Dashboard SHALL display the leaderboard section in full before rendering the data table.

**P5 — Phase 2 SLA deadline reset**

3. WHEN a Phase_2_Upload is processed and an existing `RevertCase` row is found for the same `address_id + audit_date + auditor_login`, THE Upload_Parser SHALL overwrite `sla_deadline` on that `RevertCase` with `upload_obj.uploaded_at + timedelta(hours=48)`.

4. WHEN `_upsert_lifecycle` promotes a `CaseLifecycle` row from `phase1` to `phase2`, THE Upload_Parser SHALL also update `sla_deadline` on the corresponding `RevertCase` to `upload_obj.uploaded_at + timedelta(hours=48)`.

5. WHEN a Phase_2_Upload is processed and the `CaseLifecycle` row already has `current_phase = 'phase2'`, THE Upload_Parser SHALL still overwrite `sla_deadline` on the `RevertCase` with `upload_obj.uploaded_at + timedelta(hours=48)`.

6. IF a `CaseLifecycle` row has `is_closed = True`, THEN THE Upload_Parser SHALL skip the `sla_deadline` reset for that case.

**P6 — Upload warning message**

7. WHEN the upload page (`upload/index.html`) is rendered, THE Dashboard SHALL display the informational message: "New cases are added, existing cases are updated, and duplicates are skipped." in place of any message that says "Previous data is replaced" or "replaces active dataset".

**P7 — Final Judgement column in dashboard**

8. WHEN the data table is rendered for a manager or skip_manager, THE Dashboard SHALL display a "Final Judgement" column as a fixed column in the SLA cycle columns group (alongside Phase, Auditor Action, and Manager Decision).

9. WHEN the data table is rendered for an auditor, THE Dashboard SHALL display a "Final Judgement" column as a fixed column in the SLA cycle columns group.

10. WHEN a `CaseLifecycle` row exists for a case in the `lifecycle_map`, THE Dashboard SHALL populate the "Final Judgement" cell with `lifecycle.final_judgement` or `'—'` if the value is null or empty.

11. WHEN no `CaseLifecycle` row exists for a case in the `lifecycle_map`, THE Dashboard SHALL display `'—'` in the "Final Judgement" cell.

12. THE "Final Judgement" column SHALL be a fixed column rendered directly in `_filters_and_table.html` and SHALL NOT depend on `visible_cols` or `ColumnConfig`.

---

### Requirement 6: 5-Hour Scheduled CSV Export

**User Story:** As a manager or skip manager, I want the system to automatically generate a CSV export every 5 hours containing only finalized cases, so that downstream reporting tools always have a fresh snapshot of completed work without manual intervention.

#### Acceptance Criteria

1. THE Scheduler SHALL run a `run_export_job` APScheduler job every 5 hours.

2. WHEN the export job runs, THE Dashboard SHALL query all `RevertCase` rows where `cycle_stage` is `'closed'` OR `'sla_breached'` OR `'reappeal_reviewed'` OR `'appeal_reviewed'` (i.e., finalized or SLA-expired cases).

3. THE export job SHALL NOT include cases where `cycle_stage` is `'appeal_pending'`, `'reappeal_pending'`, or `NULL` (in-progress cases stay in the system).

4. THE export job SHALL write the results to a CSV file at `exports/rdr_export_YYYYMMDD_HHMMSS.csv` using UTC timestamp in the filename.

5. THE Dashboard SHALL create the `exports/` directory at the workspace root if it does not already exist.

6. THE exported CSV SHALL include the following columns in order: `address_id`, `audit_date`, `auditor_login`, `manager`, `week`, `month`, `qc2_judgement`, `qc2_reason`, `qc2_sub_reason`, `auditresolution`, `criticality`, `cycle_stage`, `final_judgement`, `auditor_action_type`, `auditor_action_at`, `auditor_submitted_remarks`, `manager_action_type`, `manager_action_at`, `manager_review_remarks`, `manager_rejection_remarks`, `sla_deadline`, `upload_id`.

7. WHEN the export job completes successfully, THE Scheduler SHALL log an INFO entry to `logs/scheduler.log` containing: job name, filename written, row count, and duration.

8. WHEN the export job fails (e.g., disk write error), THE Scheduler SHALL log an ERROR entry and continue without crashing the scheduler.

9. THE `exports/` directory SHALL be listed in `.gitignore`.

10. THE export job SHALL be registered in `_start_scheduler()` in `app/__init__.py` alongside the existing four jobs.

---

### Requirement 7: 1-Year Data Archiving with 11-Month Warning

**User Story:** As a system operator, I want the system to warn me at 11 months and enforce data deletion at 1 year, so that the database does not grow unbounded and compliance requirements are met.

#### Acceptance Criteria

1. THE Scheduler SHALL run an `run_archiving_check` APScheduler job once daily (every 24 hours).

2. WHEN the archiving job runs, THE Dashboard SHALL query all `Upload` rows where `uploaded_at` is older than 11 months (335 days) but not yet 12 months (365 days) old.

3. FOR each `Upload` found in criterion 2, WHEN no Slack warning has been sent for that upload yet, THE Scheduler SHALL send a Slack DM to all skip_manager aliases (`shobhb`, `sowkatta`, `rchettri`) warning that the upload's data will be deleted in approximately 30 days.

4. THE `Upload` model SHALL gain a `archive_warned_at` DateTime column (nullable) to track when the 11-month warning was sent. This requires a new Alembic migration.

5. WHEN the archiving job runs, THE Dashboard SHALL query all `Upload` rows where `uploaded_at` is older than 12 months (365 days).

6. FOR each `Upload` found in criterion 5, THE Dashboard SHALL delete all associated `RevertCase`, `CaseLifecycle`, `CaseVersionHistory`, and `AuditorManagerHistory` rows for that upload, then delete the `Upload` row itself.

7. WHEN deletion completes for an upload, THE Scheduler SHALL log an INFO entry to `logs/scheduler.log` containing: upload_id, filename, row count deleted, and timestamp.

8. WHEN the archiving job sends a warning DM, THE Scheduler SHALL use `_dm_with_retry()` and set `upload.archive_warned_at = datetime.utcnow()` after a successful send.

9. THE archiving job SHALL be registered in `_start_scheduler()` in `app/__init__.py`.

10. WHEN the archiving job fails for any reason, THE Scheduler SHALL log an ERROR entry and continue without crashing the scheduler.

---

### Requirement 8: Holiday Calendar

**User Story:** As an L6 skip manager, I want to upload or set holidays so that SLA timers are paused on those days and auditors are not penalized for inactivity during official holidays.

#### Acceptance Criteria

1. THE Dashboard SHALL provide a `Holiday` database model with columns: `id`, `date` (String `YYYY-MM-DD`, unique, indexed), `description` (String, nullable), `created_by` (FK to `user.id`), `created_at` (DateTime).

2. THE Dashboard SHALL provide a new Alembic migration that creates the `holiday` table.

3. WHEN a user with `skip_manager` role navigates to `GET /admin/holidays`, THE Dashboard SHALL render a page listing all existing holidays and a form to add new ones.

4. WHEN a skip_manager submits `POST /admin/holidays` with a valid `date` (YYYY-MM-DD) and optional `description`, THE Dashboard SHALL insert a new `Holiday` row and redirect back to the holidays page.

5. WHEN a skip_manager submits `POST /admin/holidays/delete/<id>`, THE Dashboard SHALL delete the `Holiday` row with that id.

6. WHEN the `sla_breach_check` job runs and evaluates whether a case has breached its SLA, THE Dashboard SHALL exclude any days in the `Holiday` table from the elapsed time calculation.

7. WHEN calculating whether `sla_deadline` has passed, THE Dashboard SHALL add 48 hours for each holiday date that falls within the window `[upload.uploaded_at, sla_deadline]`.

8. THE holiday-aware SLA check SHALL be implemented as a helper function `_effective_deadline(sla_deadline, uploaded_at)` in `app/sla_scheduler.py` that returns the adjusted deadline.

9. THE `_effective_deadline` function SHALL query the `Holiday` table once per job run (not per case) and pass the holiday set to each case evaluation.

10. WHEN a user with a role other than `skip_manager` attempts to access `/admin/holidays`, THE Dashboard SHALL return HTTP 403.

11. THE holiday management routes SHALL be registered in a new `admin` blueprint at `/admin/*`.

---

### Requirement 9: Abstract Storage Layer

**User Story:** As a developer, I want file uploads to go through an abstract storage interface so that switching from local disk to AWS S3 requires only a configuration change, not code changes.

#### Acceptance Criteria

1. THE Dashboard SHALL provide a `app/storage.py` module defining an abstract `StorageBackend` base class with the following interface:
   - `save(filename: str, file_obj) -> str` — saves the file and returns the storage path/key
   - `get_path(filename: str) -> str` — returns the local filesystem path for reading (for openpyxl compatibility)
   - `delete(filename: str) -> None` — deletes the file

2. THE Dashboard SHALL provide a `LocalStorage` class in `app/storage.py` that implements `StorageBackend` using the existing `UPLOAD_FOLDER` config value.

3. THE Dashboard SHALL provide a `S3Storage` class stub in `app/storage.py` that implements `StorageBackend` with `boto3` calls, raising `NotImplementedError` if `boto3` is not installed.

4. THE Dashboard SHALL provide a `get_storage()` factory function in `app/storage.py` that returns a `LocalStorage` instance when `config.STORAGE_BACKEND == 'local'` (default) and an `S3Storage` instance when `config.STORAGE_BACKEND == 's3'`.

5. THE `upload.py` blueprint SHALL replace direct `f.save(filepath)` and `os.remove(filepath)` calls with calls to `get_storage().save(...)` and `get_storage().delete(...)`.

6. THE `upload.py` blueprint SHALL use `get_storage().get_path(filename)` when passing the filepath to `_stream_parse_and_insert()` and `_seed_auditor_profiles()`.

7. THE `config.py` SHALL add a `STORAGE_BACKEND` config key defaulting to `'local'`.

8. THE `LocalStorage.save()` method SHALL behave identically to the current `f.save(filepath)` call — saving to `UPLOAD_FOLDER` with the secured filename.

9. THE `LocalStorage.get_path()` method SHALL return `os.path.join(UPLOAD_FOLDER, filename)`.

10. THE `LocalStorage.delete()` method SHALL call `os.remove(path)` inside a `try/except OSError` so a missing file does not raise.

11. THE storage abstraction SHALL NOT require any database migration.
