# Implementation Plan: SLA Revert Cycle

## Overview

This implementation adds a 24-hour SLA tracking system to the RDR Dashboard. Each revert case gets an auditor SLA deadline (upload time + 24h). When an auditor submits an appeal, a manager SLA deadline is set (action time + 24h). The feature includes live countdown timers in the UI, inline action modals, API routes for state transitions, and three APScheduler background jobs that send Slack DM reminders at 6h and 3h thresholds plus a 6-hourly manager digest.

## Tasks

- [x] 1. Create Alembic migration for SLA fields
  - Create migration file `migrations/versions/003_sla_revert_cycle_fields.py`
  - Add all 16 SLA fields to `revert_case` table using `batch_alter_table` (SQLite requirement)
  - Include SQL UPDATE to back-fill `sla_deadline` and `sla_status` for existing rows
  - _Requirements: 1.1, 1.2, 1.3, 1.4_

- [ ]* 1.1 Write property test for SLA deadline calculation
  - **Property 1: SLA deadline is always upload time + 24 hours**
  - **Validates: Requirements 1.2, 1.4**

- [x] 2. Update RevertCase model with SLA fields
  - Add 16 new columns to `app/models.py` RevertCase class
  - Add default values for `sla_status='pending'` and boolean notification flags
  - _Requirements: 1.1, 1.5, 1.6, 1.7, 1.8_

- [ ]* 2.1 Write property tests for enum constraints
  - **Property 2: Enum constraints on sla_status**
  - **Property 3: Enum constraints on manager_sla_status, auditor_action_type, manager_action_type**
  - **Validates: Requirements 1.5, 1.6, 1.7, 1.8**

- [x] 3. Set SLA deadline at insert time in upload.py
  - Modify `_stream_parse_and_insert` to compute `sla_deadline = upload.uploaded_at + timedelta(hours=24)` for each RevertCase
  - Set `sla_status='pending'` on every new row
  - _Requirements: 1.2, 1.4_

- [x] 4. Create SLA Blueprint with action routes
  - [x] 4.1 Create `app/blueprints/sla.py` with Flask Blueprint
    - Implement `POST /sla/action/<int:case_id>` for auditor actions
    - Implement `POST /sla/manager-action/<int:case_id>` for manager actions
    - Add role-based access control decorators
    - Add row-level security check for auditor route
    - _Requirements: 6.1, 6.2, 6.3, 6.4, 6.5_

  - [x] 4.2 Implement auditor action state transitions
    - Handle `action=no_action`: set `sla_status='no_action'`, `auditor_action_at`, `auditor_action_type`
    - Handle `action=appeal`: set 6 fields including `manager_sla_deadline` and `manager_sla_status='pending'`
    - Handle `action=reappeal`: set 6 fields including `manager_sla_deadline` and `manager_sla_status='pending'`
    - Add idempotency guard: reject if `sla_status != 'pending'`
    - _Requirements: 3.5, 3.10, 3.11, 3.13_

  - [x] 4.3 Implement manager action state transitions
    - Handle `action=approve`: set `manager_action_type`, copy remarks, set `manager_sla_status='approved'`
    - Handle `action=approve_edit`: set `manager_action_type`, use edited remarks, set `manager_sla_status='approved_edited'`
    - Handle `action=reject`: set `manager_action_type='reject'`, set `manager_sla_status='rejected'`
    - Add idempotency guard: reject if `manager_sla_status != 'pending'`
    - _Requirements: 5.7, 5.10, 5.12, 5.14_

  - [x] 4.4 Add error handling and HTTP status codes
    - Return 404 for non-existent case_id
    - Return 403 for wrong role or wrong case owner
    - Return 400 for invalid action value
    - Return 409 for already-actioned cases
    - Return 200 with `{"status":"ok"}` on success
    - _Requirements: 6.6, 6.7, 6.8_

- [ ]* 4.5 Write property tests for auditor action transitions
  - **Property 6: Auditor no_action state transition**
  - **Property 7: Auditor appeal state transition sets all 6 fields**
  - **Property 8: Auditor reappeal state transition sets all 6 fields**
  - **Property 9: Non-pending auditor action is idempotent guard**
  - **Validates: Requirements 3.5, 3.10, 3.11, 3.13**

