# Requirements Document

## Introduction

This spec defines the **complete removal** of the in-dashboard SLA (Service Level Agreement) engine from the RDR Dashboard. The SLA engine — originally introduced by the `sla-revert-cycle` spec and extended by `rdr-dashboard-hardening` — wraps every uploaded revert case in a 24/48-hour two-phase action workflow (Auditor SLA → Manager SLA), drives Slack reminder/digest/breach jobs, persists eight SLA timestamps and twelve workflow flags on every `RevertCase` row, and renders a Take-Action / Review modal flow plus live countdown timers in both auditor and manager dashboards.

The product direction has changed. Excel uploads now ship with the appeal and re-appeal columns already populated by an upstream tool. The dashboard's job is to ingest those uploads and surface Pre-Appeal Quality, Post-Appeal Quality, and the existing manager / auditor parity views. No in-dashboard appeal workflow is needed.

The feature being built is a **subsystem removal**:

1. The `app/blueprints/sla.py` blueprint and its routes (`/sla/action/...`, `/sla/manager-action/...`) are deleted.
2. The `app/sla_scheduler.py` module and the four SLA-related APScheduler jobs (`auditor_sla_reminders`, `manager_sla_reminders`, `manager_digest`, `sla_breach_check`, `remarks_excel_poster`) are deleted.
3. Nineteen SLA-only columns are dropped from `RevertCase` via an Alembic migration; existing case rows are preserved.
4. All SLA UI (status tabs, timer cells, Take-Action button, Review button, Take-Action modal, Review modal, modal JS) is removed from `_filters_and_table.html`, `manager.html`, and `auditor.html`.
5. SLA-only stats fields are removed from `app/blueprints/dashboard.py`.
6. Pre-Appeal Quality and Post-Appeal Quality continue to compute correctly using **only** uploaded Excel columns (`qc2_judgement`, `auditor_appeal_judgement`, `qc2_appeal_judgement`, `auditor_reappeal_final_judgement`), producing values identical to those produced by the legacy SLA-engine code path for the same input case set.

The deployment target is EC2 (t2.micro, gunicorn behind ALB at `https://resolveit.rdr.amazon.dev/rdr/`) running against a populated SQLite `app.db` shipped via git. The migration must run idempotently against that populated DB on `flask db upgrade` with no manual intervention.

This spec **does not** modify the `rdr-dashboard-hardening` or `sla-revert-cycle` specs. Required follow-ups to those specs are recorded as cross-spec notes inside this document and will be applied as separate tasks after this spec lands.

---

## Glossary

- **Dashboard**: The RDR Dashboard Flask application rooted at `app/`.
- **SLA_Engine**: The collection of code, data, schedulers, and UI introduced by the `sla-revert-cycle` and `rdr-dashboard-hardening` specs that drives the in-dashboard 24/48-hour appeal cycle. Comprises `app/blueprints/sla.py`, `app/sla_scheduler.py`, the four SLA APScheduler jobs, the SLA columns on `RevertCase`, and the SLA UI listed in this Glossary.
- **RevertCase**: The SQLAlchemy model in `app/models.py` representing one revert case row.
- **CaseLifecycle**: The SQLAlchemy model in `app/models.py` tracking lifecycle phase per unique (`address_id`, `audit_date`, `auditor_login`) tuple.
- **Excel_Appeal_Columns**: The three Excel-derived columns on `RevertCase` that carry appeal verdicts populated by the upstream tool: `auditor_appeal_judgement`, `qc2_appeal_judgement`, `auditor_reappeal_final_judgement`.
- **SLA_Removal_Migration**: The single Alembic migration introduced by this spec that drops the SLA columns listed in Requirement 3 from `revert_case`.
- **SLA_Blueprint**: The Flask blueprint defined in `app/blueprints/sla.py`, registered in `app/__init__.py` at URL prefix `/sla`.
- **SLA_Scheduler_Module**: The Python module `app/sla_scheduler.py` containing `run_auditor_reminders`, `run_manager_reminders`, `run_manager_digest`, `run_remarks_excel_poster`, and `_process_sla_breaches`.
- **SLA_Jobs**: The five APScheduler jobs registered today by `_start_scheduler` in `app/__init__.py` that exist solely to drive the SLA engine: `auditor_sla_reminders`, `manager_sla_reminders`, `manager_digest`, `sla_breach_check`, `remarks_excel_poster`.
- **Retained_Jobs**: The two APScheduler jobs that survive removal: `export_job` (5-hour CSV export of finalized cases, defined in `app/export_job.py`) and `archiving_check` (daily 11-month warning + 12-month deletion, defined in `app/archiving_job.py`).
- **Shared_Partial**: `app/templates/dashboard/_filters_and_table.html` — included by both `manager.html` and `auditor.html`.
- **SLA_Tabs**: The row of `<a class="sla-tab">` filter chips at the top of `manager.html` and `auditor.html` (e.g. "Pending", "Needs Review", "Appealed", "No Appeal", "Rejected", "Modified", "SLA Breached") that filter the table by `f_sla_tab`.
- **SLA_Timer_Cell**: Any `<td class="sla-timer-cell">` (or `<td class="manager-action-cell">`) and the `<span class="sla-timer">` countdown widgets they contain, in `Shared_Partial`.
- **Take_Action_Button**: The `<button class="btn-take-action">Take Action</button>` rendered in the auditor view's Take Action column (and on `manager-action-cell` for "Act on Behalf").
- **Review_Button**: The `<button class="btn-take-action">Review</button>` rendered in the manager-action cell when `sla_status == 'appealed'`.
- **Take_Action_Modal**: The `<div id="take-action-modal-bg">` modal in `Shared_Partial` and its supporting JS in `auditor.html` and `manager.html` (`openTakeActionModal`, `selectTakeAction`, `submitTakeAction`, `closeTakeActionModal`).
- **Review_Modal**: The `<div id="review-modal-bg">` modal in `Shared_Partial` and its supporting JS in `manager.html` (`openReviewModal`, `closeReviewModal`, related submit handlers).
- **Pre_Appeal_Quality**: The metric computed by `_calc_pre_appeal_quality(cases)` in `app/blueprints/dashboard.py`, equal to `(D - G) / D * 100` where `D = len(cases)` and `G` is the count of cases whose `qc2_judgement` is in `{'AUDITOR_INCORRECT', 'BOTH_INCORRECT'}`.
- **Post_Appeal_Quality**: The metric computed by `_calc_post_appeal_quality(cases)` in `app/blueprints/dashboard.py`, equal to `(D - G + I) / D * 100` where `D` and `G` are as above and `I` is the count of pre-incorrect cases for which `_is_correct_appeal(case)` returns `True`.
- **`_is_correct_appeal`**: The predicate in `app/blueprints/dashboard.py` that decides whether an Excel-uploaded case represents an upheld appeal, using only `Excel_Appeal_Columns`.
- **Parity_Strip**: The 8-column metric strip ("Qc'd Cases", "Disagreement Vol", "Pre-Appeal Correct", "Pre-Appeal Incorrect", "Appeal Volume", "Correct Appeal", "Pre Quality", "Post Quality") rendered at the top of both `manager.html` and `auditor.html`.
- **Reportee_Breakdown**: The hierarchical span roll-up table on the Manager View tab, including the "All — overall" footer row.
- **Cases_Table**: The HTML `<table id="data-table">` produced by `Shared_Partial` showing one row per `RevertCase`.
- **Cell_Viewer**: The popover `<div id="cell-viewer">` in both `manager.html` and `auditor.html` that displays full cell content on click.
- **Case_Detail_Modal**: The `<div id="modal-bg">` modal in `manager.html` and `auditor.html` triggered by clicking a row in `Cases_Table`.
- **Holiday_Model**: The SQLAlchemy `Holiday` model and the `/admin/holidays` admin page, introduced by `rdr-dashboard-hardening` Requirement 8 to pause SLA timers on holidays.
- **Cross_Spec_Note**: A documented follow-up change to another spec (e.g. `rdr-dashboard-hardening` or `sla-revert-cycle`) recorded inside this document but not applied during this spec's requirements phase.
- **Legacy_SLA_Quality_Path**: The behaviour, prior to this removal, where `_calc_pre_appeal_quality` and `_calc_post_appeal_quality` were called against `RevertCase` rows whose `Excel_Appeal_Columns` had been populated alongside the SLA workflow columns. The Pre/Post Quality numbers produced by this path on a given input set are the regression baseline.
- **Excel_Only_Quality_Path**: The behaviour after this removal, where `_calc_pre_appeal_quality` and `_calc_post_appeal_quality` are called against `RevertCase` rows whose only appeal-related state lives in `Excel_Appeal_Columns`.

