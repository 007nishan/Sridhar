# Requirements Document

## Introduction

This document describes the requirements for the **SLA Revert Cycle** feature of the RDR Dashboard. The feature introduces a 24-hour SLA (Service Level Agreement) cycle for every revert case uploaded to the system. Auditors must take action on each case within 24 hours of upload time. When an auditor submits an appeal or re-appeal, a second 24-hour SLA window opens for the assigned manager to review and respond.

The system tracks SLA state on each `RevertCase` row, renders live countdown timers in both the auditor and manager dashboards, sends proactive Slack DM reminders at the 6-hour and 3-hour marks, and sends a periodic digest to managers listing all cases awaiting their review. All cases remain permanently visible; no automatic deletion occurs.

The feature builds on the existing Flask/SQLite application, the `RevertCase` model, the `Upload` model, the `slack_notify.py` Slack helper, and the APScheduler background job infrastructure.

---

## Glossary

- **Dashboard**: The Flask web application (RDR Dashboard).
- **SLA**: Service Level Agreement — a 24-hour window within which a required action must be taken.
- **Auditor_SLA**: The first SLA window. Starts at `upload.uploaded_at` and expires 24 hours later. Applies to every `RevertCase` row.
- **Manager_SLA**: The second SLA window. Starts when an auditor submits an appeal or re-appeal and expires 24 hours later. Applies only to cases where the auditor has submitted an appeal or re-appeal.
- **SLA_Deadline**: The `DateTime` field `sla_deadline` on `RevertCase`, equal to `upload.uploaded_at + 24 hours`.
- **Manager_SLA_Deadline**: The `DateTime` field `manager_sla_deadline` on `RevertCase`, equal to `auditor_action_at + 24 hours`.
- **SLA_Status**: The `sla_status` field on `RevertCase`. Valid values: `pending`, `appealed`, `reappealed`, `no_action`, `disposed`.
- **Manager_SLA_Status**: The `manager_sla_status` field on `RevertCase`. Valid values: `pending`, `approved`, `approved_edited`, `rejected`.
- **Auditor**: A user with the `auditor` role. Sees only their own cases.
- **Manager**: A user with the `manager` or `skip_manager` role. Sees all cases under their span.
- **SLA_Timer**: The client-side countdown widget rendered in the dashboard data table.
- **Action_Popup**: The small inline popup shown when an auditor clicks "Take Action", offering three choices: Appeal, Re-Appeal, No Appeal / Re-Appeal.
- **Action_Modal**: The full-screen modal shown when an auditor selects Appeal or Re-Appeal, displaying case details and a remarks textarea.
- **Review_Modal**: The full-screen modal shown when a manager clicks "Review", displaying case details, auditor remarks, and action buttons.
- **Scheduler**: The APScheduler instance embedded in the Flask application.
- **Slack_Client**: The `slack_sdk.WebClient` instance used to send Slack DMs via `alias@amazon.com` email lookup.
- **AID**: Address ID — the `address_id` field on `RevertCase`, used as the primary case identifier in Slack messages.
- **Digest**: A periodic Slack DM sent to a manager listing all cases awaiting their review.

---

## Requirements

### Requirement 1: SLA Fields on RevertCase

**User Story:** As a developer, I want the `RevertCase` model to carry all SLA-related fields, so that the system can track deadlines, actions, and notification state for every case.

#### Acceptance Criteria

