# Design Document — rdr-replan

## Overview

The **rdr-replan** feature is a targeted redesign of the RDR Dashboard workflow. It collapses the two-phase appeal/re-appeal lifecycle into a single appeal phase, introduces bot-driven file ingestion via HTTP callbacks, adds an automated Auditor Remarks Excel posting job, and closes cases via a Final Judgement File. New quality metrics (Pre-Appeal Quality, Post-Appeal/Final Quality, QC Override Rate) are added to the dashboard.

### Goals

- Remove re-appeal entirely from the data model, API, and UI
- Automate case ingestion by having the Slack Bot call Flask ingest endpoints after each file transfer
- Post an Auditor Remarks Excel to Slack automatically after the 48-hour SLA window expires
- Close cases and update quality metrics when a Final Judgement File is processed
- Protect bot-to-Flask communication with a shared secret using constant-time comparison

### Non-Goals

- Changes to the auth/login system
- Changes to the existing SLA reminder scheduler jobs (auditor/manager reminders, manager digest)
- Changes to the org hierarchy or role assignment logic

---

## Architecture

Two processes run side-by-side on the same host:

```
┌─────────────────────────────────────────────────────────────────────┐
│  Slack (channel C0B2FUB6AK0)                                        │
│  Files uploaded: "Auditor Count …" / "Appeal Judgements …"         │
└──────────────────────────┬──────────────────────────────────────────┘
                           │ Socket Mode events
                           ▼
┌─────────────────────────────────────────────────────────────────────┐
│  Slack Bot (bot-reference process)                                  │
│  SlackFileBot._handle_file_event()                                  │
│    1. Download file to temp/                                        │
│    2. Classify (DAILY_REVERT | FINAL_JUDGEMENT | OTHER)             │
│    3. Transfer to uploads/daily_reverts/ or uploads/final_judgements│
│    4. Call FlaskNotifier.notify(file_type, local_path)  ◄── NEW     │
└──────────────────────────┬──────────────────────────────────────────┘
                           │ HTTP POST (X-Bot-Api-Secret header)
                           ▼
┌─────────────────────────────────────────────────────────────────────┐
│  Flask App (existing process)                                       │
│                                                                     │
│  NEW blueprint: app/blueprints/bot_api.py                           │
│    POST /api/bot/ingest                ← daily dump ingestion       │
│    POST /api/bot/ingest-final-judgement ← final judgement ingestion │
│                                                                     │
│  MODIFIED: app/blueprints/sla.py                                    │
│    - Remove reappeal action support                                 │
│    - Remove phase2 lifecycle writes                                 │
│                                                                     │
│  MODIFIED: app/blueprints/dashboard.py                              │
│    - Add _calc_pre_appeal_quality()                                 │
│    - Add _calc_post_appeal_quality()                                │
│    - Add _calc_qc_override_rate()                                   │
│    - Remove re-appeal stats/filters/columns                         │
│                                                                     │
│  MODIFIED: app/sla_scheduler.py                                     │
│    - Add run_remarks_excel_poster()                                 │
│    - Remove reappealed from manager digest query                    │
│                                                                     │
│  MODIFIED: app/__init__.py                                          │
│    - Register remarks_excel_poster job (15 min interval)            │
│                                                                     │
│  MODIFIED: app/models.py                                            │
│    - Remove re-appeal columns (via migration)                       │
│    - Add Upload.remarks_excel_posted_at                             │
│                                                                     │
│  APScheduler jobs:                                                  │
│    auditor_sla_reminders  (30 min) — unchanged                      │
│    manager_sla_reminders  (30 min) — unchanged                      │
│    manager_digest         (6 h)   — remove reappealed query         │
│    sla_breach_check       (15 min) — remove phase2 references       │
│    remarks_excel_poster   (15 min) — NEW                            │
│                                                                     │
│  SQLite (app.db)                                                    │
└─────────────────────────────────────────────────────────────────────┘
```

### Key Design Decisions