- [ ]* 4.6 Write property tests for manager action transitions
  - **Property 10: Manager approve state transition**
  - **Property 11: Manager approve_edit and reject state transitions**
  - **Property 12: Non-pending manager action is idempotent guard**
  - **Validates: Requirements 5.7, 5.10, 5.12, 5.14**

- [ ]* 4.7 Write property tests for access control
  - **Property 13: Role-based access control on SLA routes**
  - **Property 14: Row-level security on auditor action route**
  - **Property 15: Invalid action value returns HTTP 400**
  - **Validates: Requirements 6.3, 6.4, 6.5, 6.6**

- [x] 5. Register SLA Blueprint in app/__init__.py
  - Import and register `sla.bp` at `/sla` prefix
  - _Requirements: 6.1, 6.2_

- [x] 6. Update dashboard.py with default sort and column injection
  - Modify `_get_active_cases()` to add `.order_by(RevertCase.audit_date.asc())`
  - _Requirements: 7.1, 7.2_

- [ ]* 6.1 Write property test for default sort order
  - **Property 16: Default sort is audit_date ascending**
  - **Validates: Requirements 7.1, 7.2**

- [ ] 7. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 8. Add SLA Timer column to auditor dashboard template
  - [x] 8.1 Prepend "SLA Timer" `<th>` in `app/templates/dashboard/auditor.html`
    - Add column header before `visible_cols` loop
    - _Requirements: 2.1_

  - [x] 8.2 Prepend SLA Timer `<td>` in each table row
    - Add `data-sla-deadline` and `data-sla-status` attributes
    - Render initial timer value server-side
    - _Requirements: 2.2, 2.9_

  - [x] 8.3 Add client-side countdown timer JavaScript
    - Implement `setInterval` loop that updates all timers every second
    - Apply colour classes: orange (≤6h), red (≤3h with seconds)
    - Show "✅ Disposed" for non-pending cases
    - Show "⏰ SLA Breached" for expired pending cases
    - _Requirements: 2.3, 2.4, 2.5, 2.6, 2.7, 2.8_

- [ ]* 8.4 Write property tests for SLA timer display logic
  - **Property 4: SLA timer colour thresholds**
  - **Property 5: sla_deadline embedded as data attribute for every row**
  - **Validates: Requirements 2.3, 2.4, 2.5, 2.9**

- [x] 9. Add Take Action column to auditor dashboard template
  - [x] 9.1 Prepend "Take Action" `<th>` in auditor.html
    - Add column header after SLA Timer
    - _Requirements: 3.1_

  - [x] 9.2 Prepend Take Action `<td>` in each table row
    - Render "Take Action" button for pending cases
    - Render "Disposed" badge for non-pending cases
    - _Requirements: 3.2, 3.12_

  - [x] 9.3 Add inline Action Popup HTML
    - Create popup div with three options: Appeal, Re-Appeal, No Appeal / Re-Appeal
    - Add JavaScript to show/hide popup on button click
    - _Requirements: 3.3_

  - [x] 9.4 Add Action Modal HTML and JavaScript
    - Create modal with case field display and remarks textarea
    - Add submit handlers for appeal and reappeal actions
    - POST to `/sla/action/<case_id>` with action and remarks
    - _Requirements: 3.6, 3.7, 3.8, 3.9_

- [x] 10. Add Auditor SLA Timer and Manager Action columns to manager dashboard template
  - [x] 10.1 Prepend "Auditor SLA Timer" `<th>` in `app/templates/dashboard/manager.html`
    - Reuse same timer logic as auditor dashboard
    - _Requirements: 4.1, 4.2, 4.3_

  - [x] 10.2 Prepend "Manager Action" `<th>` in manager.html
    - Add column header after Auditor SLA Timer
    - _Requirements: 5.1_

  - [x] 10.3 Add Manager Action `<td>` logic in each table row
    - Render empty cell for pending auditor cases
    - Render "Review" button + manager SLA timer for manager-pending cases
    - Render "Disposed" badge for completed manager actions
    - _Requirements: 5.2, 5.3, 5.4, 5.13_

  - [x] 10.4 Add Review Modal HTML and JavaScript
    - Create modal with case fields, auditor remarks (read-only), and three action buttons
    - Add "Approve & Edit" textarea that pre-fills with auditor remarks
    - POST to `/sla/manager-action/<case_id>` with action and optional remarks
    - _Requirements: 5.5, 5.6, 5.8, 5.9, 5.11_