---

## Requirements

---

### Requirement 1: Remove the SLA Blueprint and All SLA Routes

**User Story:** As a manager, I want every in-dashboard SLA action route to be gone, so that no auditor or manager UI can submit appeals or reviews through the dashboard, since the dashboard is now a read-only view of the uploaded Excel data.

#### Acceptance Criteria

1. THE Dashboard SHALL delete the file `app/blueprints/sla.py` from the repository.
2. THE Dashboard SHALL remove the import `from app.blueprints.sla import bp as sla_bp` from `app/__init__.py`.
3. THE Dashboard SHALL remove the line `app.register_blueprint(sla_bp, url_prefix=...)` from `app/__init__.py`.
4. WHEN any HTTP client requests `POST /sla/action/<int:case_id>`, THE Dashboard SHALL return HTTP 404.
5. WHEN any HTTP client requests `POST /sla/manager-action/<int:case_id>`, THE Dashboard SHALL return HTTP 404.
6. WHEN any HTTP client requests any other path under `/sla/` or `/rdr/sla/`, THE Dashboard SHALL return HTTP 404.
7. THE Dashboard SHALL NOT contain any remaining import of, reference to, or call into `app.blueprints.sla` after the removal is complete.

---

### Requirement 2: Remove SLA APScheduler Jobs and the SLA Scheduler Module

**User Story:** As a system operator, I want every SLA-only background job and the entire `sla_scheduler.py` module gone, so that the scheduler thread does no SLA bookkeeping work and the application has no orphaned timers attempting to read SLA columns that no longer exist.

#### Acceptance Criteria

1. THE Dashboard SHALL delete the file `app/sla_scheduler.py` from the repository.
2. THE Dashboard SHALL remove the import `from app.sla_scheduler import run_auditor_reminders, run_manager_reminders, run_manager_digest, run_remarks_excel_poster` from `app/__init__.py`.
3. THE Dashboard SHALL NOT register a scheduler job with id `auditor_sla_reminders` after this change.
4. THE Dashboard SHALL NOT register a scheduler job with id `manager_sla_reminders` after this change.
5. THE Dashboard SHALL NOT register a scheduler job with id `manager_digest` after this change.
6. THE Dashboard SHALL NOT register a scheduler job with id `sla_breach_check` after this change.
7. THE Dashboard SHALL NOT register a scheduler job with id `remarks_excel_poster` after this change.
8. THE Dashboard SHALL remove the helper function `_run_breach_check(app)` from `app/__init__.py`.
9. THE Dashboard SHALL retain the scheduler job with id `export_job` (5-hour CSV export defined in `app/export_job.py`) unchanged.
10. THE Dashboard SHALL retain the scheduler job with id `archiving_check` (24-hour archiving defined in `app/archiving_job.py`) unchanged.
11. WHEN the application starts, THE Dashboard SHALL start `BackgroundScheduler` with exactly two registered jobs: `export_job` and `archiving_check`.
12. THE Dashboard SHALL NOT contain any remaining import of, reference to, or call into `app.sla_scheduler` after the removal is complete.

---

### Requirement 3: Drop SLA-Only Columns from `RevertCase`

**User Story:** As a developer, I want the SLA-only columns dropped from the `revert_case` table, so that the database schema reflects the removed engine and existing case rows survive the cutover with all non-SLA data intact.

#### Acceptance Criteria

1. THE Dashboard SHALL provide a single Alembic migration (the `SLA_Removal_Migration`) whose `upgrade()` drops the following columns from the `revert_case` table:

   1. `sla_deadline`
   2. `sla_status`
   3. `auditor_action_at`
   4. `auditor_action_type`
   5. `auditor_appeal_submitted_remarks`
   6. `auditor_submitted_remarks`
   7. `manager_sla_deadline`
   8. `manager_sla_status`
   9. `manager_action_at`
   10. `manager_action_type`
   11. `manager_appeal_review_remarks`
   12. `manager_review_remarks`
   13. `manager_rejection_remarks`
   14. `cycle_stage`
   15. `auditor_6h_notified`
   16. `auditor_3h_notified`
   17. `manager_6h_notified`
   18. `manager_3h_notified`
   19. `manager_digest_notified_at`

2. THE `SLA_Removal_Migration` SHALL drop the columns listed in criterion 1 in a single `with op.batch_alter_table('revert_case') as batch_op:` block, so that SQLite can apply the change as one table-rebuild operation.

3. THE `SLA_Removal_Migration` SHALL remove the same 19 fields from the `RevertCase` SQLAlchemy class in `app/models.py` so that the model and the post-migration schema match.

4. WHEN the `SLA_Removal_Migration` is applied to a populated SQLite database that contains existing `RevertCase` rows, THE Dashboard SHALL preserve every row in `revert_case` and every value in every column NOT listed in criterion 1.

5. THE `Excel_Appeal_Columns` (`auditor_appeal_judgement`, `qc2_appeal_judgement`, `auditor_reappeal_final_judgement`) SHALL remain on the `revert_case` table after migration with all existing values intact.

6. WHEN the `SLA_Removal_Migration` is applied to a populated database, THE Dashboard SHALL preserve every row in the `case_lifecycle`, `case_version_history`, `auditor_manager_history`, `upload`, `user`, `column_config`, `access_log`, and `holiday` tables without modification.