1. **Separate blueprint for bot API** — `app/blueprints/bot_api.py` keeps bot-facing endpoints isolated from browser-facing blueprints. No `@login_required` decorator; authentication is via `X-Bot-Api-Secret` header only.

2. **`FlaskNotifier` in the bot** — a thin `app/flask_notifier.py` module in `bot-reference/slack-file-bot/` wraps the HTTP POST calls. `SlackFileBot._handle_file_event` calls `FlaskNotifier.notify()` after a successful transfer. Errors are logged and do not interrupt the bot's event loop.

3. **`hmac.compare_digest` for secret comparison** — prevents timing attacks. The secret is never logged.

4. **Idempotency guard on `remarks_excel_posted_at`** — the APScheduler job queries `remarks_excel_posted_at IS NULL` so each Upload is posted exactly once, even if the job runs multiple times.

5. **Single Alembic migration** — all schema changes (drop re-appeal columns, add `remarks_excel_posted_at`) are applied in one migration file `008_rdr_replan.py`.

6. **Re-appeal removal is additive deletion** — no new abstractions are introduced; existing code paths are simplified by removing the `reappeal` branch.

---

## Components and Interfaces

### New: `app/blueprints/bot_api.py`

```python
bp = Blueprint('bot_api', __name__)

def _check_secret() -> bool:
    """Constant-time comparison of X-Bot-Api-Secret header."""
    ...

@bp.route('/api/bot/ingest', methods=['POST'])
def ingest():
    """Ingest a Daily_Dump_File. No @login_required."""
    ...

@bp.route('/api/bot/ingest-final-judgement', methods=['POST'])
def ingest_final_judgement():
    """Ingest a Final_Judgement_File. No @login_required."""
    ...
```

**Request body (both endpoints):**
```json
{ "file_path": "/abs/path/to/file.xlsx", "file_type": "daily_revert" }
```

**Response (ingest):**
```json
{ "row_count": 42, "auditor_count": 7, "upload_id": 15 }
```

**Response (ingest-final-judgement):**
```json
{ "processed_count": 38, "skipped_count": 4 }
```

**Error responses:**
- `401` — missing or wrong `X-Bot-Api-Secret`
- `422` — file path does not exist or cannot be read
- `500` — unhandled exception during pipeline

### New: `bot-reference/slack-file-bot/flask_notifier.py`

```python
class FlaskNotifier:
    def __init__(self, base_url: str, secret: str): ...

    def notify(self, file_type: str, local_path: str) -> None:
        """
        POST to the appropriate Flask ingest endpoint.
        Logs errors; never raises.
        """
        ...
```

Called from `SlackFileBot._handle_file_event` after `transfer_result.success`:

```python
# After Step 9 (log transfer completion):
if self.config.flask_app_base_url:
    notifier = FlaskNotifier(
        base_url=self.config.flask_app_base_url,
        secret=self.config.bot_api_secret,
    )
    notifier.notify(file_type.value, transfer_result.destination_path)
```

### Modified: `app/sla_scheduler.py` — `run_remarks_excel_poster`

```python
def run_remarks_excel_poster(app):
    """
    Every 15 minutes. Finds Uploads where:
      uploaded_at + 48h < now AND remarks_excel_posted_at IS NULL
    For each, generates Excel using openpyxl, posts to Slack C0B2FUB6AK0,
    sets remarks_excel_posted_at on success.
    """
    ...
```

### Modified: `app/blueprints/dashboard.py` — metric functions

```python
def _calc_pre_appeal_quality(cases: list) -> float:
    """(Total - AI - BI) / Total * 100. Returns 0.0 if Total == 0."""
    ...

def _calc_post_appeal_quality(cases: list) -> float:
    """Placeholder returning 0.0 until formula is confirmed."""
    ...

def _calc_qc_override_rate(cases: list) -> float:
    """
    Cases where manager_action_type IN ('approve','approve_edit')
    AND CaseLifecycle.final_judgement = 'Rejected'
    / Total manager-approved cases * 100.
    Returns 0.0 if denominator == 0.
    """
    ...
```