1. THE Dashboard SHALL add the following fields to the `RevertCase` model: `sla_deadline` (DateTime), `sla_status` (String, default `'pending'`), `auditor_action_at` (DateTime, nullable), `auditor_action_type` (String, nullable), `auditor_submitted_remarks` (Text, nullable), `manager_sla_deadline` (DateTime, nullable), `manager_sla_status` (String, nullable), `manager_action_at` (DateTime, nullable), `manager_action_type` (String, nullable), `manager_review_remarks` (Text, nullable), `auditor_6h_notified` (Boolean, default `False`), `auditor_3h_notified` (Boolean, default `False`), `manager_6h_notified` (Boolean, default `False`), `manager_3h_notified` (Boolean, default `False`), `manager_digest_notified_at` (DateTime, nullable).
2. WHEN a new `RevertCase` row is inserted during an upload, THE Dashboard SHALL set `sla_deadline` to `upload.uploaded_at + 24 hours` and `sla_status` to `'pending'`.
3. THE Dashboard SHALL provide a Flask-Migrate (Alembic) migration script that adds all fields listed in criterion 1 to the `revert_case` table without dropping or modifying existing columns.
4. WHEN the migration is applied to a database containing existing `RevertCase` rows, THE Dashboard SHALL set `sla_deadline` for those rows to `upload.uploaded_at + 24 hours` and `sla_status` to `'pending'`.
5. THE `sla_status` field SHALL only accept the values `'pending'`, `'appealed'`, `'reappealed'`, `'no_action'`, or `'disposed'`.
6. THE `manager_sla_status` field SHALL only accept the values `'pending'`, `'approved'`, `'approved_edited'`, `'rejected'`, or `NULL`.
7. THE `auditor_action_type` field SHALL only accept the values `'appeal'`, `'reappeal'`, `'no_action'`, or `NULL`.
8. THE `manager_action_type` field SHALL only accept the values `'approve'`, `'approve_edit'`, `'reject'`, or `NULL`.

---

### Requirement 2: Auditor Dashboard — SLA Timer Column

**User Story:** As an Auditor, I want to see a live countdown timer for each of my cases, so that I always know how much time I have left to take action before the SLA expires.

#### Acceptance Criteria

1. THE Dashboard SHALL prepend an "SLA Timer" column as the first column in the auditor data table, before all existing columns.
2. WHILE `sla_status == 'pending'` AND the current time is before `sla_deadline`, THE SLA_Timer SHALL display a countdown in `HH:MM` format showing the time remaining until `sla_deadline`.
3. WHEN the time remaining until `sla_deadline` is greater than 6 hours, THE SLA_Timer SHALL render in the default (white/unstyled) colour.
4. WHEN the time remaining until `sla_deadline` is 6 hours or less AND greater than 3 hours, THE SLA_Timer SHALL render in orange.
5. WHEN the time remaining until `sla_deadline` is 3 hours or less AND the current time is before `sla_deadline`, THE SLA_Timer SHALL render in red AND SHALL display the countdown in `HH:MM:SS` format (including seconds).
6. WHEN `sla_status` is `'disposed'`, `'no_action'`, `'appealed'`, or `'reappealed'` AND the auditor has taken action, THE SLA_Timer SHALL display the text "✅ Disposed" in green.
7. WHEN the current time is past `sla_deadline` AND `sla_status == 'pending'`, THE SLA_Timer SHALL display the text "⏰ SLA Breached" in red.
8. THE SLA_Timer SHALL update in real time using client-side JavaScript without requiring page reload or server polling.
9. THE Dashboard SHALL embed the `sla_deadline` value for each case as a data attribute in the rendered HTML so that the client-side timer can compute remaining time without additional API calls.

---

### Requirement 3: Auditor Dashboard — Take Action Column

**User Story:** As an Auditor, I want a "Take Action" button on each pending case, so that I can submit my appeal decision or mark a case as no-action directly from the dashboard.

#### Acceptance Criteria