7. THE `SLA_Removal_Migration` SHALL provide a `downgrade()` function that re-adds the columns listed in criterion 1 with their original types, nullability, and default values as defined in the pre-removal `app/models.py`. The `downgrade()` SHALL NOT attempt to reconstruct workflow state — re-added columns SHALL be left at NULL or the column-level default.

8. WHEN `flask db upgrade` is invoked against a populated EC2 database that has been brought up to the immediate previous migration head, THE Dashboard SHALL apply the `SLA_Removal_Migration` to completion with no manual intervention beyond running the command.

9. WHEN `flask db upgrade` is invoked against an empty database, THE Dashboard SHALL apply the full migration chain including the `SLA_Removal_Migration` and produce a `revert_case` table that does not contain any of the columns listed in criterion 1.

10. THE `SLA_Removal_Migration` SHALL NOT delete or alter any row in `revert_case`.

---

### Requirement 4: Excel-Driven Pre-Appeal and Post-Appeal Quality Continuity

**User Story:** As a manager, I want Pre-Appeal Quality and Post-Appeal Quality on the dashboard to keep showing the same numbers they show today after the SLA engine is gone, so that I can rely on the parity strip and the reportee breakdown to give me the same metric I trusted before, computed straight from the uploaded Excel.

#### Acceptance Criteria

1. THE Dashboard SHALL retain the function `_calc_pre_appeal_quality(cases)` in `app/blueprints/dashboard.py` with its formula `(D - G) / D * 100` where `D = len(cases)` and `G` is the count of cases with `qc2_judgement` in `{'AUDITOR_INCORRECT', 'BOTH_INCORRECT'}`.

2. THE Dashboard SHALL retain the function `_calc_post_appeal_quality(cases)` in `app/blueprints/dashboard.py` with its formula `(D - G + I) / D * 100` where `D` and `G` are as defined in criterion 1 and `I` is the count of pre-incorrect cases for which `_is_correct_appeal(case)` returns `True`.

3. THE Dashboard SHALL retain the predicate `_is_correct_appeal(case)` in `app/blueprints/dashboard.py` with its current logic, which depends only on `auditor_appeal_judgement`, `auditor_reappeal_final_judgement`, and `qc2_appeal_judgement` — i.e. only on `Excel_Appeal_Columns`.

4. THE Dashboard SHALL NOT introduce any new dependency in `_calc_pre_appeal_quality`, `_calc_post_appeal_quality`, or `_is_correct_appeal` on any of the columns listed in Requirement 3, criterion 1.

5. WHEN `_calc_pre_appeal_quality` is called with an empty list, THE Dashboard SHALL return `0.0`.

6. WHEN `_calc_post_appeal_quality` is called with an empty list, THE Dashboard SHALL return `0.0`.

7. WHEN `_calc_pre_appeal_quality` is called with any non-empty list of `RevertCase` rows, THE Dashboard SHALL return a float in the closed interval `[0.0, 100.0]`.

8. WHEN `_calc_post_appeal_quality` is called with any non-empty list of `RevertCase` rows, THE Dashboard SHALL return a float in the closed interval `[0.0, 100.0]`.

9. FOR ALL non-empty lists of `RevertCase` rows whose only populated appeal-related fields are `Excel_Appeal_Columns`, THE Dashboard SHALL produce a Post-Appeal Quality value greater than or equal to the Pre-Appeal Quality value computed against the same list.

10. THE Dashboard SHALL retain the function `_compute_span_metrics(cases)` in `app/blueprints/dashboard.py` with its current Pre-Appeal-Quality and Post-Appeal-Quality formulas (matching the Auditor-Week Excel parity columns D–K), and SHALL NOT change the `pre_quality` or `post_quality` outputs of that function for any input list of `RevertCase` rows.

11. THE `Parity_Strip` in `manager.html` SHALL continue to render `stats.pre_appeal_quality` and `stats.post_appeal_quality`.

12. THE `Parity_Strip` in `auditor.html` SHALL continue to render `stats.pre_appeal_quality` and `stats.post_appeal_quality`.

13. THE `Reportee_Breakdown` table SHALL continue to render the `pre_quality` and `post_quality` columns for every node and for the "All" overall footer row.

---

### Requirement 5: Remove SLA UI from the Shared Partial

**User Story:** As an auditor or manager looking at the cases table, I want every Take-Action column, Review column, SLA timer cell, and SLA-driven modal gone from the table partial, so that my dashboard shows only the case data that was uploaded and the existing filters / pagination / search continue to work.

#### Acceptance Criteria

1. THE `Shared_Partial` SHALL NOT render a `<th>` for "SLA Timer", "Take Action", "Auditor SLA Timer", or "Manager Action".

2. THE `Shared_Partial` SHALL NOT render any `<td class="sla-timer-cell">`, `<td class="take-action-cell">`, or `<td class="manager-action-cell">` element.

3. THE `Shared_Partial` SHALL NOT render any `<span class="sla-timer">` element.

4. THE `Shared_Partial` SHALL NOT render the `<button class="btn-take-action">` element for any role.

5. THE `Shared_Partial` SHALL NOT render the SLA-cycle column block consisting of the `<th>` headers and `<td>` cells for "Auditor Action", "Manager Decision", "Appeal Remarks", "Mgr Appeal Remarks", and "Final Judgement". (These five columns were SLA-cycle outputs and depended on dropped columns plus the `CaseLifecycle.final_judgement` write path inside the SLA blueprint.)

6. THE `Shared_Partial` SHALL NOT render the `<div id="take-action-modal-bg">` modal markup.

7. THE `Shared_Partial` SHALL NOT render the `<div id="review-modal-bg">` modal markup.

8. THE `Shared_Partial` SHALL NOT emit `data-sla-ms`, `data-sla-status`, `data-mgr-sla-ms`, `data-manager-sla-status`, `data-cycle-stage`, `data-phase`, `data-case-id`, `data-auditor-remarks`, `data-ops-acl`, `data-address-id`, `data-tracking-id`, `data-criticality`, `data-qc2-judgement`, `data-disagreement-type`, or `data-qc2-sub-reason` attributes on any `<tr>` element.

9. THE `Shared_Partial` SHALL retain the filter bar form, the table toolbar (search, page-size selector), the dynamic table header row built from `visible_cols`, the dynamic body cells built from `visible_cols`, the pagination block, and the static fallback header / body when `visible_cols` is empty.

10. THE `Shared_Partial` SHALL retain `<tr>` elements with the `data-row-idx="{{ loop.index0 }}"` attribute and the `onclick="event.stopPropagation()"` row-click hook so the `Case_Detail_Modal` continues to open from `manager.html` and `auditor.html`.

11. THE `Shared_Partial` SHALL retain the `Action Status` filter (`f_action_status`), `Appeal` filter (`f_appeal`), `Pre-Appeal` filter (`f_pre_appeal`), and `Post-Appeal` filter (`f_post_appeal`) since these operate on `Excel_Appeal_Columns` only.

