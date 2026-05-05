# Implementation Plan: RDR Dashboard Upgrade

## Overview

Incrementally extend the existing Flask application with a three-tier role system (`skip_manager`, `manager`, `auditor`), dynamic auditor-to-manager mapping, ~50 new `RevertCase` columns, two new database tables (`AuditorManagerHistory` and `ColumnConfig`), role-specific dynamic column display, enhanced profile pages, skip-manager UI features, and removal of the Resolution Types pie chart from the auditor view.

All implementation is in Python (Flask/SQLAlchemy) with Jinja2 templates. Property-based tests use **Hypothesis**.

---

## Tasks

- [x] 1. Extend data models and create database migrations
  - [x] 1.1 Add new columns to `RevertCase` model in `app/models.py`
    - Add all 43 new columns listed in Requirement 6.1: `critical_score`, `disagreement_type`, `qc1_audit_date`, `qc2_audit_date`, `qc2_auditor_login`, `remarks`, `auditresolutionsource1p`, `auditresolutionsource3p`, `auditresolutionsource3`, `auditor_appeal_date`, `auditor_appeal_remarks`, `month`, `podcheck`, `qc1_podcheck`, `q_geofence`, `deviation`, `re_deviation`, `sacomment`, `level`, `source`, `zip_identifier`, `post_source`, `type`, `scope`, `version`, `confidence`, `tolerance`, `latitude`, `longitude`, `qc1_dhdecoded`, `pdldecoded`, `qc1_pdldecoded`, `dhtype`, `qc1_dhtype`, `auditor_suggested_dp`, `auditor_suggested_re`, `qc1_suggested_dp`, `qc1_suggested_re`, `qc2_queueid`, `a_appeal_timestamp`, `qcincorrectreason`, `qcincorrectsubreason`
    - All new columns are `String` or `Text`, all `nullable=True`
    - _Requirements: 6.1_

  - [x] 1.2 Add `columns_present` column to `Upload` model in `app/models.py`
    - Add `columns_present = db.Column(db.Text, nullable=True)` to store a JSON-serialised list of column name strings
    - _Requirements: 13.1, 13.3, 14.5_

  - [x] 1.3 Add `AuditorManagerHistory` model to `app/models.py`
    - Define the model with columns: `id`, `auditor_login`, `manager_login`, `effective_date`, `upload_id`
    - Add composite unique constraint `uq_amh_auditor_manager_date` on `(auditor_login, manager_login, effective_date)`
    - Add index on `auditor_login`
    - _Requirements: 4.1, 4.3_

  - [x] 1.4 Add `ColumnConfig` model to `app/models.py`
    - Define the model with columns: `id`, `column_name` (unique, indexed), `show_in_auditor_dashboard`, `decided_by` (FK to `user.id`), `decided_at`
    - _Requirements: 5.1_

  - [x] 1.5 Create Alembic migration for new tables and `Upload.columns_present`
    - Create `migrations/versions/XXXX_rdr_dashboard_upgrade_tables.py`
    - Add `columns_present` column to `upload` table
    - Create `auditor_manager_history` table with all columns, FK, unique constraint, and index
    - Create `column_config` table with all columns, FK, unique constraint, and index
    - Implement `downgrade()` that reverses all changes
    - Use `batch_alter_table` for SQLite compatibility
    - _Requirements: 14.2, 14.3, 14.5_

  - [x] 1.6 Create Alembic migration for `RevertCase` extended columns
    - Create `migrations/versions/YYYY_revert_case_extended_columns.py` that revises the previous migration
    - Add all 43 new columns from task 1.1 using `batch_alter_table`
    - Implement `downgrade()` that drops all added columns
    - _Requirements: 14.1, 14.4_

