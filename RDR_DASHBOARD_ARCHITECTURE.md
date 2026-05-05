# RDR Dashboard — Comprehensive Architecture Reference

> **Purpose**: This document is a complete reference for the RDR (Revert Judgement Dashboard) codebase.
> Use this as context when continuing development in a new session.
> Last updated: May 2026 | Git commit: dbcf519

---

## 1. Project Overview

The **RDR Dashboard** is an internal web application for Amazon's Last Mile Delivery quality assurance team. It manages **revert cases** — instances where a QC2 reviewer has flagged an auditor's delivery judgement as incorrect.

### Primary Goals
- Ingest batch Excel files containing revert case data uploaded by managers
- Notify auditors of their pending cases via Slack with 48-hour SLA windows
- Track a structured **two-phase appeal/re-appeal lifecycle** per case
- Provide role-based dashboards for auditors (L2/L3), managers (L4), and skip managers (L5/L6)
- Maintain a 1-year historical record of all cases with full audit trails and version history
- Send hierarchical Slack notifications to the org tree on upload, SLA events, and manager decisions

### Business Context
- Team size: ~300 people across Hyderabad, Bengaluru, Visakhapatnam
- Org hierarchy: L6 (1 person) → L5 (2 people) → L4 (18 managers) → L3/L2 (~277 auditors)
- Cases are identified uniquely by: `address_id + audit_date + auditor_login`

---

## 2. Tech Stack

| Layer | Technology | Version |
|---|---|---|
| Language | Python | 3.13 |
| Web Framework | Flask | 3.0.0 |
| ORM | SQLAlchemy (via Flask-SQLAlchemy) | 3.1.1 |
| Database | SQLite | (file: app.db) |
| Migrations | Flask-Migrate / Alembic | 4.0.5 |
| Authentication | Flask-Login | 0.6.3 |
| Background Jobs | APScheduler | 3.10.4 |
| Slack Integration | slack-sdk | 3.41.0 |
| Excel Parsing | openpyxl | 3.1.5 |
| Frontend | Jinja2 + Vanilla JS + Chart.js | Chart.js 4.4.1 |
| Fonts | Plus Jakarta Sans, JetBrains Mono | Google Fonts CDN |
| Environment | python-dotenv | 1.0.0 |
| Data Tools | pandas, matplotlib | (metrics folder only) |

---

## 3. System Architecture

### Pattern: Monolithic MVC Flask Application

Single process, no microservices, no API separation. All logic runs in one Flask app.

```
Browser (Jinja2 HTML + Vanilla JS)
        ↕  HTTP GET (page loads, filter forms)
        ↕  fetch() POST/GET (SLA actions, alias search)
Flask Application
  ├── auth Blueprint      (/auth/*)
  ├── dashboard Blueprint (/* )
  ├── upload Blueprint    (/upload/*)
  └── sla Blueprint       (/sla/*)
        ↕
SQLAlchemy ORM
        ↕
SQLite (app.db)
        ↕ (background threads)
APScheduler → slack_notify.py → Slack API (api.slack.com)
```

### Blueprint Responsibilities

| Blueprint | Prefix | Key Routes |
|---|---|---|
| `auth` | `/auth` | `/login`, `/logout`, `/profile`, `/add-alias`, `/api/aliases` |
| `dashboard` | `/` | `/` (main dashboard), `/export/csv`, `/profile/auditor/<u>`, `/profile/manager/<u>`, `/api/alias-search`, `/api/mgr-drill` |
| `upload` | `/upload` | `/` (upload form), `/column-config`, `/confirm-phase`, `/history`, `/activate/<id>` |
| `sla` | `/sla` | `/action/<id>`, `/manager-action/<id>`, `/breach-check` |

### Frontend ↔ Backend Communication

| Interaction | Method |
|---|---|
| Page loads, filter application | Standard HTTP GET with Jinja2 server-side rendering |
| SLA Take Action, Review modal | `fetch()` POST with JSON body → JSON response → `location.reload()` |
| Alias search, add-alias | `fetch()` POST/GET → JSON response |
| Charts | Data embedded as JSON in HTML at render time (no AJAX) |
| SLA countdown timer | Pure client-side JS using `data-sla-ms` Unix milliseconds attributes |
| Cell content viewer | Click any data cell → floating tooltip with full content |

### Data Persistence
- Single SQLite file (`app.db`) — suitable for ~300 users
- 9 database tables, 007 Alembic migrations applied
- No caching layer — all queries hit SQLite directly
- Upsert logic for RevertCase: same AID+AuditDate+Auditor updates existing row