12. THE `Shared_Partial` SHALL NOT contain a filter widget bound to query parameter `f_sla_tab`.

---

### Requirement 6: Remove SLA UI from the Manager Dashboard

**User Story:** As a manager, I want the SLA Status Tabs row, the SLA-driven JS for Take Action and Review, and any cycle-state badge logic gone from `manager.html`, so that the Manager Dashboard shows the parity strip, daily revert trend, reportee breakdown, ACL donut, post-appeal QC2 reasons bar, and the cases table — and nothing else.

#### Acceptance Criteria

1. `manager.html` SHALL NOT render the `SLA_Tabs` row (the block that emits `<a class="sla-tab">` chips and reads `stats.sla_pending`, `stats.sla_appealed`, `stats.sla_no_action`, `stats.sla_breached_aud`, `stats.mgr_pending_review`, `stats.mgr_rejected`, `stats.mgr_approved_edited`, `stats.mgr_breached`).

2. `manager.html` SHALL NOT define or call any of the JavaScript functions `openTakeActionModal`, `selectTakeAction`, `submitTakeAction`, `closeTakeActionModal`, `openReviewModal`, `closeReviewModal`, `submitReview`, `selectReviewAction`, `updateSlaTimers`, or `_tickTimers`.

3. `manager.html` SHALL NOT register any `setInterval` callback that drives an SLA countdown.

4. `manager.html` SHALL NOT contain any reference to `c.sla_status`, `c.sla_deadline`, `c.manager_sla_status`, `c.manager_sla_deadline`, `c.cycle_stage`, `c.auditor_action_type`, `c.auditor_action_at`, `c.manager_action_type`, `c.manager_action_at`, `c.auditor_submitted_remarks`, `c.manager_review_remarks`, `c.auditor_appeal_submitted_remarks`, `c.manager_appeal_review_remarks`, or `c.manager_rejection_remarks`.

5. `manager.html` SHALL retain the two-tab structure (Dashboard tab, Manager View tab), the `Parity_Strip`, the `Daily Revert Trend` chart (`#ch-trend`), the `Reportee_Breakdown` rendered from `span_rollup` and `overall_metrics`, the ACL Share donut (`#ch-acl-share`), the Post-Appeal QC2 Reasons bar (`#ch-reason-share`), the `Case_Detail_Modal`, and the `Cell_Viewer`.

6. `manager.html` SHALL retain the inclusion `{% include 'dashboard/_filters_and_table.html' %}` for the filter bar at the top of the page and a separate inclusion with `show_table_only = true` for the cases table beneath the stats.

7. `manager.html` SHALL retain the `switchTab(tab, el)` function and the `renderAclPie()` redraw hook for the Manager View tab.

8. `manager.html` SHALL NOT render any "Manager Review" banner, "Awaiting Review" badge, "Cycle Closed" badge, "Reviewed" badge, or "SLA Breached" badge on any case row.

---

### Requirement 7: Remove SLA UI from the Auditor Dashboard

**User Story:** As an auditor, I want the SLA Status Tabs row, the SLA timer JS, the Take Action modal JS, and any modal-trigger hooks gone from `auditor.html`, so that my dashboard shows the SLA-status banner, parity strip, revert breakdown, my trend chart, my QC2 reasons bar, and the cases table — and nothing more.

#### Acceptance Criteria

1. `auditor.html` SHALL NOT render the `SLA_Tabs` row (the block that emits `<a class="sla-tab">` chips and reads `stats.sla_pending`, `stats.sla_appealed`, `stats.sla_no_action`, `stats.sla_breached_aud`).

2. `auditor.html` SHALL NOT define or call any of the JavaScript functions `openTakeActionModal`, `selectTakeAction`, `submitTakeAction`, `closeTakeActionModal`, `updateSlaTimers`, or `_tickTimers`.

3. `auditor.html` SHALL NOT register any `setInterval` callback that drives an SLA countdown.

4. `auditor.html` SHALL NOT contain any reference to `c.sla_status`, `c.sla_deadline`, `c.cycle_stage`, `c.auditor_action_type`, `c.auditor_action_at`, or `c.auditor_submitted_remarks`.

5. `auditor.html` SHALL NOT contain any `fetch(...)` call targeting a URL produced by `url_for('sla.auditor_action', ...)` or any other SLA endpoint.

6. `auditor.html` SHALL retain the row-level-security banner, the inclusion of the filter bar (`show_filter_only = true`), the `Parity_Strip`, the "Total Revert Breakdown" four-tile strip, the `My Revert Trend` line chart (`#ch-trend`), the `My QC2 Reasons` bar (`#ch-reason`), the inclusion of the cases table (`show_table_only = true`), the `Case_Detail_Modal`, and the `Cell_Viewer`.

7. `auditor.html` SHALL retain the pagination, search, sort, and `init()` JavaScript that operates on the cases table.

---

### Requirement 8: Remove SLA-Only Stats Fields from the Dashboard Endpoint

**User Story:** As a developer, I want every SLA-only stats field gone from the dashboard endpoint, so that the response object passed to the templates does not carry data computed against columns that no longer exist and there is no remaining SLA bookkeeping inside `dashboard.py`.

#### Acceptance Criteria

1. THE function `_build_stats(cases)` in `app/blueprints/dashboard.py` SHALL NOT compute or return any of the keys `sla_pending`, `sla_appealed`, `sla_no_action`, `sla_breached_aud`, `mgr_pending_review`, `mgr_approved`, `mgr_approved_edited`, `mgr_rejected`, `mgr_breached`, `mgr_pending`, or `appealed_mgr_review`.

2. THE function `_compute_span_metrics(cases)` in `app/blueprints/dashboard.py` SHALL NOT compute or return any of the keys `sla_pending`, `appealed_mgr_review`, `appealed`, `no_action`, `mgr_rejected`, `mgr_modified`, or `sla_breached` that depend on the dropped columns.

3. THE function `_apply_filters(cases, args)` in `app/blueprints/dashboard.py` SHALL NOT consult any of the dropped columns and SHALL NOT branch on `args.get('f_sla_tab')`.

4. THE function `_calc_qc_override_rate(cases)` in `app/blueprints/dashboard.py` SHALL be deleted, since it depends on `manager_action_type` and on `CaseLifecycle.final_judgement` written by the SLA workflow.

5. THE Dashboard SHALL remove `qc_override_rate` from the dict returned by `_build_stats` and SHALL NOT render it in any template.

6. THE function `_build_span_rollup(cases, root_user)` in `app/blueprints/dashboard.py` SHALL retain the Excel-parity metrics (`qcd_cases`, `disagreement_volume`, `pre_appeal_correct`, `pre_appeal_incorrect`, `appeal_volume`, `correct_appeals`, `pre_quality`, `post_quality`) on every node and on the overall footer row.

7. THE template variable iterators that currently render the SLA columns of the `Reportee_Breakdown` (`sla_pending`, `appealed_mgr_review`, `appealed`, `no_action`, `mgr_rejected`, `mgr_modified`, `sla_breached`) SHALL be removed from `manager.html`, leaving only the Excel-parity metric columns in the breakdown.