- [x] 2. Implement role assignment logic in `auth.py`
  - [x] 2.1 Add `SKIP_MANAGER_ALIASES` constant and `assign_role()` function to `auth.py`
    - Define `SKIP_MANAGER_ALIASES = frozenset({'sowkatta', 'shobhb'})`
    - Implement `assign_role(alias, stored_role)` as a pure function per the design spec
    - Logic: skip manager aliases → `'skip_manager'`; alias in manager DB list → `'manager'`; stored elevated role → retain; else → `'auditor'`
    - Never downgrade `skip_manager` or `manager` to `auditor`
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6_

  - [ ]* 2.2 Write property tests for `assign_role()` in `tests/test_role_assignment.py`
    - **Property 1: Role assignment is deterministic for skip managers** — for any stored role, `assign_role(alias, stored_role)` returns `'skip_manager'` for all aliases in `SKIP_MANAGER_ALIASES`
    - **Property 2: Role assignment never downgrades elevated roles** — for any alias not in `SKIP_MANAGER_ALIASES` and stored role in `{'skip_manager', 'manager'}`, result is never `'auditor'`
    - **Property 3: Role assignment is a total function** — for any alias string, `assign_role(alias, None)` returns exactly one of `'skip_manager'`, `'manager'`, `'auditor'`
    - **Validates: Requirements 1.1, 1.2, 1.3, 1.4, 1.5, 1.6**

  - [x] 2.3 Integrate `assign_role()` into the `login()` route in `auth.py`
    - Call `assign_role(alias, user.role)` on every successful login
    - Update `user.role` with the returned value before calling `login_user(user)`
    - Update the existing role-check logic to recognise `skip_manager` as an elevated role
    - _Requirements: 1.1, 1.2, 1.3, 1.4_

  - [x] 2.4 Add `validate_alias()` helper function to `auth.py`
    - Returns `True` if alias length >= 3, `False` otherwise
    - _Requirements: 2.2_

  - [ ]* 2.5 Write property tests for `validate_alias()` in `tests/test_alias_validation.py`
    - **Property 5: Alias validation rejects short strings** — any string of length < 3 returns `False`; any string of length >= 3 returns `True`
    - **Validates: Requirement 2.2**

  - [x] 2.6 Implement `POST /add-alias` route in `auth.py`
    - Restrict to `skip_manager` role; return HTTP 403 otherwise
    - Validate alias length >= 3; return HTTP 400 with `{error: 'alias_too_short'}` if invalid
    - Accept `role` parameter in `{'manager', 'skip_manager'}`
    - If alias already exists with `manager` or `skip_manager` role, return informational JSON with no change
    - Otherwise upsert `User` with the given role and return `{ok: true, username, role}`
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6_

  - [ ]* 2.7 Write property tests for add-alias round trip in `tests/test_alias_validation.py`
    - **Property 4: Add-alias round trip persists the correct role** — for any valid alias and target role in `{'manager', 'skip_manager'}`, after calling the endpoint, `User.query.filter_by(username=alias).first().role` equals the submitted role
    - **Property 6: Add-alias is idempotent for already-elevated users** — calling add-alias on an existing elevated user leaves role unchanged and returns non-error response
    - **Validates: Requirements 2.3, 2.4, 2.5, 2.6**

