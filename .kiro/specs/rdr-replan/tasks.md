# Implementation Plan: rdr-replan

## Overview

Collapse the two-phase appeal/re-appeal lifecycle into a single appeal phase, introduce bot-driven file ingestion via HTTP callbacks, add an automated Auditor Remarks Excel posting job, and close cases via a Final Judgement File. New quality metrics (Pre-Appeal Quality, Post-Appeal/Final Quality, QC Override Rate) are added to the dashboard.

Implementation follows strict dependency order: schema first, then models, then config, then backend logic removal, then frontend removal, then new endpoints, then new metrics, then new scheduler job, then bot integration.

## Tasks

- [x] 1. Create Alembic migration 010_rdr_replan.py
  - Create `migrations/versions/010_rdr_replan.py` (use next sequential number after existing migrations)
  - In `upgrade()`, use `batch_alter_table` for SQLite compatibility throughout
  - Drop from `revert_case`: `auditor_reappeal_judgement`, `auditor_reappeal_final_judgement`, `auditor_reappeal_call_remarks`, `auditor_reappeal_submitted_remarks`, `manager_reappeal_review_remarks`
  - Drop from `case_lifecycle`: `phase2_upload_id`, `phase2_sla_deadline`, `phase2_auditor_action`, `phase2_auditor_action_at`, `phase2_auditor_remarks`, `phase2_manager_action`, `phase2_manager_action_at`, `phase2_manager_remarks`, `phase2_manager_rejection_remarks`
  - Add to `upload`: `remarks_excel_posted_at` (DateTime, nullable=True)
  - Implement `downgrade()` to restore all dropped columns and remove the added column
  - _Requirements: 7.1, 7.2, 6.9, 11.1, 11.2, 11.3, 11.4, 11.5, 11.6_

- [x] 2. Update app/models.py — remove re-appeal columns, add remarks_excel_posted_at
  - Remove from `RevertCase`: `auditor_reappeal_judgement`, `auditor_reappeal_final_judgement`, `auditor_reappeal_call_remarks`, `auditor_reappeal_submitted_remarks`, `manager_reappeal_review_remarks`
  - Remove from `CaseLifecycle`: `phase2_upload_id`, `phase2_sla_deadline`, `phase2_auditor_action`, `phase2_auditor_action_at`, `phase2_auditor_remarks`, `phase2_manager_action`, `phase2_manager_action_at`, `phase2_manager_remarks`, `phase2_manager_rejection_remarks`
  - Add to `Upload`: `remarks_excel_posted_at = db.Column(db.DateTime, nullable=True)`
  - Update `CaseLifecycle.__repr__` to remove phase2 reference if present
  - _Requirements: 7.3, 6.9_

- [x] 3. Update Flask config.py — add SLACK_CHANNEL_ID and BOT_API_SECRET
  - Add `SLACK_CHANNEL_ID = os.environ.get('SLACK_CHANNEL_ID', 'C0B2FUB6AK0')` to the `Config` class
  - Add `BOT_API_SECRET = os.environ.get('BOT_API_SECRET', '')` to the `Config` class
  - Log a startup warning if `BOT_API_SECRET` is empty (add to `create_app` or config validation)
  - _Requirements: 10.8, 14.1, 14.2_