8. THE Dashboard endpoint SHALL continue to populate `stats.total`, `stats.total_errors`, `stats.appealed_count`, `stats.did_not_appeal_count`, `stats.unactioned_incorrect_count`, `stats.pre_appeal_quality`, `stats.post_appeal_quality`, `stats.qcd_cases`, `stats.disagreement_volume`, `stats.pre_appeal_correct`, `stats.pre_appeal_incorrect`, `stats.appeal_volume`, `stats.correct_appeals`, `stats.date_labels`, `stats.date_data`, `stats.reason_labels`, `stats.reason_data`, `stats.resol_labels`, `stats.resol_data`, `stats.top_aud_labels`, `stats.top_aud_data`, `stats.auditor_incorrect`, `stats.both_incorrect`, and `stats.appeals`.

---

### Requirement 9: Strip SLA Side Effects from the Upload Flow

**User Story:** As a manager uploading an Excel file, I want the upload pipeline to ingest case data without writing any SLA timers, statuses, or lifecycle-action fields, so that the schema matches the new model and uploads complete cleanly.

#### Acceptance Criteria

1. THE function `_build_revert_case_kwargs(...)` in `app/blueprints/upload.py` SHALL NOT include `sla_deadline` or `sla_status` in its returned dict.

2. THE function `_upsert_lifecycle(...)` in `app/blueprints/upload.py` SHALL NOT compute or assign any value to `phase1_sla_deadline`, `phase1_auditor_action`, `phase1_auditor_action_at`, `phase1_auditor_remarks`, `phase1_manager_action`, `phase1_manager_action_at`, `phase1_manager_remarks`, or `phase1_manager_rejection_remarks` on a `CaseLifecycle` row. (Note: the `CaseLifecycle` model itself is not modified by this spec; see the `Cross_Spec_Note` in Requirement 15.)

3. THE function `_stream_parse_and_insert(...)` SHALL continue to populate `auditor_appeal_judgement`, `qc2_appeal_judgement`, and `auditor_reappeal_final_judgement` from the Excel headers `auditor_appeal_judgement`, `qc2_appeal_judgement`, and `auditor_reappeal_final_judgement` respectively.

4. WHEN a manager uploads an Excel file with the same shape and headers used today, THE Dashboard SHALL parse and insert the file successfully without any reference to the columns listed in Requirement 3, criterion 1.

5. THE upload page warning text SHALL continue to read "New cases are added, existing cases are updated, and duplicates are skipped." (carried forward from `rdr-dashboard-hardening` Requirement 5, criterion 7) and SHALL NOT mention SLA, action, deadline, or appeal cycle.

---

### Requirement 10: Migration Compatibility on the Populated EC2 Database

**User Story:** As an operator deploying the changes to EC2, I want `flask db upgrade` to apply the `SLA_Removal_Migration` cleanly against the existing populated `app.db` shipped via git, so that I do not have to drop the database, run manual SQL, or restore from backup to roll forward.

#### Acceptance Criteria

1. WHEN `flask db upgrade head` is invoked against the EC2 `app.db` whose Alembic head matches the immediate previous head before the `SLA_Removal_Migration`, THE Dashboard SHALL apply the `SLA_Removal_Migration` and exit with status `0`.

2. WHEN `flask db upgrade head` is re-invoked after a successful first apply, THE Dashboard SHALL exit with status `0` and SHALL NOT make further schema changes.

3. WHEN the migration is applied, THE Dashboard SHALL preserve the row count of `revert_case` such that `SELECT COUNT(*) FROM revert_case` returns the same value before and after migration.

4. WHEN the application is started after the migration has been applied, THE Dashboard SHALL load every existing `RevertCase` row through `RevertCase.query.all()` without raising a SQLAlchemy `OperationalError` or `InvalidRequestError`.

5. WHEN the manager dashboard `GET /` is requested with a logged-in `manager` user after the migration has been applied, THE Dashboard SHALL return HTTP 200 and render the page using only the columns that survive the migration.

6. WHEN the auditor dashboard `GET /` is requested with a logged-in `auditor` user after the migration has been applied, THE Dashboard SHALL return HTTP 200 and render the page using only the columns that survive the migration.

7. WHEN the cases CSV export `GET /export-csv` is requested after the migration has been applied, THE Dashboard SHALL return HTTP 200 with a CSV body containing one row per surviving `RevertCase` and SHALL NOT emit any header derived from the dropped columns.

8. THE `SLA_Removal_Migration` SHALL declare the previous Alembic head as its `down_revision` so that `flask db history` shows a single linear chain.

---

### Requirement 11: Preserve Auth, Profile, Cases Table, Charts, and Existing Excel-Driven Filters

**User Story:** As any logged-in user (manager, skip_manager, admin, or auditor), I want the auth flow, profile page, cases table, daily revert trend, ACL donut, post-appeal QC2 reasons bar, parity strip, reportee breakdown, and existing Excel-driven filters to keep behaving exactly as they do today, so that the removal is invisible from a feature standpoint outside of the SLA UI itself.

#### Acceptance Criteria

1. THE Dashboard SHALL retain the `auth` blueprint at URL prefix `/auth` and all routes within it, including login, logout, profile, and email-verification flows.

2. THE Dashboard SHALL retain the manager / skip_manager / admin / auditor login and role check behaviour as defined today.

3. THE Dashboard SHALL retain the `Cases_Table` columns derived from `MANAGER_TABLE_COLS` for managers and skip_managers and from `AUDITOR_TABLE_COLS` for auditors, filtered by `_compute_visible_cols(role, columns_present)` in `app/blueprints/dashboard.py`.

4. THE Dashboard SHALL retain the manager-side filters: Auditor search, Span multiselect, Location, From, To, Week, Month, Judgement, QC2 Reason, Sub Reason, Resolution, ACL, Action Status, Appeal, Criticality, Pre-Appeal, Post-Appeal.

5. THE Dashboard SHALL retain the auditor-side filters: From, To, Week, Month, Judgement, QC2 Reason, Sub Reason, Resolution, ACL, Action Status, Appeal, Criticality, Pre-Appeal, Post-Appeal.

6. THE Dashboard SHALL retain `_get_active_cases(auditor_login=None)` with its current default sort by `audit_date` ascending and 60-day cutoff window.

7. THE Dashboard SHALL retain the `Daily Revert Trend` chart on `manager.html`, the `My Revert Trend` chart on `auditor.html`, and the `My QC2 Reasons` bar on `auditor.html`.

8. THE Dashboard SHALL retain the ACL Share donut, the Post-Appeal QC2 Reasons bar with the "No Reason Provided" normalisation (handled by `_normalize_qc2_reason`), and the per-row reactivity hooked to `selectSpanRow(rowId)` on the Manager View tab.

9. THE Dashboard SHALL retain the `Case_Detail_Modal` opened by `openModal(idx)` and closed by `closeModal()` in both `manager.html` and `auditor.html`.