- [ ] 3. Checkpoint — Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 4. Upgrade the Excel upload parser in `upload.py`
  - [x] 4.1 Add `KNOWN_COLUMNS` constant and `_detect_unknown_cols()` function to `upload.py`
    - Define `KNOWN_COLUMNS` as a `frozenset` containing all known `RevertCase` column names (existing + new from Requirement 6)
    - Implement `_detect_unknown_cols(headers)` returning `sorted(set(headers) - KNOWN_COLUMNS - {''})`
    - _Requirements: 5.2, 13.1_

  - [x] 4.2 Add `normalise_audit_date()` helper to `upload.py`
    - Accepts a raw value (datetime object, string with time component, or plain date string)
    - Returns a 10-character `YYYY-MM-DD` string via `str(v)[:10]`
    - Returns empty string for falsy input
    - _Requirements: 6.4_

  - [ ]* 4.3 Write property tests for `normalise_audit_date()` in `tests/test_upload_parser.py`
    - **Property 17: audit_date normalisation** — for any date string, datetime string, or datetime object, the result is exactly 10 characters and matches `YYYY-MM-DD` pattern
    - **Validates: Requirement 6.4**

  - [x] 4.4 Modify `_stream_parse_and_insert()` to capture `columns_present` and detect unknown columns
    - After reading headers, compute `columns_present = set(h for h in headers if h)`
    - Compute unknown columns via `_detect_unknown_cols(headers)` and store in `flask.session['pending_unknown_cols']`
    - Serialise `columns_present` as JSON and store on `upload.columns_present`
    - _Requirements: 5.2, 13.1, 13.3_

  - [ ]* 4.5 Write property test for column presence round trip in `tests/test_upload_parser.py`
    - **Property 11: Column presence set round trip** — for any Excel file with known headers H, after uploading, `set(json.loads(upload.columns_present))` equals H
    - **Validates: Requirement 13.1**

  - [x] 4.6 Fix manager column handling in `_stream_parse_and_insert()`
    - Detect whether `'manager'` is in `columns_present`
    - If present: read manager value from each row as before
    - If absent: assign `'sowkatta'` as the manager for every row; never fall back to `ops_acl`
    - _Requirements: 3.1, 3.2, 3.4_

  - [ ]* 4.7 Write property tests for manager column handling in `tests/test_upload_parser.py`
    - **Property 7: Manager column round trip** — for any synthetic dataset with a `manager` column, every `RevertCase.manager` equals the corresponding Excel row value
    - **Property 8: No-manager-column defaults to sowkatta** — for any synthetic dataset without a `manager` column, every `RevertCase.manager == 'sowkatta'` and no row has `manager == ops_acl`
    - **Validates: Requirements 3.1, 3.2, 3.4**

  - [x] 4.8 Add all new `RevertCase` columns to the row-building block in `_stream_parse_and_insert()`
    - Extend the `RevertCase(...)` constructor call to include all 43 new columns from Requirement 6
    - Use `col(row_dict, '<column_name>')` for each new field
    - Apply `normalise_audit_date()` to `audit_date`
    - _Requirements: 6.2, 6.3, 6.4_

  - [x] 4.9 Implement `_update_auditor_manager_history()` function in `upload.py`
    - Accept `upload_id` and `upload_date` (YYYY-MM-DD string)
    - For each distinct `(auditor_login, manager)` pair in the new upload's `RevertCase` rows, query the most recent `AuditorManagerHistory` entry for that auditor
    - Insert a new row only if no entry exists or `manager_login` differs from the most recent entry
    - Use `try/except` around the insert; log errors to `AccessLog` but do not abort the upload
    - _Requirements: 3.5, 3.6, 4.2, 4.3, 4.4_

  - [ ]* 4.10 Write property tests for `AuditorManagerHistory` in `tests/test_auditor_manager_history.py`
    - **Property 9: AuditorManagerHistory grows monotonically** — after processing any sequence of uploads, the total row count in `AuditorManagerHistory` never decreases
    - **Property 10: AuditorManagerHistory effective_date matches upload date** — all rows inserted by an upload on date D have `effective_date == D`
    - **Validates: Requirements 4.2, 4.3, 4.4, 3.5, 3.6**

  - [x] 4.11 Call `_update_auditor_manager_history()` from the upload route after a successful insert
    - Derive `upload_date` from `upload.uploaded_at` formatted as `YYYY-MM-DD`
    - Call after `_stream_parse_and_insert()` succeeds and before the final `db.session.commit()`
    - _Requirements: 3.5, 4.2_