- [x] 4. Remove re-appeal from app/blueprints/sla.py
  - [x] 4.1 Remove `"reappeal"` from valid actions in `auditor_action()`
    - Change the valid action check from `{'no_action', 'appeal', 'reappeal'}` to `{'no_action', 'appeal'}`
    - Remove the phase-aware action validation block (the `if lifecycle: current_phase` checks)
    - Remove the `elif action == 'reappeal':` branch entirely
    - In `no_action` branch: remove the `phase`/`phase2` conditional — always write `phase1_auditor_action`, always set `final_judgement = 'Not Appealed'`
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 7.4_

  - [x] 4.2 Remove phase2 lifecycle writes from `manager_action()`
    - Remove `is_reappeal = case.cycle_stage == 'reappeal_pending'` and all `if is_reappeal:` branches
    - In `approve` branch: always write `phase1_manager_*` fields; set `lifecycle.final_judgement = 'Appeal Approved'`; set `lifecycle.is_closed = True` (no phase 2)
    - In `approve_edit` branch: always write `phase1_manager_*` fields; set `lifecycle.final_judgement = 'Appeal Approved & Edited'`; set `lifecycle.is_closed = True`
    - In `reject` branch: always write `phase1_manager_*` fields; set `lifecycle.final_judgement = 'Appeal Rejected'`; set `lifecycle.is_closed = True`
    - Remove references to `case.manager_reappeal_review_remarks`, `case.auditor_reappeal_submitted_remarks`
    - _Requirements: 5.2, 5.3, 5.4, 5.5, 5.6_

  - [x] 4.3 Remove phase2 references from `_process_sla_breaches()`
    - In the breached-pending loop: remove the `phase`/`phase2` conditional — always write `phase1_auditor_action = 'sla_breached'`; always set `final_judgement = 'Appeal SLA Breached'`
    - In the breached-manager loop: remove the `phase`/`phase2` conditional — always write `phase1_manager_action = 'sla_breached'`; always set `final_judgement = 'Appeal SLA Breached'`
    - _Requirements: 7.14_

  - [x] 4.4 Remove re-appeal phase labels from `_send_breach_notifications()`
    - Remove the ternary `'Re-Appeal SLA Breach' if ... else 'Appeal SLA Breach'` expressions
    - Replace with the fixed string `'Appeal SLA Breach'` in both the auditor and manager notification loops
    - _Requirements: 7.15_

  - [x] 4.5 Write property test for re-appeal action rejection (Property 7)
    - **Property 7: Re-appeal action returns 400**
    - For any `RevertCase` in any state, submitting `action = "reappeal"` to `POST /sla/action/<case_id>` SHALL return HTTP 400 with `{"error": "invalid action"}`
    - Use `@given(st.integers(min_value=1))` with a seeded test case; tag: `# Feature: rdr-replan, Property 7`
    - **Validates: Requirements 4.2, 7.4**

- [x] 5. Remove re-appeal from app/blueprints/upload.py
  - [x] 5.1 Remove `_detect_phase()` function and all call sites
    - Delete the `_detect_phase()` function entirely
    - Remove all `row_phase = _detect_phase(row_dict, col)` calls in `_stream_parse_and_insert`
    - Remove the phase mismatch detection block (the `phase1_count`/`phase2_count` scan and `session['phase_mismatch']` logic)
    - Remove the `confirm_phase` route and its template reference (or leave route but remove phase detection trigger)
    - _Requirements: 7.9_

  - [x] 5.2 Remove re-appeal fields from `KNOWN_COLUMNS`, `UPSERT_COMPARE_FIELDS`, and `_build_revert_case_kwargs()`
    - Remove from `KNOWN_COLUMNS`: `'auditor_reappeal_judgement'`, `'auditor_reappeal_final_judgement'`, `'auditor_reappeal_call_remarks'`
    - Remove from `UPSERT_COMPARE_FIELDS`: `'auditor_reappeal_judgement'`, `'auditor_reappeal_final_judgement'`, `'auditor_reappeal_call_remarks'`
    - Remove from `_build_revert_case_kwargs()`: the three `auditor_reappeal_*` keyword arguments
    - _Requirements: 7.10, 7.11, 7.12_

  - [x] 5.3 Simplify `_upsert_lifecycle()` — remove phase2 promotion
    - Remove the `if lc.current_phase == 'phase1' and row_phase == 'phase2':` promotion block
    - Remove the `phase2_upload_id`, `phase2_sla_deadline` assignments
    - Remove the `rc.sla_deadline` / `rc.sla_status` reset that was tied to phase2 promotion
    - All rows are now treated as phase1; `_upsert_lifecycle` no longer takes a `row_phase` parameter
    - Update all call sites to remove the `row_phase` argument
    - _Requirements: 7.9_