1. THE Dashboard SHALL prepend a "Take Action" column as the second column in the auditor data table, immediately after the SLA Timer column.
2. WHEN `sla_status == 'pending'`, THE Dashboard SHALL render a "Take Action" button in the Take Action column for that row.
3. WHEN an Auditor clicks "Take Action", THE Dashboard SHALL display an inline Action_Popup with three options: "Appeal", "Re-Appeal", and "No Appeal / Re-Appeal".
4. WHEN an Auditor selects "No Appeal / Re-Appeal" from the Action_Popup, THE Dashboard SHALL POST to `/sla/action/<case_id>` with `action=no_action`.
5. WHEN the server receives `action=no_action`, THE Dashboard SHALL set `sla_status` to `'no_action'`, set `auditor_action_at` to the current UTC time, and set `auditor_action_type` to `'no_action'`.
6. WHEN an Auditor selects "Appeal" or "Re-Appeal" from the Action_Popup, THE Dashboard SHALL open the Action_Modal displaying the following case fields (only if the field is non-empty): `ops_acl`, `address_id`, `tracking_id`, `criticality`, `qc2_judgement`, `disagreement_type`, `qc2_sub_reason`.
7. THE Action_Modal SHALL include a remarks textarea where the Auditor can enter free-text remarks before submitting.
8. WHEN an Auditor submits the Action_Modal with action `'appeal'`, THE Dashboard SHALL POST to `/sla/action/<case_id>` with `action=appeal` and the remarks text.
9. WHEN an Auditor submits the Action_Modal with action `'reappeal'`, THE Dashboard SHALL POST to `/sla/action/<case_id>` with `action=reappeal` and the remarks text.
10. WHEN the server receives `action=appeal`, THE Dashboard SHALL set `sla_status` to `'appealed'`, `auditor_action_at` to the current UTC time, `auditor_action_type` to `'appeal'`, `auditor_submitted_remarks` to the submitted text, `manager_sla_deadline` to `auditor_action_at + 24 hours`, and `manager_sla_status` to `'pending'`.
11. WHEN the server receives `action=reappeal`, THE Dashboard SHALL set `sla_status` to `'reappealed'`, `auditor_action_at` to the current UTC time, `auditor_action_type` to `'reappeal'`, `auditor_submitted_remarks` to the submitted text, `manager_sla_deadline` to `auditor_action_at + 24 hours`, and `manager_sla_status` to `'pending'`.
12. WHEN an auditor has already taken action on a case (`sla_status` is not `'pending'`), THE Dashboard SHALL replace the "Take Action" button with a green "Disposed" badge and SHALL NOT render a clickable button.
13. IF an Auditor attempts to POST to `/sla/action/<case_id>` for a case where `sla_status` is not `'pending'`, THEN THE Dashboard SHALL return an error response and make no state change.

---

### Requirement 4: Manager Dashboard — Auditor SLA Timer Column

**User Story:** As a Manager, I want to see the auditor SLA countdown for every case in my view, so that I can monitor whether my auditors are acting within their SLA window.

#### Acceptance Criteria

1. THE Dashboard SHALL prepend an "Auditor SLA Timer" column as the first column in the manager data table, before all existing columns.
2. THE Auditor SLA Timer column in the manager view SHALL apply the same display rules as defined in Requirement 2 (countdown format, colour thresholds, "✅ Disposed", "⏰ SLA Breached").
3. THE Auditor SLA Timer column in the manager view SHALL be read-only; managers SHALL NOT be able to take auditor actions from this column.

---

### Requirement 5: Manager Dashboard — Manager Action Column

**User Story:** As a Manager, I want a dedicated column showing my review status and a "Review" button for cases awaiting my action, so that I can efficiently process auditor appeals within my SLA window.

#### Acceptance Criteria