10. THE Dashboard SHALL retain the `Cell_Viewer` popover behaviour in both `manager.html` and `auditor.html`.

11. THE `Holiday_Model` table and the `/admin/holidays` route SHALL remain in the codebase after this spec is applied. (Removal of the `Holiday_Model`, which exists solely to support the deleted `sla_breach_check` job, is recorded as a `Cross_Spec_Note` in Requirement 15; the model becomes vestigial after this spec but does not cause runtime errors and is left in place for follow-up.)

---

### Requirement 12: Re-Upload Latest-Wins Behavior for Appeal Outcomes

**User Story:** As a manager, I want a previously-uploaded case that appears in a newer Excel dump to reflect the latest appeal verdicts from the new file, so that Pre-Appeal and Post-Appeal Quality always track the most recent ground truth without me having to manually clear or merge data.

#### Acceptance Criteria

1. WHEN a manager uploads an Excel file containing a row whose `(address_id, audit_date, auditor_login)` tuple matches an existing `RevertCase` row, THE Dashboard SHALL update that `RevertCase` row's `auditor_appeal_judgement`, `qc2_appeal_judgement`, and `auditor_reappeal_final_judgement` fields with the values from the new file.

2. WHEN a manager uploads an Excel file containing a row whose `(address_id, audit_date, auditor_login)` tuple matches an existing `RevertCase` row, THE Dashboard SHALL update that row's `qc2_judgement`, `qc2_reason`, `qc2_sub_reason`, and other non-identity Excel-derived fields with the values from the new file using the existing upsert path in `app/blueprints/upload.py`.

3. WHEN a manager uploads an Excel file containing a row whose `(address_id, audit_date, auditor_login)` tuple has no match in `revert_case`, THE Dashboard SHALL insert a new `RevertCase` row populated from the file.

4. WHEN a re-upload changes a case's `auditor_appeal_judgement`, `qc2_appeal_judgement`, or `auditor_reappeal_final_judgement` value, THE Dashboard SHALL recompute Pre-Appeal Quality and Post-Appeal Quality on the next dashboard request using the updated values, without requiring an application restart.

5. THE Dashboard SHALL NOT preserve any prior in-dashboard appeal-cycle state on update, since the SLA engine and its columns no longer exist after this spec lands.

---

### Requirement 13: Graceful Handling of Uploads Missing Appeal Columns

**User Story:** As a manager uploading an Excel file produced before the appeal columns are filled in (or by a tool that omits them entirely), I want the dashboard to ingest the file as "no appeal has happened yet" and continue rendering the parity strip without errors, so that the upload pipeline is robust to upstream timing variability.

#### Acceptance Criteria

1. WHEN an uploaded Excel file does not contain a header named `auditor_appeal_judgement`, THE Dashboard SHALL parse and insert the file successfully and SHALL store `NULL` (or empty string) for `RevertCase.auditor_appeal_judgement` on every row from that file.

2. WHEN an uploaded Excel file does not contain a header named `qc2_appeal_judgement`, THE Dashboard SHALL parse and insert the file successfully and SHALL store `NULL` (or empty string) for `RevertCase.qc2_appeal_judgement` on every row from that file.

3. WHEN an uploaded Excel file does not contain a header named `auditor_reappeal_final_judgement`, THE Dashboard SHALL parse and insert the file successfully and SHALL store `NULL` (or empty string) for `RevertCase.auditor_reappeal_final_judgement` on every row from that file.

4. WHEN an uploaded Excel file contains the `auditor_appeal_judgement` header but a given row leaves the cell empty, THE Dashboard SHALL store `NULL` (or empty string) for that row's `auditor_appeal_judgement` field.

5. IF every row in a `RevertCase` set has empty `Excel_Appeal_Columns`, THEN THE Dashboard SHALL render the parity strip with `appeal_volume = 0`, `correct_appeals = 0`, and `post_appeal_quality == pre_appeal_quality` without raising an exception.

6. IF `_is_correct_appeal(case)` is called with a `RevertCase` whose `Excel_Appeal_Columns` are all `NULL` or empty, THEN THE Dashboard SHALL return `False`.

7. WHEN any subset of `Excel_Appeal_Columns` is missing across the case set, THE Dashboard SHALL render the manager dashboard, the auditor dashboard, the cases table, the daily revert trend, the ACL donut, the post-appeal QC2 reasons bar, and the reportee breakdown without raising an exception.

8. THE Dashboard SHALL NOT log an error or warning at higher than `INFO` level for the absence of any of the three `Excel_Appeal_Columns` headers.

---

### Requirement 14: EC2 Deploy Step Boundary and APScheduler Dependency Cleanup

**User Story:** As an operator deploying this change to EC2, I want the deploy procedure to be exactly `git pull` then `pip install -r requirements.txt` then `flask db upgrade` then `systemctl restart rdr-dashboard`, with no extra manual SLA-related steps and with `APScheduler` removed from `requirements.txt` if it is no longer needed by any surviving job, so that the cutover is mechanical and minimal.

#### Acceptance Criteria

1. THE Dashboard SHALL produce a deploy procedure documented in this spec (and surfaced in the design / tasks phases) consisting of exactly four shell commands on the EC2 host:

   1. `git pull`
   2. `pip install -r requirements.txt`
   3. `flask db upgrade`
   4. `systemctl restart rdr-dashboard`

2. THE deploy procedure SHALL NOT include any manual SQL command, any manual file deletion, any manual environment-variable change, or any manual scheduler-control command.

3. WHERE both `app/export_job.py` and `app/archiving_job.py` continue to be invoked by `BackgroundScheduler` from `apscheduler.schedulers.background`, THE Dashboard SHALL retain `APScheduler==3.10.4` in `requirements.txt`.

4. WHERE `app/export_job.py` and `app/archiving_job.py` no longer require `BackgroundScheduler` (for example because the design phase replaces APScheduler with `cron`, `systemd` timers, or a different scheduler library), THE Dashboard SHALL remove the line `APScheduler==3.10.4` from `requirements.txt`.

5. THE design phase of this spec SHALL make the `APScheduler` retain-vs-remove decision explicit and SHALL record it in `design.md`. The decision SHALL be driven solely by whether `BackgroundScheduler` is still imported anywhere in the surviving codebase.

6. THE Dashboard SHALL NOT introduce any new runtime dependency in `requirements.txt` as part of this spec.

7. WHEN `gunicorn` re-imports the application after `systemctl restart rdr-dashboard`, THE Dashboard SHALL start successfully with no `ImportError`, no `OperationalError`, and no `AttributeError` arising from the removal of SLA code or columns.

---

### Requirement 15: Cross-Spec Notes (No Edits in This Phase)

**User Story:** As the spec maintainer, I want the spec to record exactly which sections of `rdr-dashboard-hardening` and `sla-revert-cycle` become obsolete or need follow-up edits, so that the next round of spec work has a clear, written record without modifying those documents during this phase.

#### Acceptance Criteria