- [x] 6. Remove re-appeal from frontend — templates and dashboard.py
  - [x] 6.1 Remove re-appeal stats and filters from `dashboard.py`
    - In `_build_stats()`: remove `re` counter (`auditor_reappeal_judgement`), remove `reappeals` and `reapp_pct` from the returned dict, remove `sla_reappealed` stat
    - In `_apply_filters()`: remove the `reappeal = args.get('f_reappeal', ...)` variable and its filter block; remove `sla_tab == 'reappealed'` branch
    - In `_build_filter_options()`: remove the `'reappeals'` key from the returned dict
    - Remove `auditor_reappeal_judgement`, `auditor_reappeal_final_judgement`, `auditor_reappeal_call_remarks` from `MANAGER_TABLE_COLS` and `AUDITOR_TABLE_COLS`
    - _Requirements: 7.16, 7.17, 7.18, 7.19_

  - [x] 6.2 Remove re-appeal UI elements from dashboard templates
    - In `app/templates/dashboard/auditor.html`: remove Re-Appeal button, Re-Appeal action column, Re-Appeal SLA tab, Re-Appeal remarks column, and any `f_reappeal` filter input
    - In `app/templates/dashboard/manager.html`: remove Re-Appeal column, Re-Appeal tab, and any `f_reappeal` filter input
    - In `app/templates/upload/confirm_phase.html`: remove or simplify if phase detection is removed
    - _Requirements: 4.5, 4.6, 7.7, 7.8_

- [x] 7. Create app/blueprints/bot_api.py — new bot API blueprint
  - [x] 7.1 Implement `_check_secret()` helper
    - Read `X-Bot-Api-Secret` header from `request.headers`
    - Compare against `current_app.config['BOT_API_SECRET']` using `hmac.compare_digest`
    - Return `False` if either value is empty or they do not match
    - Never log the secret value
    - _Requirements: 14.3, 14.4_

  - [x] 7.2 Implement `POST /api/bot/ingest` endpoint
    - No `@login_required`; authenticate via `_check_secret()` → return 401 if fails
    - Parse JSON body: extract `file_path`; return 422 if path does not exist
    - Deactivate all existing uploads (`Upload.query.update({'is_active': False})`)
    - Create a new `Upload` row with `is_active=True`, `uploaded_by` set to a system user id (or 0/None), `filename` derived from `file_path`
    - Call `_stream_parse_and_insert(file_path, upload.id, upload)` from `upload.py`
    - On success: set `upload.row_count`, `upload.auditor_count`, `upload.columns_present`; commit
    - Trigger `send_upload_notifications(upload.id, current_app._get_current_object())` in a non-blocking try/except
    - Return `{"row_count": ..., "auditor_count": ..., "upload_id": ...}` with HTTP 200
    - Return 500 with JSON error body on unhandled exception; log the exception
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8, 1.9, 2.1_

  - [x] 7.3 Implement `POST /api/bot/ingest-final-judgement` endpoint
    - No `@login_required`; authenticate via `_check_secret()` → return 401 if fails
    - Parse JSON body: extract `file_path`; return 422 if path does not exist
    - Parse the Excel file with openpyxl; for each row extract `address_id`, `audit_date`, `auditor_login`, `final_judgement`
    - Skip rows missing any of the three key fields; increment `skipped_count`
    - For each valid row: upsert `CaseLifecycle` by `(address_id, audit_date, auditor_login)` — set `final_judgement` and `is_closed = True`; increment `processed_count`
    - Return `{"processed_count": ..., "skipped_count": ...}` with HTTP 200
    - Return 422 on file-not-found; 500 on parse/unhandled error
    - _Requirements: 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 8.7, 8.8, 8.9, 8.10_

  - [x] 7.4 Register bot_api blueprint in app/__init__.py
    - Import `bot_api` blueprint and register with `url_prefix='/api/bot'`
    - _Requirements: 1.9, 8.9_

  - [x] 7.5 Write property test for invalid secret rejection (Property 1)
    - **Property 1: Invalid secrets are always rejected**
    - For any string value as `X-Bot-Api-Secret` that is not equal to the configured `BOT_API_SECRET`, both endpoints SHALL return HTTP 401 and SHALL NOT process the request body
    - Use `@given(st.text())` filtering out the correct secret; test both `/api/bot/ingest` and `/api/bot/ingest-final-judgement`; tag: `# Feature: rdr-replan, Property 1`
    - **Validates: Requirements 1.3, 8.3, 14.3**

  - [x] 7.6 Write property test for active upload invariant (Property 8)
    - **Property 8: Active upload invariant after bot-triggered ingestion**
    - For any sequence of bot-triggered ingest calls, after each call completes successfully, exactly one `Upload` row SHALL have `is_active = True`
    - Use `@given(st.integers(min_value=1, max_value=10))` to drive N sequential ingest calls; tag: `# Feature: rdr-replan, Property 8`
    - **Validates: Requirements 2.1**