1. THE Dashboard SHALL prepend a "Manager Action" column as the second column in the manager data table, immediately after the Auditor SLA Timer column.
2. WHEN `sla_status == 'pending'` (auditor has not yet acted), THE Dashboard SHALL render the Manager Action cell as empty or greyed out.
3. WHEN `sla_status` is `'appealed'` or `'reappealed'` AND `manager_sla_status == 'pending'`, THE Dashboard SHALL render a "Review" button in the Manager Action cell.
4. WHEN `sla_status` is `'appealed'` or `'reappealed'` AND `manager_sla_status == 'pending'`, THE Dashboard SHALL also render a manager SLA countdown timer in the Manager Action cell, applying the same colour rules as the auditor SLA timer (orange ≤ 6h, red ≤ 3h with seconds).
5. WHEN a Manager clicks "Review", THE Dashboard SHALL open the Review_Modal displaying: the case fields (`ops_acl`, `address_id`, `tracking_id`, `criticality`, `qc2_judgement`, `disagreement_type`, `qc2_sub_reason`, only if non-empty), the auditor's submitted remarks (read-only), and three action buttons: "Approve", "Approve & Edit", "Reject".
6. WHEN a Manager clicks "Approve" in the Review_Modal, THE Dashboard SHALL POST to `/sla/manager-action/<case_id>` with `action=approve`.
7. WHEN the server receives `action=approve`, THE Dashboard SHALL set `manager_action_type` to `'approve'`, `manager_review_remarks` to the value of `auditor_submitted_remarks`, `manager_action_at` to the current UTC time, and `manager_sla_status` to `'approved'`.
8. WHEN a Manager clicks "Approve & Edit" in the Review_Modal, THE Dashboard SHALL display an editable textarea pre-filled with the auditor's submitted remarks.
9. WHEN a Manager submits the "Approve & Edit" form, THE Dashboard SHALL POST to `/sla/manager-action/<case_id>` with `action=approve_edit` and the edited remarks text.
10. WHEN the server receives `action=approve_edit`, THE Dashboard SHALL set `manager_action_type` to `'approve_edit'`, `manager_review_remarks` to the manager's edited text, `manager_action_at` to the current UTC time, and `manager_sla_status` to `'approved_edited'`.
11. WHEN a Manager clicks "Reject" in the Review_Modal, THE Dashboard SHALL POST to `/sla/manager-action/<case_id>` with `action=reject`.
12. WHEN the server receives `action=reject`, THE Dashboard SHALL set `manager_action_type` to `'reject'`, `manager_action_at` to the current UTC time, and `manager_sla_status` to `'rejected'`.
13. WHEN the manager has completed any action on a case, THE Dashboard SHALL replace the "Review" button and manager SLA timer with a green "Disposed" badge in the Manager Action cell.
14. IF a Manager attempts to POST to `/sla/manager-action/<case_id>` for a case where `manager_sla_status` is not `'pending'`, THEN THE Dashboard SHALL return an error response and make no state change.

---

### Requirement 6: API Routes

**User Story:** As a developer, I want well-defined API routes for auditor and manager SLA actions, so that the front-end can submit actions reliably and the server can enforce access control.

#### Acceptance Criteria

1. THE Dashboard SHALL expose a route `POST /sla/action/<int:case_id>` that accepts the parameters `action` (one of `'no_action'`, `'appeal'`, `'reappeal'`) and, for appeal/reappeal, `remarks` (text).
2. THE Dashboard SHALL expose a route `POST /sla/manager-action/<int:case_id>` that accepts the parameters `action` (one of `'approve'`, `'approve_edit'`, `'reject'`) and, for `approve_edit`, `remarks` (text).
3. WHEN a request is made to `POST /sla/action/<int:case_id>` by a user whose role is not `'auditor'`, THE Dashboard SHALL return HTTP 403.
4. WHEN a request is made to `POST /sla/manager-action/<int:case_id>` by a user whose role is not `'manager'` or `'skip_manager'`, THE Dashboard SHALL return HTTP 403.
5. WHEN a request is made to `POST /sla/action/<int:case_id>` for a case that does not belong to the currently logged-in auditor, THE Dashboard SHALL return HTTP 403.
6. WHEN a request is made to either route with an invalid `action` value, THE Dashboard SHALL return HTTP 400.
7. WHEN a request is made to either route for a non-existent `case_id`, THE Dashboard SHALL return HTTP 404.
8. WHEN a valid action is processed successfully, THE Dashboard SHALL return HTTP 200 with a JSON body containing `{"status": "ok"}`.