### Background Jobs (APScheduler BackgroundScheduler)
Started in `create_app()`, runs inside the Flask process:

| Job | Interval | Purpose |
|---|---|---|
| `auditor_sla_reminders` | Every 30 min | 6h/3h Slack warnings to auditors |
| `manager_sla_reminders` | Every 30 min | 6h/3h Slack warnings to managers |
| `manager_digest` | Every 6h | Pending review summary to managers |
| `sla_breach_check` | Every 15 min | Auto-close expired cases + breach Slack alerts |

---

## 4. Database Models (9 Tables)

### User
```
id, username (alias), display_name, slack_user_id, photo_url
role: admin | skip_manager | manager | auditor | pending
job_level: 2-6
org_manager: direct manager alias
job_title, location, email, email_verified, pending_approval, created_at
```

### Upload
```
id, filename, uploaded_by (FK User), uploaded_at, row_count, auditor_count
date_range, is_active, columns_present (JSON list), upload_type: phase1|phase2|mix
```

### RevertCase (80+ columns)
Core identity: `upload_id, auditor_login, manager, ops_acl, address_id, tracking_id, audit_date, usecase`

QC2 data: `qc2_judgement, qc2_reason, qc2_sub_reason, qc2_remarks, qc2_map_source, qc2_pod, auditresolution`

Coordinates: `auditor_dp_lat/long, auditor_re_lat/long, qc2_dp_lat/long, qc2_re_lat/long`

Extended fields (43 new): `critical_score, disagreement_type, qc1_audit_date, qc2_audit_date, qc2_auditor_login, remarks, auditresolutionsource1p/3p/3, auditor_appeal_date, auditor_appeal_remarks, month, podcheck, qc1_podcheck, q_geofence, deviation, re_deviation, sacomment, level, source, zip_identifier, post_source, type, scope, version, confidence, tolerance, latitude, longitude, qc1_dhdecoded, pdldecoded, qc1_pdldecoded, dhtype, qc1_dhtype, auditor_suggested_dp/re, qc1_suggested_dp/re, qc2_queueid, a_appeal_timestamp, qcincorrectreason, qcincorrectsubreason`

SLA fields:
```
sla_deadline (DateTime), sla_status: pending|appealed|reappealed|no_action
auditor_action_at, auditor_action_type: appeal|reappeal|no_action|sla_breached
auditor_submitted_remarks, auditor_appeal_submitted_remarks, auditor_reappeal_submitted_remarks
manager_sla_deadline, manager_sla_status: pending|approved|approved_edited|rejected
manager_action_at, manager_action_type: approve|approve_edit|reject|sla_breached
manager_appeal_review_remarks, manager_reappeal_review_remarks
manager_review_remarks, manager_rejection_remarks
cycle_stage: appeal_pending|appeal_reviewed|reappeal_pending|reappeal_reviewed|closed|sla_breached|sla_breached_auditor
auditor_6h_notified, auditor_3h_notified, manager_6h_notified, manager_3h_notified
manager_digest_notified_at
```

### CaseLifecycle
```
id
address_id, audit_date, auditor_login  ← UNIQUE constraint (the case key)
current_phase: phase1|phase2
final_judgement: (10 possible values, see below)
is_closed: Boolean
phase1_upload_id, phase1_sla_deadline
phase1_auditor_action, phase1_auditor_action_at, phase1_auditor_remarks
phase1_manager_action, phase1_manager_action_at, phase1_manager_remarks, phase1_manager_rejection_remarks
phase2_upload_id, phase2_sla_deadline
phase2_auditor_action, phase2_auditor_action_at, phase2_auditor_remarks
phase2_manager_action, phase2_manager_action_at, phase2_manager_remarks, phase2_manager_rejection_remarks
created_at, updated_at, revert_case_id (FK RevertCase)
```

Final Judgement values:
- `Not Appealed` — auditor chose No Appeal in Phase 1
- `Appeal SLA Breached` — 48h expired in Phase 1
- `Appeal Rejected` — manager rejected in Phase 1
- `Appeal Approved` — manager approved in Phase 1 → eligible for Phase 2
- `Appeal Approved & Edited` — manager approved+edited in Phase 1 → eligible for Phase 2
- `Not Re-Appealed` — auditor chose No Re-Appeal in Phase 2
- `Re-Appeal SLA Breached` — 48h expired in Phase 2
- `Re-Appeal Rejected` — manager rejected in Phase 2
- `Re-Appeal Approved` — manager approved in Phase 2
- `Re-Appeal Approved & Edited` — manager approved+edited in Phase 2