- [x] 8. Add new metric functions to app/blueprints/dashboard.py
  - [x] 8.1 Implement `_calc_pre_appeal_quality(cases)`
    - Formula: `(len(cases) - ai_count - bi_count) / len(cases) * 100`
    - Return `0.0` when `len(cases) == 0`
    - Return a `float` in `[0.0, 100.0]`
    - Wire into `_build_stats()`: replace the inline `pre_appeal_quality` calculation with a call to `_calc_pre_appeal_quality(cases)`
    - _Requirements: 2.3, 2.4, 2.5_

  - [x] 8.2 Implement `_calc_post_appeal_quality(cases)`
    - Placeholder: return `0.0` until formula is confirmed
    - Add a `# TODO: replace with confirmed formula` comment
    - Wire into `_build_stats()`: add `post_appeal_quality` key using this function
    - _Requirements: 9.1, 9.2_

  - [x] 8.3 Implement `_calc_qc_override_rate(cases)`
    - Query `CaseLifecycle` rows for cases where `manager_action_type IN ('approve', 'approve_edit')` and `final_judgement = 'Rejected'`
    - Denominator: total cases where `manager_action_type IN ('approve', 'approve_edit')`
    - Return `0.0` when denominator is zero
    - Return a `float` in `[0.0, 100.0]`
    - Wire into `_build_stats()`: add `qc_override_rate` key using this function
    - _Requirements: 9.3, 9.4, 9.5_

  - [x] 8.4 Write property test for Pre-Appeal Quality denominator guard (Property 2)
    - **Property 2: Pre-Appeal Quality denominator guard**
    - For any list of `RevertCase` objects (including empty list), `_calc_pre_appeal_quality(cases)` SHALL return a float in `[0.0, 100.0]` and SHALL NOT raise `ZeroDivisionError`; empty list → `0.0`
    - Use `@given(st.lists(case_strategy()))` with a minimal `case_strategy()` that generates objects with `qc2_judgement`; tag: `# Feature: rdr-replan, Property 2`
    - **Validates: Requirements 2.3, 2.5**

  - [x] 8.5 Write property test for QC Override Rate denominator guard (Property 3)
    - **Property 3: QC Override Rate denominator guard**
    - For any list of `RevertCase` objects (including lists where no case has `manager_action_type` in `{'approve', 'approve_edit'}`), `_calc_qc_override_rate(cases)` SHALL return a float in `[0.0, 100.0]` and SHALL NOT raise `ZeroDivisionError`
    - Use `@given(st.lists(case_strategy()))` with `manager_action_type` included in the strategy; tag: `# Feature: rdr-replan, Property 3`
    - **Validates: Requirements 9.3, 9.4**