1. THE Dashboard SHALL NOT modify `.kiro/specs/rdr-dashboard-hardening/requirements.md`, `.kiro/specs/rdr-dashboard-hardening/design.md`, or `.kiro/specs/rdr-dashboard-hardening/tasks.md` during the requirements phase of this spec.

2. THE Dashboard SHALL NOT modify, rename, or delete the directory `.kiro/specs/sla-revert-cycle/` during the requirements phase of this spec.

3. THE requirements document for this spec SHALL record the following `Cross_Spec_Notes` for follow-up after this spec lands:

   1. **`rdr-dashboard-hardening` Requirement 1 (SLA Timer Script Deduplication)** — Becomes obsolete in its entirety. There is no longer any SLA timer to deduplicate. Action: drop Requirement 1.

   2. **`rdr-dashboard-hardening` Requirement 2 (APScheduler Job Isolation and Error Handling)** — Acceptance criteria 2.1, 2.2, 2.3, 2.4, 2.5 reference the removed jobs (`run_auditor_reminders`, `run_manager_reminders`, `run_manager_digest`, `sla_breach_check`). Action: rewrite Requirement 2 to apply isolation only to the surviving jobs (`export_job`, `archiving_check`).

   3. **`rdr-dashboard-hardening` Requirement 3, criterion 9 (Logging on SLA actions)** — `auditor_action_type`, `auditor_action_at`, `manager_action_type` no longer exist. Action: drop criterion 3.9.

   4. **`rdr-dashboard-hardening` Requirement 4, criteria 4.10–4.11 (Slack Retry calls in `app/blueprints/sla.py`)** — The blueprint is deleted. Action: drop criteria 4.10 and 4.11.

   5. **`rdr-dashboard-hardening` Requirement 5 (Pending SLA Spec Bug Fixes — P1, P5, P6, P7)** — All four bullets target SLA UI or behaviour that is being removed. Action: drop Requirement 5 in its entirety.

   6. **`rdr-dashboard-hardening` Requirement 6, criterion 6.2 and 6.6 (Export job filter and CSV columns)** — The export filter `cycle_stage IN ('closed', 'sla_breached', 'reappeal_reviewed', 'appeal_reviewed')` and the SLA-derived CSV columns (`cycle_stage`, `final_judgement`, `auditor_action_type`, `auditor_action_at`, `auditor_submitted_remarks`, `manager_action_type`, `manager_action_at`, `manager_review_remarks`, `manager_rejection_remarks`, `sla_deadline`) all reference dropped columns. Action: rewrite Requirement 6 so the export filter is "all rows from the active upload (or last-N-days window)" and remove the SLA-derived CSV columns from the column list.

   7. **`rdr-dashboard-hardening` Requirement 8 (Holiday Calendar)** — The `Holiday` table exists only to pause the deleted `sla_breach_check` job. Action: drop Requirement 8 and remove the `Holiday` model and `/admin/holidays` route in a follow-up spec.

   8. **`sla-revert-cycle` spec folder** — All eleven requirements describe the SLA engine being removed. Action: mark the `sla-revert-cycle` spec as obsolete in a follow-up commit (for example by renaming the folder to `sla-revert-cycle.archived/` or adding an `OBSOLETE.md` marker file). Do not delete during this spec.

4. THE requirements document SHALL state explicitly that `sla_started_at` is listed in the user's removal request but does not exist in `app/models.py`. The actual columns dropped are the nineteen listed in Requirement 3, criterion 1. No `sla_started_at` removal action is required.

5. THE requirements document SHALL state explicitly that the `CaseLifecycle` model retains its phase-1 SLA fields (`phase1_sla_deadline`, `phase1_auditor_action`, `phase1_auditor_action_at`, `phase1_auditor_remarks`, `phase1_manager_action`, `phase1_manager_action_at`, `phase1_manager_remarks`, `phase1_manager_rejection_remarks`) after this spec lands, since the user's scope decision named only `RevertCase`. A follow-up spec may drop these fields once the absence of the SLA blueprint has been verified in production.

---

## Correctness Properties

These properties drive the property-based tests written during the design and implementation phases. Every property maps to one or more acceptance criteria above. The Excel-only regression-prevention property (Property 1) is the headline guarantee of this spec.

---

### Property 1: Excel-Only Path Equals Legacy SLA-Tracked Path for Pre/Post Quality (Regression Prevention)

**Validates:** Requirement 4, criteria 4.1–4.13.

**Statement:** For any list of `RevertCase` rows whose `qc2_judgement`, `auditor_appeal_judgement`, `qc2_appeal_judgement`, and `auditor_reappeal_final_judgement` fields are populated identically in the pre-removal model and in the post-removal model, the Pre-Appeal Quality and Post-Appeal Quality values produced by the post-removal `_calc_pre_appeal_quality` and `_calc_post_appeal_quality` SHALL be exactly equal to the values produced by the pre-removal versions of the same functions on the same input.

**Generator:** Hypothesis builds a list of synthetic `RevertCase`-shaped namedtuples with:
- `qc2_judgement` drawn from `{'AUDITOR_INCORRECT', 'BOTH_INCORRECT', 'QC_INCORRECT', 'BOTH_CORRECT', 'AUDITOR_CORRECT', None}`
- `auditor_appeal_judgement` drawn from `{'YES', 'NO', 'BOTH CORRECT', None, ''}` (case-randomised)
- `qc2_appeal_judgement` drawn from `{'valid', 'invalid', '', None}`
- `auditor_reappeal_final_judgement` drawn from `{'CORRECT', 'BOTH CORRECT', 'GL', 'Auditor Correct', 'INCORRECT', '', None}`
- (Pre-removal extra fields irrelevant for the property) `sla_status`, `cycle_stage`, etc. set to arbitrary garbage in the pre-removal copy and unset in the post-removal copy

**Property:** `pre_post(post_removal_cases) == pre_post(legacy_cases_with_same_excel_columns)` where `pre_post(cs)` returns the tuple `(_calc_pre_appeal_quality(cs), _calc_post_appeal_quality(cs))`.

This is the regression-prevention property. It guarantees the SLA-engine removal does not move the parity-strip numbers for any input that would have produced a given output before the change.

---

### Property 2: Pre-Appeal Quality Bounds and Empty Behaviour

**Validates:** Requirement 4, criteria 4.5, 4.7.

**Statement:** `_calc_pre_appeal_quality(cs)` returns `0.0` for `cs == []` and a float in `[0.0, 100.0]` for any non-empty list of `RevertCase` rows.

**Generator:** Hypothesis lists of `RevertCase`-shaped namedtuples of length 0–200 with `qc2_judgement` drawn from the full domain.

**Property:** `0.0 <= _calc_pre_appeal_quality(cs) <= 100.0` and `_calc_pre_appeal_quality([]) == 0.0`.

---

### Property 3: Post-Appeal Quality Bounds, Empty Behaviour, and Pre/Post Monotonicity

**Validates:** Requirement 4, criteria 4.6, 4.8, 4.9.