### CaseVersionHistory
```
id, revert_case_id (FK), upload_id (FK)
changed_by (alias), changed_at, changed_fields (JSON: {field: {old, new}}), change_type
```

### AuditorManagerHistory
```
id, auditor_login, manager_login, effective_date, upload_id
UNIQUE: (auditor_login, manager_login, effective_date)
```

### ColumnConfig
```
id, column_name (unique), show_in_auditor_dashboard (Boolean)
decided_by (FK User), decided_at
```

### AccessLog
```
id, timestamp, event, role, login, detail, status: ok|warn|blocked|info
```

---

## 5. SLA Revert Cycle — Core Logic

### Case Uniqueness
`address_id + audit_date + auditor_login` = unique case key

### Two-Phase Lifecycle

**Phase 1 (Appeal Phase)**
- Triggered: Case first appears in an upload
- SLA: 48h from upload time
- Auditor actions: Appeal (with remarks) OR No Appeal
- Manager actions: Approve / Approve & Edit / Reject (all with optional remarks)
- Phase 1 ends with a Final Judgement

**Phase 2 (Re-Appeal Phase)**
- Triggered: Same AID+AuditDate+Auditor appears in a NEW upload with appeal fields populated
- Only eligible if Phase 1 Final Judgement is `Appeal Approved` or `Appeal Approved & Edited`
- SLA: Fresh 48h from second upload time (overwrites sla_deadline)
- Auditor actions: Re-Appeal (with remarks) OR No Re-Appeal
- Manager actions: Approve / Approve & Edit / Reject

**Cases that NEVER enter Phase 2:**
- Not Appealed, Appeal Rejected, Appeal SLA Breached

### SLA Timer Behavior
- `> 6h remaining`: white/default, HH:MM format
- `≤ 6h remaining`: orange, HH:MM format
- `≤ 3h remaining`: red, HH:MM:SS format (adds seconds)
- `appealed/reappealed`: shows "🔔 HH:MM (Mgr)" — manager needs to act
- `no_action (voluntary)`: shows "✅ No Action"
- `sla_breached`: shows "🔴 SLA Breached"
- Timer updates every 1 second via `setInterval` using Unix ms from `data-sla-ms` attribute

### Upload Flow
1. Manager selects file type: Phase 1 / Phase 2 / Mix
2. System scans first 100 rows to detect actual phase distribution
3. If >10% mismatch with declared type → confirmation page (Proceed with auto-detection OR Abort)
4. For each row: upsert by AID+AuditDate+Auditor
   - New case: insert + create CaseLifecycle
   - Existing case: update changed fields + create CaseVersionHistory snapshot
   - Closed case: skip + count warning
   - Missing key (no AID/AuditDate/Auditor): skip + count warning
   - Duplicate (no field changes): skip + count
5. Flash message shows all counts

---

## 6. Org Hierarchy & Access Control

### Levels
| Level | Role in System | Count | Aliases |
|---|---|---|---|
| L6 | skip_manager | 1 | shobhb |
| L5 | skip_manager | 2 | sowkatta, rchettri |
| L4 | manager | 18 | kschau, mypwsekh, utwsingh, zaidaffn, sandefsb, zgsampat, saifumh, nsarwar, akhmula, manikkoy, rohanjit, karivep, aiswm, edasudhe, wpedarla, anurkris, budumus, smeghams |
| L3 | auditor | ~220 | Quality Specialists |
| L2 | auditor | ~57 | Quality Associates |

### Access Rules
| Role | Default View | Can See |
|---|---|---|
| L2/L3 (auditor) | Own cases only | Own profile, own reverts |
| L4 (manager) | Own direct reports | Own span + any L4 span via multiselect filter |
| L5 (skip_manager) | Own L4s' spans | Own span + peer L5 spans + drill down |
| L6 (skip_manager) | Immediate direct reports' spans | Full org via hierarchical filters |

### Login Flow
1. User enters Amazon alias (no password)
2. `assign_role()` checks alias against SKIP_MANAGER_ALIASES, then DB manager list
3. `_seed_known_managers()` ensures all known managers/skip managers exist in DB
4. Role assigned: skip_manager → manager → auditor (never downgrades)
5. Redirected to role-appropriate dashboard

### Span Filter (Manager/Skip Manager)
- L4: multiselect any L4 span across entire org
- L5: own L4s + peer L5s
- L6: direct L5 reports + direct L4 reports
- Clicking a span name in profile → opens dashboard filtered to that span's reverts