---

### Requirement 7: Default Sort Order

**User Story:** As an Auditor or Manager, I want case tables to be sorted by audit date ascending by default, so that the oldest cases appear first and I can prioritise them.

#### Acceptance Criteria

1. THE Dashboard SHALL sort all case data tables by `audit_date` ascending as the default sort order.
2. THE Dashboard SHALL apply this default sort to both the auditor dashboard and the manager dashboard.
3. WHEN a user applies a different sort via the table header, THE Dashboard SHALL respect that sort for the current session view.

---

### Requirement 8: APScheduler — Auditor SLA Reminders

**User Story:** As an Auditor, I want to receive Slack DM reminders when my SLA deadline is approaching, so that I am alerted in time to take action before the window closes.

#### Acceptance Criteria

1. THE Scheduler SHALL run an auditor SLA reminder job every 30 minutes.
2. WHEN the job runs, THE Scheduler SHALL query all `RevertCase` rows where `sla_status == 'pending'` AND `sla_deadline` is in the future.
3. FOR each case found, WHEN the time remaining until `sla_deadline` is 6 hours or less AND `auditor_6h_notified == False`, THE Scheduler SHALL send a Slack DM to the auditor and set `auditor_6h_notified` to `True`.
4. FOR each case found, WHEN the time remaining until `sla_deadline` is 3 hours or less AND `auditor_3h_notified == False`, THE Scheduler SHALL send a Slack DM to the auditor and set `auditor_3h_notified` to `True`.
5. THE Scheduler SHALL group cases by auditor and send one consolidated Slack DM per auditor per reminder type, listing all affected AIDs in that message.
6. THE 6-hour reminder DM SHALL use the following template:
   ```
   ⚠️ SLA Reminder — 6 Hours Left
   Hi {alias}, you have {n} case(s) still pending review. Only 6 hours remain!
   [list of AIDs]
   🔗 {dashboard_url}
   ```
7. THE 3-hour reminder DM SHALL use the following template:
   ```
   🚨 SLA Warning — 3 Hours Left
   Hi {alias}, URGENT: {n} case(s) still pending. Only 3 hours remain!
   [list of AIDs]
   🔗 {dashboard_url}
   ```
8. THE Scheduler SHALL resolve the auditor's Slack user ID via `alias@amazon.com` email lookup using the existing `_get_user_id` helper in `slack_notify.py`.
9. IF the Slack user ID cannot be resolved for an auditor, THEN THE Scheduler SHALL log the failure and continue processing remaining auditors without raising an exception.
10. THE Scheduler SHALL set `auditor_6h_notified` and `auditor_3h_notified` flags only after a Slack DM is successfully sent, not before.

---

### Requirement 9: APScheduler — Manager SLA Reminders

**User Story:** As a Manager, I want to receive Slack DM reminders when my review SLA deadline is approaching, so that I can act on auditor appeals before my window closes.

#### Acceptance Criteria

1. THE Scheduler SHALL run a manager SLA reminder job every 30 minutes.
2. WHEN the job runs, THE Scheduler SHALL query all `RevertCase` rows where `manager_sla_status == 'pending'` AND `manager_sla_deadline` is in the future.
3. FOR each case found, WHEN the time remaining until `manager_sla_deadline` is 6 hours or less AND `manager_6h_notified == False`, THE Scheduler SHALL send a Slack DM to the manager and set `manager_6h_notified` to `True`.
4. FOR each case found, WHEN the time remaining until `manager_sla_deadline` is 3 hours or less AND `manager_3h_notified == False`, THE Scheduler SHALL send a Slack DM to the manager and set `manager_3h_notified` to `True`.
5. THE Scheduler SHALL group cases by manager and send one consolidated Slack DM per manager per reminder type, listing all affected AIDs and auditor names in that message.
6. THE manager 6-hour reminder DM SHALL use the following template:
   ```
   ⚠️ Manager SLA Reminder — 6 Hours Left
   Hi {alias}, {n} auditor review(s) are awaiting your action. Only 6 hours remain!
   [list of AIDs with auditor names]
   🔗 {dashboard_url}
   ```