### Modified: `config.py`

```python
SLACK_CHANNEL_ID = os.environ.get('SLACK_CHANNEL_ID', 'C0B2FUB6AK0')
BOT_API_SECRET   = os.environ.get('BOT_API_SECRET', '')
```

### Modified: `bot-reference/slack-file-bot/config.py` — `Config` dataclass

```python
@dataclass
class Config:
    ...
    flask_app_base_url: str = "http://127.0.0.1:5000"
    bot_api_secret: str = ""
```

### Modified: `bot-reference/config.yaml.template`

```yaml
# ============================================================================
# FLASK APP INTEGRATION
# ============================================================================
integration:
  flask_app_base_url: "http://127.0.0.1:5000"
  bot_api_secret: ""
```

---

## Data Models

### `Upload` — new column

| Column | Type | Notes |
|---|---|---|
| `remarks_excel_posted_at` | `DateTime`, nullable | Set when Auditor Remarks Excel is successfully posted to Slack. NULL = not yet posted. |

### `RevertCase` — columns dropped (migration 008)

| Column | Reason |
|---|---|
| `auditor_reappeal_judgement` | Re-appeal removed |
| `auditor_reappeal_final_judgement` | Re-appeal removed |
| `auditor_reappeal_call_remarks` | Re-appeal removed |
| `auditor_reappeal_submitted_remarks` | Re-appeal removed |
| `manager_reappeal_review_remarks` | Re-appeal removed |

### `CaseLifecycle` — columns dropped (migration 008)

| Column | Reason |
|---|---|
| `phase2_upload_id` | Re-appeal / phase 2 removed |
| `phase2_sla_deadline` | Re-appeal / phase 2 removed |
| `phase2_auditor_action` | Re-appeal / phase 2 removed |
| `phase2_auditor_action_at` | Re-appeal / phase 2 removed |
| `phase2_auditor_remarks` | Re-appeal / phase 2 removed |
| `phase2_manager_action` | Re-appeal / phase 2 removed |
| `phase2_manager_action_at` | Re-appeal / phase 2 removed |
| `phase2_manager_remarks` | Re-appeal / phase 2 removed |
| `phase2_manager_rejection_remarks` | Re-appeal / phase 2 removed |

### `cycle_stage` valid values (post-migration)

`appeal_pending` | `appeal_reviewed` | `closed` | `sla_breached`

### Alembic Migration: `migrations/versions/010_rdr_replan.py`

The migration file is named `010_rdr_replan.py` (after the existing `009` migration). The requirements document says `008_rdr_replan.py` or the next sequential number; the actual number depends on what migrations exist at implementation time — use the next available number.

```python
def upgrade():
    # Drop re-appeal columns from revert_case
    with op.batch_alter_table('revert_case') as batch_op:
        batch_op.drop_column('auditor_reappeal_judgement')
        batch_op.drop_column('auditor_reappeal_final_judgement')
        batch_op.drop_column('auditor_reappeal_call_remarks')
        batch_op.drop_column('auditor_reappeal_submitted_remarks')
        batch_op.drop_column('manager_reappeal_review_remarks')

    # Drop phase 2 columns from case_lifecycle
    with op.batch_alter_table('case_lifecycle') as batch_op:
        batch_op.drop_column('phase2_upload_id')
        batch_op.drop_column('phase2_sla_deadline')
        batch_op.drop_column('phase2_auditor_action')
        batch_op.drop_column('phase2_auditor_action_at')
        batch_op.drop_column('phase2_auditor_remarks')
        batch_op.drop_column('phase2_manager_action')
        batch_op.drop_column('phase2_manager_action_at')
        batch_op.drop_column('phase2_manager_remarks')
        batch_op.drop_column('phase2_manager_rejection_remarks')

    # Add remarks_excel_posted_at to upload
    with op.batch_alter_table('upload') as batch_op:
        batch_op.add_column(sa.Column('remarks_excel_posted_at', sa.DateTime(), nullable=True))

def downgrade():
    # Restore re-appeal columns to revert_case
    ...
    # Restore phase 2 columns to case_lifecycle
    ...
    # Remove remarks_excel_posted_at from upload
    ...
```