---

## 7. Slack Notification System

### Bot Token
Stored in `config.py` as `SLACK_BOT_TOKEN` (env var or hardcoded fallback).
User lookup: `alias@amazon.com` email via `users_lookupByEmail`.

### Notification Types

**1. Upload → Auditor DM**
- Sent to each auditor with NEW cases (unique AID+AuditDate not seen before)
- Contains: new case count, 48h SLA reminder, breakdown by week/month/audit_date (totals always match)
- Contains: status report (pending action, awaiting mgr review, SLA breached, 3h/6h remaining) — number counts only
- Contains: accountability notice (auditor responsible for getting manager approval)

**2. Upload → Manager DM (hierarchical)**
- L4 gets: counts for their own auditors
- L5 gets: counts per direct L4 report
- L6 gets: counts per direct L5/L4 report
- Each manager also gets: status report of previously ingested cases (number breakup only, no AIDs)

**3. Manager Action → Auditor DM**
- Sent when manager approves/rejects/edits an appeal
- Contains: case AID, action type (Approved/Rejected/Modified), manager's remarks if any

**4. SLA Breach Alert (hierarchical)**
- Sent when `_process_sla_breaches()` runs and finds expired cases
- To auditor: table of their breached cases (Auditor, AID, Phase)
- To managers hierarchically (L4 → L5 → L6): table of breached cases under their span

**5. SLA Reminders (scheduler)**
- 6h warning: ⚠️ to auditor (if pending) + manager (if cases pending in their span)
- 3h warning: 🚨 URGENT to auditor + manager
- Number breakup only — no AIDs listed
- Accountability notice included in all auditor reminders

**6. Manager Digest (every 6h)**
- Sent to managers with cases awaiting their review
- Status report format (number breakup)

---

## 8. Dashboard Features

### Filter Bar (top of page)
Auditor, Span Filter (multiselect), Manager Filter, Location, Period, From/To dates, Judgement, QC2 Reason, Sub Reason, Resolution, ACL, Action Status, Appeal, Re-Appeal, Criticality, Week, Month, Pre-Appeal, Post-Appeal

### SLA Status Tabs
All Cases | ⏳ Pending | 🔔 Needs Review | 📣 Appealed | 🔄 Re-Appealed | ✅ No Appeal | ❌ Rejected | ✏️ Modified | 🔴 SLA Breached

Each tab shows count badge and filters both charts AND table.

### Page Layout Order
1. SLA Status Tabs
2. Filter Bar
3. KPI Cards (reflect current filters)
4. Charts (reflect current filters)
5. Leaderboard (manager view)
6. Data Table

### KPI Cards
- Auditor view: Pre-Appeal Quality %, Post-Appeal Quality %, Auditor Incorrect, Both Incorrect, Re-Appeals
- Manager view: Total Reverts, Auditor Incorrect, Both Incorrect, Appeals Filed, Re-Appeals

### Charts
- 📈 Revert Trend (line chart, daily)
- ⚖ Judgement Split (doughnut)
- 📋 QC2 Reasons (horizontal bar, top 8)
- 📣 Appeal Outcomes (horizontal bar)
- 🏆 Top Auditors (horizontal bar, manager view only)

### Data Table Columns (in order)
**Fixed columns (always first):**
SLA Timer | Take Action (auditor) OR Manager Action (manager) | Auditor Action | Phase | Manager Decision | Appeal Remarks | Re-Appeal Remarks | Mgr Appeal Remarks | Mgr Re-Appeal Remarks