7. THE manager 3-hour reminder DM SHALL use the following template:
   ```
   🚨 Manager SLA Warning — 3 Hours Left
   Hi {alias}, URGENT: {n} review(s) need your action. Only 3 hours remain!
   [list of AIDs with auditor names]
   🔗 {dashboard_url}
   ```
8. THE Scheduler SHALL resolve the manager's Slack user ID via `alias@amazon.com` email lookup using the existing `_get_user_id` helper in `slack_notify.py`.
9. IF the Slack user ID cannot be resolved for a manager, THEN THE Scheduler SHALL log the failure and continue processing remaining managers without raising an exception.
10. THE Scheduler SHALL set `manager_6h_notified` and `manager_3h_notified` flags only after a Slack DM is successfully sent, not before.

---

### Requirement 10: APScheduler — Manager Appeal Digest

**User Story:** As a Manager, I want to receive a periodic digest of all cases awaiting my review, so that I have a consolidated view of my pending workload every 6 hours.

#### Acceptance Criteria

1. THE Scheduler SHALL run a manager appeal digest job every 6 hours.
2. WHEN the job runs, THE Scheduler SHALL query all `RevertCase` rows where `sla_status` is `'appealed'` or `'reappealed'` AND `manager_sla_status == 'pending'` AND (`manager_digest_notified_at` is NULL OR `manager_digest_notified_at` is older than 6 hours from the current time).
3. THE Scheduler SHALL group the qualifying cases by manager and send one consolidated Slack DM per manager listing all cases awaiting review.
4. THE digest DM SHALL use the following template:
   ```
   📋 Cases Awaiting Your Review
   Hi {alias}, the following {n} case(s) have been submitted for your review:
   [table: AID | Auditor | Action Type | Submitted At]
   🔗 {dashboard_url}
   ```
5. AFTER successfully sending the digest DM to a manager, THE Scheduler SHALL set `manager_digest_notified_at` to the current UTC time for all cases included in that digest.
6. IF the Slack user ID cannot be resolved for a manager, THEN THE Scheduler SHALL log the failure and continue processing remaining managers without raising an exception.
7. THE Scheduler SHALL not send a digest to a manager if that manager has no cases matching the query criteria.

---

### Requirement 11: Data Retention

**User Story:** As a Manager, I want the system to retain at least 1 year of revert case records, so that I can review historical SLA performance and audit trails.

#### Acceptance Criteria

1. THE Dashboard SHALL retain all `RevertCase` records for a minimum of 1 year from the date of upload.
2. THE Dashboard SHALL NOT automatically delete any `RevertCase` records.
3. THE Dashboard SHALL support filtering of case tables by `audit_date`, `week`, and `month` to allow users to navigate large historical datasets.
4. THE Dashboard SHALL not impose a row-count limit that would prevent storing 1 year of records.

---

### Requirement 12: Case Visibility

**User Story:** As an Auditor or Manager, I want all cases to always be visible in the dashboard regardless of SLA status, so that I can review both pending and completed cases at any time.

#### Acceptance Criteria

1. THE Dashboard SHALL display all `RevertCase` rows belonging to the current user (or all rows for managers) regardless of `sla_status` value.
2. THE Dashboard SHALL NOT hide, filter out, or paginate away cases based on `sla_status`.
3. WHEN a case has `sla_status` of `'disposed'`, `'no_action'`, `'appealed'`, or `'reappealed'`, THE Dashboard SHALL still render that row in the data table with the appropriate "✅ Disposed" badge in the SLA Timer column.