---

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

The feature involves pure business logic functions (metric calculations, authentication guards, Excel column generation, upsert logic) that are well-suited to property-based testing. Infrastructure wiring (Slack API calls, APScheduler registration) is covered by integration/smoke tests instead.

Property-based testing library: **Hypothesis** (already present in the project, as evidenced by the `.hypothesis/` directory).

### Property 1: Invalid secrets are always rejected

*For any* string value supplied as the `X-Bot-Api-Secret` header that is not equal to the configured `BOT_API_SECRET`, the Flask ingest endpoints (`/api/bot/ingest` and `/api/bot/ingest-final-judgement`) SHALL return HTTP 401 and SHALL NOT process the request body.

**Validates: Requirements 1.3, 8.3, 14.3**

### Property 2: Pre-Appeal Quality denominator guard

*For any* list of `RevertCase` objects (including the empty list), `_calc_pre_appeal_quality(cases)` SHALL return a float in the range `[0.0, 100.0]` and SHALL NOT raise a `ZeroDivisionError`. When the list is empty, the result SHALL be `0.0`.

**Validates: Requirements 2.3, 2.5**

### Property 3: QC Override Rate denominator guard

*For any* list of `RevertCase` objects (including lists where no case has `manager_action_type` in `{'approve', 'approve_edit'}`), `_calc_qc_override_rate(cases)` SHALL return a float in the range `[0.0, 100.0]` and SHALL NOT raise a `ZeroDivisionError`. When no manager-approved cases exist, the result SHALL be `0.0`.

**Validates: Requirements 9.3, 9.4**

### Property 4: Auditor Remarks Excel contains exactly the right columns

*For any* `Upload` record with any non-empty `columns_present` JSON list, the Excel file generated by `run_remarks_excel_poster` SHALL contain all columns from `columns_present` PLUS exactly the six action columns (`auditor_action_type`, `auditor_submitted_remarks`, `manager_action_type`, `manager_review_remarks`, `manager_rejection_remarks`, `cycle_stage`) in that order at the end, with no duplicates and no missing columns.

**Validates: Requirements 6.4**

### Property 5: Remarks Excel posting idempotency guard

*For any* `Upload` record where `remarks_excel_posted_at` is already set (not NULL), running `run_remarks_excel_poster` SHALL NOT call `files_upload_v2` for that Upload and SHALL NOT modify `remarks_excel_posted_at`.

**Validates: Requirements 6.8**

### Property 6: Final Judgement File upsert does not close absent cases

*For any* set of existing `CaseLifecycle` rows and any Final Judgement File containing a strict subset of those case keys (`address_id + audit_date + auditor_login`), after processing the file, only the cases whose keys appear in the file SHALL have `is_closed = True`; all other cases SHALL retain their original `is_closed` value.

**Validates: Requirements 8.7**

### Property 7: Re-appeal action returns 400

*For any* `RevertCase` in any state, submitting `action = "reappeal"` to `POST /sla/action/<case_id>` SHALL return HTTP 400 with `{"error": "invalid action"}`.

**Validates: Requirements 4.2, 7.4**

### Property 8: Active upload invariant after bot-triggered ingestion

*For any* sequence of bot-triggered ingest calls, after each call completes successfully, exactly one `Upload` row in the database SHALL have `is_active = True` (the most recently ingested one), and all other `Upload` rows SHALL have `is_active = False`.

**Validates: Requirements 2.1**

---

## Error Handling

### Bot → Flask HTTP errors

| Scenario | Bot behavior |
|---|---|
| Non-2xx response | Log error with status code and response body; do not retry; continue processing subsequent events |
| Connection error / timeout | Log error; continue processing subsequent events |
| `bot_api_secret` is empty | Log warning at startup; still attempt calls (Flask will reject with 401, which is logged) |