- [x] 9. Checkpoint — ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 10. Add run_remarks_excel_poster to app/sla_scheduler.py
  - [x] 10.1 Implement `run_remarks_excel_poster(app)`
    - Query: `Upload.uploaded_at + timedelta(hours=48) < now AND Upload.remarks_excel_posted_at IS NULL`
    - For each eligible Upload: load all `RevertCase` rows for that `upload_id`
    - Build Excel with openpyxl: sheet named `"Remarks"`, columns = all columns from `Upload.columns_present` (parsed from JSON) + six action columns in order: `auditor_action_type`, `auditor_submitted_remarks`, `manager_action_type`, `manager_review_remarks`, `manager_rejection_remarks`, `cycle_stage`
    - Write one row per `RevertCase`; use `getattr(case, col, '') or ''` for each cell value
    - Save workbook to a `BytesIO` buffer; post to Slack channel `C0B2FUB6AK0` using `client.files_upload_v2(channels='C0B2FUB6AK0', file=buffer.getvalue(), filename=f"Auditor Remarks Excel — {upload.filename} — {timestamp}.xlsx")`
    - On Slack success: set `upload.remarks_excel_posted_at = now`; commit
    - On Slack failure: do NOT set `remarks_excel_posted_at` (retry on next run)
    - Wrap each Upload in its own `try/except`; log errors via `scheduler_logger`
    - Log structured timing in `finally`: `start`, `end`, `uploads_processed`, `uploads_failed`
    - Return immediately (no Slack calls) if no eligible Uploads found
    - _Requirements: 6.1, 6.2, 6.3, 6.4, 6.5, 6.6, 6.7, 6.8, 6.10, 12.1, 12.2, 12.3, 12.4, 12.5_

  - [x] 10.2 Remove `sla_status = 'reappealed'` from `run_manager_digest()` query
    - Change `RevertCase.sla_status.in_(['appealed', 'reappealed'])` to `RevertCase.sla_status.in_(['appealed'])`
    - _Requirements: 7.13_

  - [x] 10.3 Write property test for Auditor Remarks Excel column correctness (Property 4)
    - **Property 4: Auditor Remarks Excel contains exactly the right columns**
    - For any `Upload` with any non-empty `columns_present` JSON list, the generated Excel SHALL contain all columns from `columns_present` PLUS exactly the six action columns, with no duplicates and no missing columns
    - Use `@given(st.lists(st.sampled_from(ALL_KNOWN_COLUMNS), min_size=1, unique=True))` to drive `columns_present`; tag: `# Feature: rdr-replan, Property 4`
    - **Validates: Requirements 6.4**

  - [x] 10.4 Write property test for remarks Excel posting idempotency (Property 5)
    - **Property 5: Remarks Excel posting idempotency guard**
    - For any `Upload` where `remarks_excel_posted_at` is already set (not NULL), running `run_remarks_excel_poster` SHALL NOT call `files_upload_v2` for that Upload and SHALL NOT modify `remarks_excel_posted_at`
    - Use `@given(upload_strategy(posted=True))` with a mock Slack client; tag: `# Feature: rdr-replan, Property 5`
    - **Validates: Requirements 6.8**

- [x] 11. Register remarks_excel_poster job in app/__init__.py
  - Import `run_remarks_excel_poster` from `app.sla_scheduler`
  - Add APScheduler job in `_start_scheduler()`:
    ```python
    scheduler.add_job(
        lambda: run_remarks_excel_poster(app),
        'interval',
        minutes=15,
        id='remarks_excel_poster',
        replace_existing=True
    )
    ```
  - _Requirements: 12.1_