- [ ] 11. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 12. Create scheduler module app/sla_scheduler.py
  - [x] 12.1 Implement auditor reminder job function
    - Query pending cases with `sla_deadline > now`
    - Group by auditor
    - Check 6h and 3h thresholds
    - Send consolidated Slack DM per auditor
    - Set `auditor_6h_notified` and `auditor_3h_notified` flags only after successful send
    - _Requirements: 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 8.7, 8.8, 8.9, 8.10_

  - [x] 12.2 Implement manager reminder job function
    - Query manager-pending cases with `manager_sla_deadline > now`
    - Group by manager
    - Check 6h and 3h thresholds
    - Send consolidated Slack DM per manager
    - Set `manager_6h_notified` and `manager_3h_notified` flags only after successful send
    - _Requirements: 9.1, 9.2, 9.3, 9.4, 9.5, 9.6, 9.7, 9.8, 9.9, 9.10_

  - [x] 12.3 Implement manager digest job function
    - Query cases with `sla_status IN ('appealed','reappealed')` AND `manager_sla_status='pending'`
    - Filter by `manager_digest_notified_at IS NULL OR < now - 6h`
    - Group by manager
    - Send consolidated digest DM with table format
    - Set `manager_digest_notified_at` after successful send
    - _Requirements: 10.1, 10.2, 10.3, 10.4, 10.5, 10.6, 10.7_

  - [x] 12.4 Add error handling for all scheduler jobs
    - Catch Slack client failures gracefully
    - Log failures without crashing scheduler
    - Use try/except with db.session.rollback() on DB errors
    - _Requirements: 8.9, 9.9, 10.6_

- [ ]* 12.5 Write property tests for scheduler job queries
  - **Property 17: Auditor reminder query returns only pending + future cases**
  - **Property 20: Manager reminder query returns only manager-pending + future cases**
  - **Property 23: Digest query respects 6h re-notification window**
  - **Validates: Requirements 8.2, 9.2, 10.2**

- [ ]* 12.6 Write property tests for notification flags
  - **Property 18: Auditor 6h notification flag set only on successful DM**
  - **Property 21: Manager notification flags set only on successful DM**
  - **Property 24: Digest sets manager_digest_notified_at after successful send**
  - **Validates: Requirements 8.10, 9.10, 10.5**

- [ ]* 12.7 Write property tests for grouped notifications
  - **Property 19: Auditor reminders are grouped — one DM per auditor**
  - **Property 22: Manager reminders are grouped — one DM per manager**
  - **Validates: Requirements 8.5, 9.5**

- [x] 13. Integrate APScheduler in app/__init__.py
  - Import `BackgroundScheduler` from `apscheduler.schedulers.background`
  - Create `_start_scheduler(app)` function
  - Add three jobs: auditor reminders (every 30 min), manager reminders (every 30 min), manager digest (every 6h)
  - Call `_start_scheduler(app)` at end of `create_app()` after all blueprints registered
  - _Requirements: 8.1, 9.1, 10.1_

- [x] 14. Run migration and verify back-fill
  - Run `flask db upgrade` to apply migration 003
  - Verify existing rows have `sla_deadline` and `sla_status='pending'` set
  - _Requirements: 1.3, 1.4_

- [ ]* 14.1 Write integration test for migration back-fill
  - Create test DB with existing rows from migration 002
  - Apply migration 003
  - Verify all rows have correct `sla_deadline` and `sla_status`
  - _Requirements: 1.3, 1.4_

- [x] 15. Add APScheduler to requirements.txt
  - Add `APScheduler==3.10.4` to requirements.txt
  - _Requirements: 8.1, 9.1, 10.1_

- [ ]* 15.1 Write property test for case visibility
  - **Property 25: All cases visible regardless of sla_status**
  - **Validates: Requirements 12.1, 12.2**

- [ ] 16. Final checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for faster MVP
- Each task references specific requirements for traceability
- Checkpoints ensure incremental validation
- Property tests validate universal correctness properties from the design document
- Unit tests validate specific examples and edge cases
- The feature is entirely contained within the existing Flask/SQLite monolith
- No new external services are introduced beyond APScheduler
- All Slack interactions reuse existing `_get_user_id` and `_open_dm` helpers from `slack_notify.py`