### Flask ingest endpoint errors

| Scenario | Response |
|---|---|
| Missing or wrong `X-Bot-Api-Secret` | 401 `{"error": "unauthorized"}` |
| File path does not exist | 422 `{"error": "file not found", "path": "..."}` |
| Excel parse error | 500 `{"error": "parse error", "detail": "..."}` |
| Unhandled exception | 500 `{"error": "internal error"}` + log |

### Remarks Excel poster errors

- Per-Upload `try/except` ensures one failing Upload does not block others
- Failed Slack post: `remarks_excel_posted_at` is NOT set → job retries on next run
- Structured timing log in `finally` block: `start`, `end`, `uploads_processed`, `uploads_failed`

### Final Judgement File errors

- Rows missing `address_id`, `audit_date`, or `auditor_login` are counted as `skipped_count`
- Rows whose key does not match any existing `RevertCase` are inserted as new rows (upsert semantics)
- File not found → 422; parse error → 500

---

## Testing Strategy

### Unit Tests (example-based)

- `test_bot_api.py`: valid secret → 200; missing secret → 401; wrong secret → 401; non-existent file → 422
- `test_metrics.py`: `_calc_pre_appeal_quality` with known inputs; `_calc_qc_override_rate` with known inputs; `_calc_post_appeal_quality` returns 0.0
- `test_sla_action.py`: `"reappeal"` action → 400; `"appeal"` sets correct fields; `"no_action"` sets correct fields and closes lifecycle
- `test_manager_action.py`: `"approve"` closes lifecycle with `is_closed=True`; `"reject"` closes lifecycle
- `test_remarks_excel.py`: generated Excel has correct sheet name and column headers; `remarks_excel_posted_at` is set after success; not set after failure
- `test_final_judgement.py`: cases in file are closed; cases not in file remain open; `processed_count` + `skipped_count` = total rows

### Property-Based Tests (Hypothesis, minimum 100 iterations each)

Each property test is tagged with a comment referencing the design property:
`# Feature: rdr-replan, Property N: <property_text>`

- **Property 1** — `@given(st.text())` — any non-matching secret string → 401
- **Property 2** — `@given(st.lists(case_strategy()))` — `_calc_pre_appeal_quality` never raises, always in [0, 100]
- **Property 3** — `@given(st.lists(case_strategy()))` — `_calc_qc_override_rate` never raises, always in [0, 100]
- **Property 4** — `@given(st.lists(st.sampled_from(ALL_KNOWN_COLUMNS), min_size=1))` — generated Excel always has original + 6 action columns
- **Property 5** — `@given(upload_strategy(posted=True))` — job does not call `files_upload_v2` for already-posted Uploads
- **Property 6** — `@given(st.lists(lifecycle_strategy()), st.lists(fj_row_strategy()))` — only matched cases are closed
- **Property 7** — `@given(case_id_strategy())` — `"reappeal"` always returns 400
- **Property 8** — `@given(st.integers(min_value=1, max_value=10))` — after N ingest calls, exactly 1 Upload has `is_active=True`

### Integration Tests

- Bot calls `/api/bot/ingest` after a successful `DAILY_REVERT` transfer (mock Flask server)
- Bot calls `/api/bot/ingest-final-judgement` after a successful `FINAL_JUDGEMENT` transfer
- `run_remarks_excel_poster` posts to Slack channel `C0B2FUB6AK0` (mock Slack client)
- `send_upload_notifications` is called after bot-triggered ingest (mock Slack client)

### Smoke Tests

- `remarks_excel_poster` job is registered with APScheduler at 15-minute interval
- `Upload.remarks_excel_posted_at` column exists in the model
- `BOT_API_SECRET` is loaded from environment variable
- Migration `010_rdr_replan.py` (or next sequential number) runs without error on a database at migration `007`
- Re-appeal columns are absent from `RevertCase` and `CaseLifecycle` after migration