**Dynamic columns (from upload's columns_present):**
address_id | audit_date | auditor_login | manager | week | month | ... (70+ columns)

### Cell Content Viewer
Click any data cell → floating tooltip shows full content (handles truncated text)

### Default Sort
`audit_date` ascending (oldest cases first)

### Default Date Range
Last 60 days across all uploads (not just active upload)

---

## 9. Profile Pages

### Auditor Profile (`/auth/profile` or `/profile/auditor/<username>`)
- Avatar (photo_url if available, else initial letter)
- Name, alias, job title, level badge, location, email
- Reports To: clickable link to manager's profile
- Direct Reports: clickable chips → each opens dashboard filtered to that person's reverts
- Manager History: from AuditorManagerHistory table
- Revert History: per-upload stats table

### Manager Profile (`/profile/manager/<username>`)
- Same header as auditor profile
- Current Auditors: list with assignment date + View button
- Past Auditors: list with assignment + departure dates

### Span Tree (L4+)
- L4 profile shows their L3/L2 auditors as clickable chips
- L5/L6 profile shows their L4 managers with their own L3/L2 reports expanded underneath
- Clicking any name → opens dashboard filtered to that span's reverts

---

## 10. Upload System

### File Requirements
- Format: `.xlsx` or `.xls`
- Required sheet: `Table Data`
- Required columns: `auditor_login`, `qc2_judgement`, `address_id`, `audit_date`
- Only rows with `qc2_judgement` in `{AUDITOR_INCORRECT, BOTH_INCORRECT, QC_INCORRECT, BOTH_CORRECT, NO_ERROR_FOUND}` are imported

### Phase Detection Logic
```python
def _detect_phase(row_dict, col):
    appeal_judgement = col(row_dict, 'auditor_appeal_judgement')
    reappeal_judgement = col(row_dict, 'auditor_reappeal_judgement')
    if appeal_judgement and not reappeal_judgement:
        return 'phase2'
    return 'phase1'
```

### Unknown Column Handling
- Columns not in `KNOWN_COLUMNS` frozenset are detected
- Manager is shown a page to decide: Yes (show in auditor dashboard) / No / Ignore
- Decision stored in `ColumnConfig` table
- Not re-prompted for same column on future uploads

### Dynamic Column Display
- `Upload.columns_present` stores JSON list of columns in that upload
- `_compute_visible_cols(role, columns_present)` returns ordered list
- Only columns present in the upload AND in the role's ordered list are shown
- `ColumnConfig.show_in_auditor_dashboard=False` hides columns from auditor view

---

## 11. Folder Structure

```
rdr-dashboard/
│
├── app/
│   ├── __init__.py              # App factory, APScheduler, Jinja filters (to_ist, utc_ms)
│   ├── models.py                # 9 SQLAlchemy models
│   ├── org_hierarchy.py         # Org tree traversal, span access logic
│   ├── slack_notify.py          # All Slack DM logic
│   ├── sla_scheduler.py         # APScheduler job implementations
│   │
│   ├── blueprints/
│   │   ├── auth.py              # Login, profile, role assignment, add-alias
│   │   ├── dashboard.py         # Dashboards, stats, filters, CSV, profile views
│   │   ├── upload.py            # Excel upload, upsert, phase detection, column config
│   │   └── sla.py               # SLA action routes, breach processing, notifications
│   │
│   └── templates/
│       ├── base.html            # Master layout, all CSS, topbar, footer
│       ├── auth/
│       │   ├── login.html       # Login with alias autocomplete (Name + alias format)
│       │   ├── profile.html     # Universal profile (all roles)
│       │   └── pending_approvals.html
│       ├── dashboard/
│       │   ├── auditor.html     # Auditor dashboard
│       │   ├── manager.html     # Manager/skip manager dashboard
│       │   ├── _filters_and_table.html  # Shared filter bar + data table
│       │   │                            # Supports show_filter_only and show_table_only modes
│       │   ├── profile_manager.html
│       │   ├── auditor_links.html
│       │   ├── admin_users.html
│       │   └── access_log.html
│       └── upload/
│           ├── index.html       # Upload form with phase type selector
│           ├── column_config.html
│           └── confirm_phase.html
│
├── migrations/
│   └── versions/
│       ├── 476067cf6db5_initial_schema.py
│       ├── e8b0484a4ec1_add_email_verification_fields.py
│       ├── 001_rdr_dashboard_upgrade_tables.py
│       ├── 002_revert_case_extended_columns.py
│       ├── 003_sla_revert_cycle_fields.py
│       ├── 004_sla_cycle_fields.py
│       ├── 005_user_org_fields.py
│       ├── 006_sla_48h_rejection_remarks.py
│       └── 007_case_lifecycle_and_version_history.py
│
├── uploads/                     # Uploaded Excel files (gitignored)
├── metrics/                     # Standalone Slack metrics sender (separate tool)
│   ├── send_metrics_slack.py    # Uses same Slack bot token
│   └── run_metrics.bat
│
├── .kiro/specs/                 # Spec-driven development docs
│   ├── rdr-dashboard-upgrade/   # Main upgrade spec
│   └── sla-revert-cycle/        # SLA feature spec
│
├── config.py                    # SLACK_BOT_TOKEN, DASHBOARD_BASE_URL, DB URI
├── run.py                       # Flask entry point
├── seed_org.py                  # One-time org structure seeder (run once)
├── shobhb_org_structure .csv    # Org hierarchy data (298 people)
├── managers.txt                 # Manager/skip manager alias list
├── requirements.txt             # Python dependencies
├── start_rdr_dashboard.bat      # Windows auto-launcher
└── app.db                       # SQLite database (gitignored)
```

---

## 12. Known Issues & Pending Work

### High Priority
1. **manager.html table-only include** — `show_table_only` include needs to be placed after leaderboard `{% endfor %}{% endif %}`
2. **Phase 2 SLA deadline reset** — when Phase 2 case uploaded, `sla_deadline` should be overwritten with `second_upload_time + 48h`
3. **Final Judgement column** — `CaseLifecycle.final_judgement` not yet visible in data table

### Medium Priority
4. **Version history UI** — `CaseVersionHistory` data not yet surfaced in case detail modal
5. **Upload warning message** — still shows old "replaces active dataset" text
6. **Confirm phase route testing** — `/upload/confirm-phase` proceed/abort flow needs end-to-end test

### Low Priority / Future
7. **Slack failure tracking** — mechanism to detect and retry failed Slack DMs
8. **Photo download** — user photos from Slack/Phonetool not yet integrated
9. **Org chart auto-sync** — manual CSV seed; future: auto-sync from Phonetool API
10. **SLA extension** — no mechanism to extend SLA for valid reasons
11. **After Manager Approves Appeal** — further course of action for this branch TBD

---

## 13. Configuration Reference

### config.py
```python
SLACK_BOT_TOKEN     = 'xoxb-...'          # Slack bot token (outbound DMs)
DASHBOARD_BASE_URL  = 'http://127.0.0.1:5000'  # Used in Slack message links
SLACK_CLIENT_ID     = ''                   # For Slack OAuth login (optional)
SLACK_CLIENT_SECRET = ''
SLACK_REDIRECT_URI  = 'http://localhost:5000/auth/slack/callback'
SECRET_KEY          = 'dev-secret-key-change-in-prod'
SQLALCHEMY_DATABASE_URI = 'sqlite:///app.db'
UPLOAD_FOLDER       = './uploads'
ALLOWED_EXTENSIONS  = {'xlsx', 'xls'}
```

### Jinja2 Custom Filters
- `to_ist`: converts UTC datetime to IST (UTC+5:30) formatted string
- `utc_ms`: converts naive UTC datetime to Unix milliseconds (for JS timer)

---

## 14. Key Business Rules

1. **Case uniqueness**: `address_id + audit_date + auditor_login`
2. **SLA window**: 48 hours from upload time, shared by auditor and manager
3. **Phase 2 eligibility**: Only `Appeal Approved` or `Appeal Approved & Edited` cases
4. **Auditor responsibility**: If SLA breaches due to missing manager approval, auditor is solely responsible
5. **Role permanence**: Auditor stays auditor, manager stays manager — roles never downgrade
6. **Default manager**: If Excel has no `manager` column, all auditors assigned to `sowkatta`
7. **Data retention**: 1 year minimum, no automatic deletion
8. **Default view**: Last 60 days across all uploads (not just active upload)
9. **Column display**: Only show columns present in the uploaded Excel file
10. **Duplicate handling**: Same AID+AuditDate+Auditor in new upload = update, not insert

---

## 15. Org Members Reference

### Skip Managers (L5/L6)
- `shobhb` — Shobhit Bhargava, L6, Operations Manager
- `sowkatta` — Sowmya Katta, L5, Manager II Operations
- `rchettri` — Raj Chettri, L5, Manager II Operations

### Managers (L4) — 18 total
`kschau`, `mypwsekh`, `utwsingh`, `zaidaffn`, `sandefsb`, `zgsampat`, `saifumh`, `nsarwar`, `akhmula`, `manikkoy`, `rohanjit`, `karivep`, `aiswm`, `edasudhe`, `wpedarla`, `anurkris`, `budumus`, `smeghams`

### Reporting Structure
- `shobhb` (L6) ← `sowkatta` (L5) ← `smeghams`, `budumus`, `anurkris`, `zgsampat`, `wpedarla`, `edasudhe`
- `shobhb` (L6) ← `rchettri` (L5) ← `aiswm`, `karivep`, `rohanjit`, `manikkoy`, `akhmula`
- `shobhb` (L6) ← `kschau` (L4, direct) ← `nsarwar`, `saifumh`, `sandefsb`
- `shobhb` (L6) ← `mypwsekh`, `utwsingh`, `zaidaffn` (L4, direct, 0 reports)
