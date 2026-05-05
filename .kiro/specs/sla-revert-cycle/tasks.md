# Implementation Plan: SLA Revert Cycle

## Overview

This implementation adds a 48-hour shared SLA tracking system to the RDR Dashboard. Each unique revert case (identified by AID + AuditDate + AuditorLogin) gets a single 48-hour SLA window from upload time, shared by both the auditor and manager. The system tracks a two-phase lifecycle (Phase 1: Appeal, Phase 2: Re-Appeal), sends Slack notifications hierarchically, and maintains full audit history.

**Current Status: Largely implemented. Remaining work is fixes, polish, and pending items below.**

---

## Completed Tasks

- [x] 1. Alembic migrations 003–007 applied
  - 003: SLA fields on RevertCase (sla_deadline, sla_status, auditor/manager action fields, notification flags)
  - 004: Separate remark fields per cycle stage + cycle_stage column
  - 005: User org fields (job_level, org_manager, job_title, location)
  - 006: 48h SLA + manager_rejection_remarks field
  - 007: CaseLifecycle table, CaseVersionHistory table, upload_type on Upload

- [x] 2. RevertCase model updated with all SLA fields
  - sla_deadline, sla_status, auditor_action_at/type, auditor_submitted_remarks
  - auditor_appeal_submitted_remarks, auditor_reappeal_submitted_remarks
  - manager_sla_deadline, manager_sla_status, manager_action_at/type
  - manager_appeal_review_remarks, manager_reappeal_review_remarks
  - manager_review_remarks, manager_rejection_remarks
  - cycle_stage, auditor/manager 6h/3h notified flags, manager_digest_notified_at

- [x] 3. CaseLifecycle model implemented
  - One row per unique case (address_id + audit_date + auditor_login)
  - Tracks current_phase (phase1/phase2), final_judgement, is_closed
  - Phase 1 fields: upload_id, sla_deadline, auditor/manager action + remarks
  - Phase 2 fields: upload_id, sla_deadline, auditor/manager action + remarks
  - Links to current RevertCase row via revert_case_id

- [x] 4. CaseVersionHistory model implemented
  - Snapshot of changed fields on every RevertCase update
  - Fields: revert_case_id, upload_id, changed_by, changed_at, changed_fields (JSON), change_type

- [x] 5. SLA Blueprint (app/blueprints/sla.py)
  - POST /sla/action/<case_id>: auditor actions (no_action, appeal, reappeal)
  - POST /sla/manager-action/<case_id>: manager actions (approve, approve_edit, reject)
  - Phase-aware validation: phase1 blocks reappeal, phase2 blocks appeal
  - Updates CaseLifecycle on every action
  - Final judgement values: Not Appealed, Appeal SLA Breached, Appeal Rejected, Appeal Approved, Appeal Approved & Edited, Not Re-Appealed, Re-Appeal SLA Breached, Re-Appeal Rejected, Re-Appeal Approved, Re-Appeal Approved & Edited
  - Manager rejection remarks stored in manager_rejection_remarks field
  - Notifies auditor via Slack when manager acts (approve/reject/edit)
  - SLA breach processing: _process_sla_breaches() + _send_breach_notifications()

- [x] 6. Upload parser updated (app/blueprints/upload.py)
  - SLA deadline = upload_time + 48h (not 24h)
  - Upsert logic: same AID+AuditDate+Auditor updates existing row
  - CaseVersionHistory snapshot created on field changes
  - Phase detection: appeal fields populated = Phase 2
  - Upload type selector: Phase 1 / Phase 2 / Mix
  - Phase mismatch detection (>10% mismatch → confirmation page)
  - Duplicate counting, missing key row detection, closed case skipping
  - Flash message includes all warning counts

- [x] 7. APScheduler jobs (app/sla_scheduler.py)
  - Auditor SLA reminders: every 30 min, 6h and 3h thresholds, number breakup only
  - Manager SLA reminders: every 30 min, both pending auditor + pending manager review cases
  - Manager digest: every 6h, status report format
  - SLA breach check: every 15 min, auto-closes expired cases
  - All jobs use build_auditor_reminder / build_manager_reminder from slack_notify.py

- [x] 8. Slack notifications (app/slack_notify.py)
  - On upload: DM to each auditor (new cases only, 48h SLA, breakdown by week/month/date, status report, accountability notice)
  - On upload: Hierarchical DM to managers (direct report breakdown, status report)
  - On manager action: DM to auditor (Approved/Rejected/Modified + remarks)
  - SLA breach alert: DM to auditor + managers hierarchically (Name, AID, Phase)
  - Status report: number breakup only (no AIDs)
  - Accountability notice in all auditor reminders

- [x] 9. Dashboard UI
  - SLA Timer column: live countdown HH:MM → HH:MM:SS at ≤3h, orange ≤6h, red ≤3h
  - Timer shows "🔔 HH:MM (Mgr)" when auditor has appealed (manager needs to act)
  - Timer shows "🔴 SLA Breached" for breached cases
  - Timer shows "✅ No Action" for voluntary no-action
  - Take Action column: phase-aware (Phase 1 shows Appeal/No Appeal, Phase 2 shows Re-Appeal/No Re-Appeal)
  - Manager Action column: Review button + manager SLA timer, Reviewed/Closed badges
  - Auditor Action column: 📣 Appealed / 🔄 Re-Appealed / ✅ No Appeal / 🔴 SLA Breached / ⏳ Pending
  - Manager Decision column: ✅ Approved / ✏️ Modified / ❌ Rejected / 🔔 Awaiting Review
  - Phase column: Phase 1 — Appeal / Phase 2 — Re-Appeal
  - Appeal Remarks, Re-Appeal Remarks, Mgr Appeal Remarks, Mgr Re-Appeal Remarks columns
  - SLA Status Tabs: All / Pending / Needs Review / Appealed / Re-Appealed / No Appeal / Rejected / Modified / SLA Breached
  - Fixed-width timer cells to prevent table shaking