- [x] 12. Create bot-reference/slack-file-bot/flask_notifier.py
  - [x] 12.1 Implement `FlaskNotifier` class
    - `__init__(self, base_url: str, secret: str)` — store both values
    - `notify(self, file_type: str, local_path: str) -> None`:
      - Map `FileType.DAILY_REVERT` (or string `"daily_revert"`) → POST `{base_url}/api/bot/ingest`
      - Map `FileType.FINAL_JUDGEMENT` (or string `"final_judgement"`) → POST `{base_url}/api/bot/ingest-final-judgement`
      - JSON body: `{"file_path": local_path, "file_type": file_type}`
      - Header: `X-Bot-Api-Secret: {secret}`
      - Log non-2xx responses with status code and response body
      - Log connection errors and timeouts
      - Never raise; always return `None`
    - _Requirements: 10.1, 10.2, 10.3, 10.4, 10.5, 10.7_

  - [x] 12.2 Wire `FlaskNotifier` into `SlackFileBot._handle_file_event()` in bot.py
    - After Step 9 (log transfer completion) and before Step 10 (cleanup), add:
      ```python
      if self.config.flask_app_base_url:
          from flask_notifier import FlaskNotifier
          notifier = FlaskNotifier(
              base_url=self.config.flask_app_base_url,
              secret=self.config.bot_api_secret,
          )
          notifier.notify(file_type.value, transfer_result.destination_path)
      ```
    - _Requirements: 10.1, 10.2, 10.3_

- [x] 13. Extend bot Config dataclass and config.yaml.template
  - [x] 13.1 Add `flask_app_base_url` and `bot_api_secret` to `Config` dataclass in `bot-reference/slack-file-bot/config.py`
    - Add `flask_app_base_url: str = "http://127.0.0.1:5000"` field
    - Add `bot_api_secret: str = ""` field
    - Add startup warning log when `bot_api_secret` is empty (in `ConfigManager.load_config` or `SlackFileBot.__init__`)
    - Add `flask_app_base_url` and `bot_api_secret` to `_get_default_config()` return dict
    - Add `flask_app_base_url` and `bot_api_secret` to `_load_from_env()` string fields list (env vars: `FLASK_APP_BASE_URL`, `BOT_API_SECRET`)
    - _Requirements: 13.1, 13.2, 13.3, 13.4_

  - [x] 13.2 Update `bot-reference/config.yaml.template` with integration section
    - Add at the end of the file:
      ```yaml
      # ============================================================================
      # FLASK APP INTEGRATION
      # ============================================================================
      integration:
        flask_app_base_url: "http://127.0.0.1:5000"
        bot_api_secret: ""
      ```
    - _Requirements: 13.1_

  - [x] 13.3 Write property test for Final Judgement File upsert selectivity (Property 6)
    - **Property 6: Final Judgement File upsert does not close absent cases**
    - For any set of existing `CaseLifecycle` rows and any Final Judgement File containing a strict subset of those case keys, after processing, only matched cases SHALL have `is_closed = True`; all others SHALL retain their original `is_closed` value
    - Use `@given(st.lists(lifecycle_strategy()), st.lists(fj_row_strategy()))` with a subset relationship enforced; tag: `# Feature: rdr-replan, Property 6`
    - **Validates: Requirements 8.7**

- [x] 14. Final checkpoint — ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for faster MVP
- Each task references specific requirements for traceability
- Checkpoints ensure incremental validation
- Property tests validate universal correctness properties (Hypothesis library, minimum 100 iterations each)
- Unit tests validate specific examples and edge cases
- The migration file number (010) assumes the current latest is 009; verify with `flask db history` before creating
- The `bot_api` blueprint uses no `@login_required`; all authentication is via `hmac.compare_digest` on `X-Bot-Api-Secret`
- `run_remarks_excel_poster` uses `files_upload_v2` — verify the installed `slack_sdk` version supports this method
- All property tests should be tagged with `# Feature: rdr-replan, Property N: <property_text>` for traceability