- [x] 5. Implement unknown column config flow in `upload.py`
  - [x] 5.1 Add redirect to column-config page when unknown columns are detected
    - After `_stream_parse_and_insert()`, check `session.get('pending_unknown_cols')`
    - If non-empty, redirect to a new `GET /upload/column-config` page instead of the dashboard
    - Store `upload_id` in session so the config page can commit the upload after decisions are saved
    - _Requirements: 5.2_

  - [x] 5.2 Create `GET /upload/column-config` route and template in `upload.py`
    - Render a page listing each unknown column with yes / no / ignore radio buttons
    - Pre-filter: skip columns already present in `ColumnConfig`
    - If all unknown columns are already in `ColumnConfig`, skip this page and redirect to dashboard
    - _Requirements: 5.2, 5.6_

  - [x] 5.3 Implement `POST /upload/column-config` route in `upload.py`
    - Accept form data `{column_name: 'yes'|'no'|'ignore'}`
    - Upsert `ColumnConfig` rows: `show_in_auditor_dashboard = True` for "yes", `False` for "no" or "ignore"
    - Default any column with no response to `show_in_auditor_dashboard = False`
    - Set `decided_by = current_user.id` and `decided_at = datetime.utcnow()`
    - Skip columns already in `ColumnConfig`
    - Redirect to dashboard after saving
    - _Requirements: 5.3, 5.4, 5.5, 5.6_

  - [x] 5.4 Create `app/templates/upload/column_config.html` template
    - List each unknown column with yes / no / ignore radio buttons
    - Submit button posts to `POST /upload/column-config`
    - _Requirements: 5.2_

- [ ] 6. Checkpoint — Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 7. Upgrade dashboard routes in `dashboard.py`
  - [x] 7.1 Add `MANAGER_TABLE_COLS` and `AUDITOR_TABLE_COLS` constants to `dashboard.py`
    - Define both ordered column lists exactly as specified in the design document
    - Replace the existing `TABLE_COLS` constant (keep it temporarily for backward compatibility during this task)
    - _Requirements: 7.1, 8.1_

  - [x] 7.2 Implement `_compute_visible_cols()` helper in `dashboard.py`
    - Accept `role` and `columns_present` (set)
    - For `manager` and `skip_manager`: return `[c for c in MANAGER_TABLE_COLS if c in columns_present]`
    - For `auditor`: additionally filter out columns where `ColumnConfig.show_in_auditor_dashboard == False`
    - _Requirements: 7.1, 7.2, 7.3, 8.1, 8.2, 8.3, 8.4_

  - [ ]* 7.3 Write property tests for `_compute_visible_cols()` in `tests/test_column_visibility.py`
    - **Property 12: Visible columns are a subsequence of the ordered spec** — for any role and `columns_present` set, the result is a subsequence of the role's ordered spec and every result column is in `columns_present`
    - **Property 13: ColumnConfig exclusions are respected for auditors** — for any `columns_present` and set of columns marked `show_in_auditor_dashboard = False`, none of those columns appear in the auditor result
    - **Validates: Requirements 7.1, 7.2, 7.3, 8.1, 8.2, 8.3, 8.4**

  - [x] 7.4 Modify `index()` route in `dashboard.py` to use dynamic column visibility
    - Load `active_upload.columns_present` and deserialise JSON to a set (treat malformed JSON as empty set)
    - Call `_compute_visible_cols(role, columns_present)` to get `visible_cols`
    - Pass `visible_cols` to templates instead of the old `TABLE_COLS`
    - Handle `skip_manager` role: load all cases (not filtered by auditor), apply `f_manager` query param filter if present
    - Remove the old `TABLE_COLS` constant after wiring is complete
    - _Requirements: 7.2, 7.3, 8.2, 11.2, 13.2, 13.4_

  - [x] 7.5 Add `GET /api/alias-search` route to `dashboard.py`
    - Restrict to `skip_manager` role; return HTTP 403 otherwise
    - Accept `alias` query param; look up `User` by username
    - Return `{found: true, url: '/profile/...'}` if found, `{found: false}` if not
    - _Requirements: 11.3, 11.4, 11.5_

  - [x] 7.6 Add `GET /profile/manager/<username>` route to `dashboard.py`
    - Query `AuditorManagerHistory` to build "current auditors" list (most recent entry per auditor points to this manager)
    - Build "past auditors" list (auditors who previously had this manager but have since moved)
    - Ensure no auditor appears in both lists
    - Return 404 if username not found
    - Pass both lists to `profile_manager.html` template
    - _Requirements: 10.1, 10.2, 10.3, 10.4_

  - [ ]* 7.7 Write property tests for manager filter and auditor lists in `tests/test_manager_filter.py`
    - **Property 14: Current and past auditor lists are mutually exclusive** — for any manager, the intersection of current and past auditor sets is empty
    - **Property 18: Manager filter restricts cases to that manager's auditors** — for any selected manager M, all returned cases have `manager == M`
    - **Validates: Requirements 10.1, 10.2, 10.4, 11.2**

  - [x] 7.8 Update `export_csv` route in `dashboard.py` to use `visible_cols`
    - Replace the hardcoded `TABLE_COLS` reference in the CSV export with `visible_cols` derived from the active upload
    - _Requirements: 7.2, 8.2_