- [x] 10. Review Modal (manager)
  - Shows case details (OPS ACL, Address ID, Tracking ID, Criticality, QC2 Judgement, Disagreement Type, QC2 Sub Reason)
  - Shows auditor remarks (read-only)
  - Approve button: captures auditor remarks as manager review
  - Approve & Edit button: editable textarea pre-filled with auditor remarks
  - Reject button: two-step (click Reject → rejection remarks textarea appears → Confirm Reject)
  - Rejection remarks stored separately in manager_rejection_remarks

- [x] 11. Take Action Modal (auditor + manager on behalf)
  - Phase-aware: shows only relevant action buttons per phase
  - Shows case details and previously submitted remarks
  - Remarks required for Appeal/Re-Appeal, not for No Action
  - Both auditors and managers can use (managers act on behalf)

- [x] 12. CaseLifecycle back-fill
  - 756 lifecycle rows created for all existing RevertCases
  - Phase determined from cycle_stage
  - Action data copied from RevertCase fields

- [x] 13. Duplicate cleanup
  - 1,433 duplicate rows removed (same AID+AuditDate+Auditor)
  - 756 unique cases remain

- [x] 14. Layout restructure
  - Order: SLA Tabs → Filter bar → KPIs/Charts → Data table
  - Stats clearly reflect the filters applied above
  - _filters_and_table.html supports show_filter_only and show_table_only modes

---

## Pending / In Progress Tasks

- [ ] P1. Fix manager.html table-only include
  - The `{% set show_table_only = true %}{% include %}` needs to be placed after the leaderboard section ends
  - Currently the leaderboard `{% endfor %}` and `{% endif %}` need the table include added after them

- [ ] P2. Confirm phase mismatch confirmation page route registered
  - Verify `/upload/confirm-phase` GET/POST routes work end-to-end
  - Test proceed vs abort flow

- [ ] P3. SLA breach Slack notification testing
  - Verify _send_breach_notifications() fires correctly from _process_sla_breaches()
  - Test hierarchical manager notification (L4 → L5 → L6)

- [ ] P4. Manager decision → Auditor Slack DM testing
  - Verify notify_auditor_of_manager_decision() fires from manager_action route
  - Test all three action types (approve, approve_edit, reject)

- [ ] P5. Phase 2 SLA deadline reset
  - When a Phase 2 case is uploaded, sla_deadline should be overwritten with second_upload_time + 48h
  - Currently the upsert updates fields but may not reset sla_deadline for phase2 cases

- [ ] P6. Upload warning message update
  - The upload page still shows old "replaces active dataset" warning
  - Should now say "New cases added, existing cases updated, duplicates skipped"

- [ ] P7. Final judgement display in dashboard
  - CaseLifecycle.final_judgement should be visible in the data table
  - Add "Final Judgement" column to both MANAGER_TABLE_COLS and AUDITOR_TABLE_COLS

- [ ] P8. Version history UI
  - Add a "Version History" tab or section in the case detail modal
  - Query CaseVersionHistory by revert_case_id and display field changes with timestamps

- [ ] P9. Git push latest changes
  - Several recent fixes (timer, phase column, lifecycle backfill, duplicate cleanup) not yet pushed

---

## Architecture Notes

### Two-Phase Lifecycle
- **Phase 1**: Case first appears in upload → 48h SLA → Auditor: Appeal or No-Appeal → Manager: Approve/Edit/Reject
- **Phase 2**: Same AID+AuditDate+Auditor appears in a NEW upload with appeal fields populated → Fresh 48h SLA → Auditor: Re-Appeal or No-Re-Appeal → Manager: Approve/Edit/Reject
- Cases with Final Judgement of `Not Appealed`, `Appeal Rejected`, `Appeal SLA Breached` NEVER enter Phase 2
- Only `Appeal Approved` and `Appeal Approved & Edited` are eligible for Phase 2

### Unique Case Identity
- `address_id + audit_date + auditor_login` = unique case key
- Same combination in new upload = upsert (update fields, create version snapshot)
- CaseLifecycle has a UNIQUE constraint on this triple

### SLA Rules
- Single 48h window from upload time (not separate auditor/manager windows)
- Manager uses the same sla_deadline as the auditor
- At 6h remaining: orange timer + Slack reminder to both auditor (if pending) and manager (if appeal pending review)
- At 3h remaining: red timer + HH:MM:SS + Slack warning to both
- At 0h: auto-closed by breach checker, Slack breach alert sent hierarchically

### Final Judgement Values
| Value | Trigger |
|---|---|
| Not Appealed | Auditor chose No Appeal in Phase 1 |
| Appeal SLA Breached | 48h expired in Phase 1 |
| Appeal Rejected | Manager rejected in Phase 1 |
| Appeal Approved | Manager approved in Phase 1 (eligible for Phase 2) |
| Appeal Approved & Edited | Manager approved+edited in Phase 1 (eligible for Phase 2) |
| Not Re-Appealed | Auditor chose No Re-Appeal in Phase 2 |
| Re-Appeal SLA Breached | 48h expired in Phase 2 |
| Re-Appeal Rejected | Manager rejected in Phase 2 |
| Re-Appeal Approved | Manager approved in Phase 2 |
| Re-Appeal Approved & Edited | Manager approved+edited in Phase 2 |