**Statement:** For all non-empty `cs`, `_calc_post_appeal_quality(cs) >= _calc_pre_appeal_quality(cs)`, both values are in `[0.0, 100.0]`, and both return `0.0` for `cs == []`.

**Generator:** Hypothesis lists of `RevertCase`-shaped namedtuples; `auditor_appeal_judgement`, `qc2_appeal_judgement`, `auditor_reappeal_final_judgement` independently sampled.

**Property:**
- `_calc_post_appeal_quality([]) == 0.0`
- `_calc_pre_appeal_quality([]) == 0.0`
- For non-empty `cs`: `_calc_pre_appeal_quality(cs) <= _calc_post_appeal_quality(cs) <= 100.0`.

---

### Property 4: `_is_correct_appeal` Depends Only on Excel Appeal Columns

**Validates:** Requirement 4, criterion 4.4.

**Statement:** For any two `RevertCase` rows `a` and `b` that agree on `auditor_appeal_judgement`, `qc2_appeal_judgement`, and `auditor_reappeal_final_judgement` (modulo case and surrounding whitespace), `_is_correct_appeal(a) == _is_correct_appeal(b)` regardless of any other field, including any of the columns dropped by Requirement 3.

**Generator:** Hypothesis pairs of namedtuples that share the three Excel appeal columns by construction and have arbitrary values in every other field.

**Property:** `_is_correct_appeal(a) == _is_correct_appeal(b)`.

---

### Property 5: Migration Round-Trip Preserves Non-Dropped Columns

**Validates:** Requirement 3, criteria 3.4, 3.5; Requirement 10, criterion 10.3.

**Statement:** For any populated SQLite database whose `revert_case` table contains the pre-removal schema, applying `SLA_Removal_Migration.upgrade()` followed by `SLA_Removal_Migration.downgrade()` SHALL preserve every value in every column not listed in Requirement 3, criterion 1, and SHALL preserve the row count of `revert_case`. The dropped columns reappear as NULL after `downgrade()` (the migration is intentionally lossy in that direction).

**Generator:** Hypothesis builds an in-memory SQLite DB with a configurable number of synthetic `RevertCase` rows and arbitrary values for non-dropped columns; the migration is applied programmatically.

**Property:**
- `count(revert_case)` is invariant across `upgrade()` and `downgrade()`.
- `SELECT non_dropped_cols FROM revert_case ORDER BY id` is invariant across `upgrade()` followed by `downgrade()`.

---

### Property 6: Filter Pipeline Independence from Dropped Columns

**Validates:** Requirement 8, criterion 8.3.

**Statement:** For any list of `RevertCase` rows and any combination of filter query-parameter values that includes `f_sla_tab` (or any other key bound to a dropped column), `_apply_filters(cases, args)` SHALL return the same list it returns when `f_sla_tab` is dropped from `args`.

**Generator:** Hypothesis builds (`cases`, `args`) pairs; `args` includes `f_sla_tab` drawn from `{'pending', 'appealed', 'no_action', 'mgr_review', 'mgr_rejected', 'mgr_edited', 'breached', '', None}` and the existing valid filter keys.

**Property:** `_apply_filters(cases, args) == _apply_filters(cases, drop(args, 'f_sla_tab'))`.

---

### Property 7: Span Rollup Quality Aggregation Equals Direct Computation

**Validates:** Requirement 4, criterion 4.10; Requirement 8, criterion 8.6.

**Statement:** For any list of `RevertCase` rows and any user that is the root of a span rollup, the `pre_quality` and `post_quality` values on every node N in the rollup SHALL equal `_calc_pre_appeal_quality(cs_N)` and `_calc_post_appeal_quality(cs_N)` respectively, where `cs_N` is the union of all `RevertCase` rows whose `auditor_login` falls anywhere in the subtree rooted at N.

**Generator:** Hypothesis constructs a small org tree of `User` rows with `org_manager` links plus a list of `RevertCase` rows whose `auditor_login` and `manager` values are drawn from the tree.

**Property:** For every node `N` in `_build_span_rollup(cases, root)`:
- `N.metrics['pre_quality'] == _calc_pre_appeal_quality(cs_N)`
- `N.metrics['post_quality'] == _calc_post_appeal_quality(cs_N)`

---

### Property 8: Idempotent Migration Apply

**Validates:** Requirement 10, criteria 10.1, 10.2.

**Statement:** Applying the full migration chain to a fresh database, then re-running `flask db upgrade head` against the resulting database, SHALL produce no schema changes on the second invocation.

**Test type:** Single integration test (one example, not Hypothesis-driven). Flagged here as a correctness property because it is a hard requirement of the EC2 deployment story; property-based testing is not an appropriate tool for it (cf. the workflow's PBT-vs-integration-test guidance).

---

### Property 9: Two Surviving Scheduler Jobs

**Validates:** Requirement 2, criterion 2.11.

**Statement:** After application start, the set of registered APScheduler job ids SHALL equal `{'export_job', 'archiving_check'}`.

**Test type:** Single integration test asserting `set(job.id for job in scheduler.get_jobs()) == {'export_job', 'archiving_check'}`. Not a Hypothesis property — there is nothing to vary.

---

### Property 10: No Live HTTP Path to Removed SLA Routes

**Validates:** Requirement 1, criteria 1.4, 1.5, 1.6.

**Statement:** Every URL that was a valid SLA route before this spec SHALL return HTTP 404 after this spec lands.

**Test type:** Small integration test sweeping `POST /sla/action/1`, `POST /sla/manager-action/1`, `GET /sla/`, and `GET /sla/anything`. Not Hypothesis-driven — the endpoint set is closed and small.

---

## Cross-Spec Note Summary (for follow-up specs)

This block is informational; it duplicates the actionable items from Requirement 12, criterion 3 in a single place to make the follow-up easier to plan.

| Spec | Section | Action |
| --- | --- | --- |
| `rdr-dashboard-hardening` | Req 1 (SLA Timer dedupe) | Drop entirely |
| `rdr-dashboard-hardening` | Req 2 (Scheduler isolation) | Rewrite to cover only `export_job` + `archiving_check` |
| `rdr-dashboard-hardening` | Req 3.9 (SLA action logging) | Drop |
| `rdr-dashboard-hardening` | Req 4.10–4.11 (`_dm_with_retry` in `sla.py`) | Drop |
| `rdr-dashboard-hardening` | Req 5 (P1, P5, P6, P7) | Drop entirely |
| `rdr-dashboard-hardening` | Req 6.2, 6.6 (Export filter and CSV cols) | Rewrite to use surviving columns and drop SLA-derived ones |
| `rdr-dashboard-hardening` | Req 8 (Holiday Calendar) | Drop in a follow-up spec along with the `Holiday` model |
| `sla-revert-cycle` | Whole spec | Mark obsolete (rename folder or add `OBSOLETE.md` marker) |

These items are NOT applied during the requirements phase of `sla-engine-removal`. They are queued for a follow-up commit after the removal lands.