- [x] 8. Upgrade profile pages
  - [x] 8.1 Extend `auth.profile()` route in `auth.py` to include manager history
    - Query `AuditorManagerHistory` for the current auditor, ordered by `effective_date` ascending
    - Derive `current_manager`: most recent entry's `manager_login`, or `'sowkatta'` if no entries exist
    - Deduplicate consecutive identical managers in the history list (merge into single entry with earliest date)
    - Pass `current_manager` and `manager_history` to the profile template
    - _Requirements: 9.1, 9.2, 9.3, 9.4_

  - [ ]* 8.2 Write property tests for auditor profile history in `tests/test_auditor_manager_history.py`
    - **Property 15: Auditor history deduplication** — for any list of manager entries, the deduplicated result has no two consecutive identical `manager_login` values
    - **Property 16: Default manager for auditors with no history** — for any auditor with zero history entries, `get_current_manager(alias, history=[])` returns `'sowkatta'`
    - **Validates: Requirements 9.3, 9.4**

  - [x] 8.3 Update `app/templates/auth/profile.html` to display manager information
    - Add a "Current Manager" card showing `current_manager`
    - Add a "Manager History" table with columns: Manager, Effective Date
    - Show "No history available" if `manager_history` is empty
    - _Requirements: 9.1, 9.2, 9.3, 9.4_

  - [x] 8.4 Create `app/templates/dashboard/profile_manager.html` template
    - "Current Auditors" section: table of auditors currently assigned to this manager
    - "Past Auditors" section: table of auditors who previously had this manager, with assignment and departure dates
    - _Requirements: 10.1, 10.2, 10.4_

- [ ] 9. Checkpoint — Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 10. Update templates for dynamic columns and skip-manager UI
  - [x] 10.1 Update `app/templates/dashboard/_filters_and_table.html` for dynamic column rendering
    - Replace hardcoded `<thead>` and `<tbody>` column rendering with `{% for col in visible_cols %}` loops
    - Header cells: `{{ col | replace('_', ' ') | title }}`
    - Body cells: `{{ getattr(c, col, None) or '—' }}`
    - _Requirements: 7.1, 7.2, 8.1, 8.2_

  - [x] 10.2 Add manager filter dropdown to `_filters_and_table.html` for skip_manager role
    - Render a `<select name="f_manager">` dropdown listing all known manager aliases from `opts.managers`
    - Only visible when `role == 'skip_manager'`
    - Submits the filter form on change
    - _Requirements: 11.1, 11.2_

  - [x] 10.3 Add alias search input to `_filters_and_table.html` for skip_manager role
    - Render a text input and "Go" button that calls `GET /api/alias-search`
    - Display inline "No user found." message if `{found: false}` is returned
    - Navigate to the profile URL if `{found: true}`
    - Only visible when `role == 'skip_manager'`
    - _Requirements: 11.3, 11.4, 11.5_

  - [x] 10.4 Add "Add Manager / Skip Manager" button and modal to `_filters_and_table.html`
    - Render a button labelled "➕ Add Manager / Skip Manager" only when `role == 'skip_manager'`
    - Modal contains a form with alias input and role selector (`manager` / `skip_manager`)
    - Form submits via `fetch` to `POST /add-alias` and shows success/error feedback inline
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6_

  - [x] 10.5 Remove Resolution Types pie chart from `app/templates/dashboard/auditor.html`
    - Remove the `<div class="chart-card">` containing `<canvas id="ch-res"></canvas>` and its heading
    - Remove the corresponding `mkC('ch-res', ...)` JavaScript call
    - Preserve all other chart cards: `ch-trend`, `ch-jdg`, `ch-reason`, `ch-appeal`
    - _Requirements: 12.1, 12.2_

  - [x] 10.6 Pass `opts.managers` to templates from `dashboard.index()`
    - Extend `_build_filter_options()` to include `managers: sorted(set(c.manager for c in all_cases if c.manager))`
    - Ensure `opts.managers` is available in the template context for the manager filter dropdown
    - _Requirements: 11.1_

- [x] 11. Wire everything together and final integration
  - [x] 11.1 Update `upload.py` route to pass `skip_manager` role check
    - Extend the role check in the upload `index()` route to allow `skip_manager` in addition to `manager` and `admin`
    - _Requirements: 1.1_

  - [x] 11.2 Update `dashboard.index()` to handle `skip_manager` role routing
    - Add `skip_manager` to the manager-branch condition so skip managers see the manager template
    - Apply `f_manager` query param filter: if set, filter `all_cases` to rows where `case.manager == f_manager`
    - _Requirements: 11.1, 11.2_

  - [x] 11.3 Update `access_log` and `admin_users` routes to allow `skip_manager` access
    - Add `skip_manager` to the role checks in `access_log()` and `auditor_links()` routes
    - _Requirements: 1.1_

  - [x] 11.4 Update `export_csv` route to handle `skip_manager` role
    - Add `skip_manager` to the manager-branch condition so skip managers export all cases
    - _Requirements: 1.1_

  - [ ]* 11.5 Write unit tests in `tests/test_dashboard_unit.py`
    - Auditor view HTML does not contain `ch-res` canvas element
    - Auditor view HTML contains `ch-trend`, `ch-jdg`, `ch-reason`, `ch-appeal` canvas elements
    - Skip manager sees manager filter dropdown in rendered HTML
    - Auditor does not see manager filter dropdown
    - Alias search for unknown alias returns `{found: false}`
    - _Requirements: 11.1, 11.2, 11.3, 12.1, 12.2_

  - [ ]* 11.6 Write unit tests in `tests/test_auth_unit.py`
    - Login as `sowkatta` → `user.role == 'skip_manager'`
    - Login as `shobhb` → `user.role == 'skip_manager'`
    - Login as known manager alias → `user.role == 'manager'`
    - Login as unknown alias → `user.role == 'auditor'`
    - `add_alias` with alias `'ab'` (length 2) → HTTP 400
    - `add_alias` with existing `skip_manager` alias → informational response, no change
    - "Add Manager / Skip Manager" button present in rendered HTML for `skip_manager` role
    - Button absent for `manager` and `auditor` roles
    - _Requirements: 1.1, 1.2, 1.3, 2.1, 2.2, 2.5_

  - [ ]* 11.7 Write unit tests in `tests/test_upload_unit.py`
    - Upload file with all new columns → all columns stored correctly on `RevertCase`
    - Upload file missing `critical_score` → `RevertCase.critical_score is None`
    - Unknown column `foo_bar` detected → appears in `session['pending_unknown_cols']`
    - Column already in `ColumnConfig` → not re-prompted on column-config page
    - _Requirements: 5.2, 5.6, 6.2, 6.3_

  - [ ]* 11.8 Write unit tests in `tests/test_profile_unit.py`
    - Auditor with history shows correct current manager (most recent entry)
    - Auditor with no history shows `sowkatta`
    - Manager profile shows current auditors list
    - Manager profile shows past auditors list
    - Same auditor not in both lists simultaneously
    - _Requirements: 9.1, 9.2, 9.4, 10.1, 10.2, 10.4_

- [ ] 12. Final checkpoint — Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for a faster MVP
- Each task references specific requirements for traceability
- All migrations use `batch_alter_table` for SQLite compatibility
- Property tests use Hypothesis with `@settings(max_examples=100)`
- The `assign_role()` function is a pure function and can be tested without a running Flask app
- `_compute_visible_cols()` is also a pure function (with a DB-query dependency for auditor role) and is the primary target for column-visibility property tests
- Checkpoints at tasks 3, 6, 9, and 12 ensure incremental validation throughout the build
