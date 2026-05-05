# Requirements Document

## Introduction

This document describes the requirements for a large feature upgrade to the existing Flask-based RDR Dashboard application. The upgrade introduces a three-tier role system (Skip Manager, Manager, Auditor), a dynamic auditor-to-manager mapping derived from uploaded Excel files, an expanded data model with ~50 new columns on `RevertCase`, two new database tables (`AuditorManagerHistory` and `ColumnConfig`), role-specific column display rules, enhanced profile pages, skip-manager-specific UI features, and removal of the Resolution Types pie chart from the auditor dashboard.

The existing application already supports alias-based login, Excel upload/parsing, a manager dashboard, and an auditor dashboard. This upgrade builds on that foundation without replacing it.

---

## Glossary

- **Dashboard**: The Flask web application being upgraded (RDR Dashboard).
- **Skip_Manager**: A privileged role above Manager. Hardcoded aliases: `sowkatta`, `shobhb`. Can view all auditors and managers, add new Manager or Skip Manager aliases, and filter by manager.
- **Manager**: A role that can upload Excel files, view all auditor data, and manage column display configuration. Initial hardcoded list; can grow via Skip Manager action.
- **Auditor**: A role assigned to all users not in the Manager or Skip Manager lists. Sees only their own revert cases.
- **Role_Assigner**: The component of the Dashboard that checks a login alias against the hardcoded role lists and assigns the appropriate role on every login.
- **Excel_Parser**: The component of the Dashboard that reads uploaded `.xlsx` files, extracts column data, normalises dates, detects the `manager` column, and persists rows to the database.
- **AuditorManagerHistory**: A new database table that records every auditor-to-manager mapping change with a timestamp. No duplicate entries for the same (auditor, manager) pair on the same date.
- **ColumnConfig**: A new database table that records manager decisions about whether unknown/new columns discovered in an upload should be shown in the auditor dashboard.
- **RevertCase**: The existing database model representing one row from the Excel `Table Data` sheet. Extended with ~50 new columns in this upgrade.
- **Active_Upload**: The most recently activated Excel upload, whose data is used to populate all dashboards.
- **Manager_Column**: The `manager` column in the uploaded Excel file that maps each auditor row to a manager alias.
- **Default_Manager**: The alias `sowkatta`, used as the manager for all auditors when the uploaded Excel file contains no `Manager_Column`.
- **Column_Presence_Set**: The set of column names that were present in the most recently processed upload, used to decide which table columns to render.
- **Unknown_Column**: Any column found in an uploaded Excel file that is not in the known schema of `RevertCase`.

---

## Requirements

### Requirement 1: Role Assignment on Login

**User Story:** As a user logging into the Dashboard, I want my role to be automatically determined from my alias, so that I always see the correct view without manual role selection.

#### Acceptance Criteria

1. WHEN a user logs in, THE Role_Assigner SHALL check the user's alias against the hardcoded Skip Manager list (`sowkatta`, `shobhb`) and assign the `skip_manager` role if a match is found.
2. WHEN a user logs in and the alias is not in the Skip Manager list, THE Role_Assigner SHALL check the alias against the Manager list and assign the `manager` role if a match is found.
3. WHEN a user logs in and the alias is not in the Skip Manager list or the Manager list, THE Role_Assigner SHALL assign the `auditor` role.
4. THE Role_Assigner SHALL perform role assignment on every login, not only on first login.
5. THE Role_Assigner SHALL never downgrade a `skip_manager` or `manager` role to `auditor` as a result of login role assignment.
6. IF a user's stored role is `skip_manager` or `manager` and the alias is no longer in the hardcoded lists, THEN THE Role_Assigner SHALL retain the stored role unchanged.

---

### Requirement 2: Skip Manager Can Add New Manager or Skip Manager Aliases

**User Story:** As a Skip Manager, I want to add new aliases to the Manager or Skip Manager role lists, so that the team can grow without requiring a code deployment.

#### Acceptance Criteria

1. WHILE the current user has the `skip_manager` role, THE Dashboard SHALL display a button labelled "Add Manager / Skip Manager".
2. WHEN a Skip Manager submits a new alias via the add-alias form, THE Dashboard SHALL validate that the alias is a non-empty string of 3 or more characters.
3. WHEN a valid alias is submitted with role `manager`, THE Dashboard SHALL persist the alias with the `manager` role and include it in future login role checks.
4. WHEN a valid alias is submitted with role `skip_manager`, THE Dashboard SHALL persist the alias with the `skip_manager` role and include it in future login role checks.
5. IF the submitted alias already exists as a user with a role of `manager` or `skip_manager`, THEN THE Dashboard SHALL return an informational message and make no change.
6. WHEN a new alias is successfully added, THE Dashboard SHALL immediately apply the new role to any existing user profile with that alias.

---

### Requirement 3: Auditor-to-Manager Mapping from Excel Upload

**User Story:** As a Manager, I want the Dashboard to derive each auditor's manager from the uploaded Excel file, so that auditor-manager relationships stay current without manual entry.

#### Acceptance Criteria

1. WHEN an Excel file is uploaded and the file contains a `manager` column, THE Excel_Parser SHALL read the `manager` value from each row and store it as the `manager` field on the corresponding `RevertCase`.
2. WHEN an Excel file is uploaded and the file does not contain a `manager` column, THE Excel_Parser SHALL assign `sowkatta` as the `manager` value for every `RevertCase` row in that upload.
3. WHEN a future upload contains a `manager` column after a previous upload did not, THE Excel_Parser SHALL use the `manager` column values from the new upload and SHALL NOT fall back to `sowkatta` for rows that have a non-empty manager value.
4. THE Excel_Parser SHALL never use the `ops_acl` column as a fallback for the manager value.
5. WHEN an auditor's manager value in the new upload differs from the auditor's most recent manager value in `AuditorManagerHistory`, THE Excel_Parser SHALL insert a new row into `AuditorManagerHistory` recording the auditor alias, the new manager alias, and the upload date.
6. THE Excel_Parser SHALL not insert a duplicate row into `AuditorManagerHistory` if the auditor's manager has not changed since the last upload.

---

### Requirement 4: AuditorManagerHistory Table

**User Story:** As a Manager or Skip Manager, I want to see a full history of which manager each auditor has been assigned to over time, so that I can audit team changes.

#### Acceptance Criteria

1. THE Dashboard SHALL maintain an `AuditorManagerHistory` table with at minimum the columns: `id`, `auditor_login`, `manager_login`, `effective_date`, and `upload_id`.
2. WHEN a new `AuditorManagerHistory` row is inserted, THE Dashboard SHALL record the `effective_date` as the date of the upload that triggered the change.
3. THE Dashboard SHALL not insert duplicate rows where both `auditor_login` and `manager_login` are identical to the most recent existing row for that auditor.
4. THE Dashboard SHALL preserve all historical rows in `AuditorManagerHistory` and SHALL NOT delete them when a new upload is processed.

---

### Requirement 5: ColumnConfig Table

**User Story:** As a Manager, I want to decide whether newly discovered columns in an upload should appear in the auditor dashboard, so that auditors only see relevant data.

#### Acceptance Criteria

1. THE Dashboard SHALL maintain a `ColumnConfig` table with at minimum the columns: `id`, `column_name`, `show_in_auditor_dashboard`, and `decided_by`.
2. WHEN the Excel_Parser detects a column in the uploaded file that is not in the known `RevertCase` schema, THE Dashboard SHALL present the Manager with a prompt asking whether the column should be shown in the auditor dashboard (yes / no / ignore).
3. WHEN a Manager selects "yes" for an unknown column, THE Dashboard SHALL store `show_in_auditor_dashboard = True` in `ColumnConfig` for that column name.
4. WHEN a Manager selects "no" for an unknown column, THE Dashboard SHALL store `show_in_auditor_dashboard = False` in `ColumnConfig` for that column name.
5. IF a Manager provides no response for an unknown column prompt, THEN THE Dashboard SHALL default to `show_in_auditor_dashboard = False` and store that decision in `ColumnConfig`.
6. WHEN a column name already exists in `ColumnConfig`, THE Dashboard SHALL not prompt the Manager again for that column on subsequent uploads.

---

### Requirement 6: RevertCase Extended Columns

**User Story:** As a Manager or Auditor, I want all relevant audit data fields to be stored and displayed, so that I can review complete case information.

#### Acceptance Criteria

1. THE Dashboard SHALL add the following columns to the `RevertCase` model: `critical_score`, `disagreement_type`, `qc1_audit_date`, `qc2_audit_date`, `qc2_auditor_login`, `remarks`, `auditresolutionsource1p`, `auditresolutionsource3p`, `auditresolutionsource3`, `auditor_appeal_date`, `auditor_appeal_remarks`, `month`, `podcheck`, `qc1_podcheck`, `q_geofence`, `deviation`, `re_deviation`, `sacomment`, `level`, `source`, `zip_identifier`, `post_source`, `type`, `scope`, `version`, `confidence`, `tolerance`, `latitude`, `longitude`, `qc1_dhdecoded`, `pdldecoded`, `qc1_pdldecoded`, `dhtype`, `qc1_dhtype`, `auditor_suggested_dp`, `auditor_suggested_re`, `qc1_suggested_dp`, `qc1_suggested_re`, `qc2_queueid`, `a_appeal_timestamp`, `qcincorrectreason`, `qcincorrectsubreason`.
2. WHEN an Excel file is uploaded, THE Excel_Parser SHALL attempt to read each of the new columns listed in criterion 1 from the uploaded file and store the value in the corresponding `RevertCase` column.
3. IF a new column is absent from the uploaded Excel file, THEN THE Excel_Parser SHALL store `NULL` (or empty string) for that column on all rows in that upload.
4. THE Excel_Parser SHALL normalise the `audit_date` column to `YYYY-MM-DD` format by stripping any time component before storing.

---

### Requirement 7: Column Display Rules — Manager and Skip Manager View

**User Story:** As a Manager or Skip Manager, I want the data table to display a specific ordered set of columns, so that I can review all relevant case fields in a consistent layout.

#### Acceptance Criteria

1. WHEN a Manager or Skip Manager views the data table, THE Dashboard SHALL render columns in the following order (where present in the active upload): `manager`, `auditor_login`, `week`, `month`, `audit_date`, `auditor_appeal_date`, `auditor_appeal_judgement`, `auditor_appeal_remarks`, `ops_acl`, `address_id`, `tracking_id`, `criticality`, `critical_score`, `disagreement_type`, `qc1_audit_date`, `qc2_audit_date`, `qc2_auditor_login`, `qc2_judgement`, `qc2_reason`, `qc2_sub_reason`, `qc2_dp_lat`, `qc2_dp_long`, `qc2_re_lat`, `qc2_re_long`, `qc1_podcheck`, `qc2_pod`, `podcheck`, `auditor_dp_lat`, `auditor_dp_long`, `auditor_re_lat`, `auditor_re_long`, `aud_current_geofence`, `aud_updated_geofence`, `q_geofence`, `geofence_reduction_25m`, `geofence_creation_25m`, `remarks`, `auditresolution`, `auditresolutionsource1p`, `auditresolutionsource3p`, `auditresolutionsource3`, `source`, `deviation`, `re_deviation`, `sacomment`, `level`, `suggestedgeocodepredp`, `suggestedgeocodepre`, `zip_identifier`, `post_source`, `type`, `scope`, `version`, `confidence`, `tolerance`, `latitude`, `longitude`, `dhdecoded`, `qc1_dhdecoded`, `pdldecoded`, `qc1_pdldecoded`, `dhtype`, `qc1_dhtype`, `auditor_suggested_dp`, `auditor_suggested_re`, `qc1_suggested_dp`, `qc1_suggested_re`, `qc2_queueid`, `a_appeal_timestamp`, `qcincorrectreason`, `qcincorrectsubreason`.
2. THE Dashboard SHALL only render a column in the Manager/Skip Manager table if that column was present in the active upload's `Column_Presence_Set`.
3. THE Dashboard SHALL not render columns that are absent from the active upload, regardless of whether they exist in the `RevertCase` model.

---

### Requirement 8: Column Display Rules — Auditor View

**User Story:** As an Auditor, I want the data table to display a specific ordered set of columns relevant to my work, so that I can review my cases without seeing internal manager-only fields.

#### Acceptance Criteria

1. WHEN an Auditor views the data table, THE Dashboard SHALL render columns in the following order (where present in the active upload): `manager`, `auditor_login`, `week`, `month`, `audit_date`, `auditor_appeal_date`, `auditor_appeal_judgement`, `auditor_appeal_remarks`, `ops_acl`, `address_id`, `tracking_id`, `criticality`, `critical_score`, `disagreement_type`, `qc1_audit_date`, `qc2_audit_date`, `qc2_judgement`, `qc2_reason`, `qc2_sub_reason`, `auditor_dp_lat`, `auditor_dp_long`, `qc2_dp_lat`, `qc2_dp_long`, `auditor_re_lat`, `auditor_re_long`, `qc2_re_lat`, `qc2_re_long`, `qc1_podcheck`, `podcheck`, `qc2_pod`, `aud_current_geofence`, `aud_updated_geofence`, `q_geofence`, `geofence_reduction_25m`, `geofence_creation_25m`, `remarks`, `auditresolution`, `auditresolutionsource1p`, `auditresolutionsource3p`, `auditresolutionsource3`, `source`, `deviation`, `re_deviation`, `sacomment`, `suggestedgeocodepredp`, `suggestedgeocodepre`, `zip_identifier`, `tolerance`, `latitude`, `longitude`, `dhdecoded`, `qc1_dhdecoded`, `pdldecoded`, `qc1_pdldecoded`, `dhtype`, `qc1_dhtype`, `auditor_suggested_dp`, `auditor_suggested_re`, `qc1_suggested_dp`, `qc1_suggested_re`, `qc2_queueid`, `a_appeal_timestamp`, `qcincorrectreason`, `qcincorrectsubreason`.
2. THE Dashboard SHALL only render a column in the Auditor table if that column was present in the active upload's `Column_Presence_Set`.
3. WHERE a `ColumnConfig` entry exists for a column with `show_in_auditor_dashboard = True`, THE Dashboard SHALL include that column in the Auditor table if it was present in the active upload.
4. WHERE a `ColumnConfig` entry exists for a column with `show_in_auditor_dashboard = False`, THE Dashboard SHALL exclude that column from the Auditor table regardless of upload presence.

---

### Requirement 9: Auditor Profile Page — Manager Information

**User Story:** As an Auditor, I want my profile page to show my current manager and my full manager history, so that I can track how my team assignment has changed over time.

#### Acceptance Criteria

1. WHEN an Auditor views their profile page, THE Dashboard SHALL display the auditor's current manager alias derived from the most recent `AuditorManagerHistory` entry for that auditor.
2. WHEN an Auditor views their profile page, THE Dashboard SHALL display a chronological list of all past managers from `AuditorManagerHistory`, each with the effective start date.
3. THE Dashboard SHALL not display duplicate manager entries in the history list; if the same manager appears in consecutive entries, THE Dashboard SHALL merge them into a single entry showing the earliest start date.
4. IF no `AuditorManagerHistory` entries exist for the auditor, THEN THE Dashboard SHALL display `sowkatta` as the current manager.

---

### Requirement 10: Manager Profile Page — Auditor Lists

**User Story:** As a Manager, I want my profile page to show my current and past auditors with dates, so that I can track team membership over time.

#### Acceptance Criteria

1. WHEN a Manager views their profile page, THE Dashboard SHALL display a list of auditors currently assigned to that manager, derived from the most recent `AuditorManagerHistory` entry for each auditor.
2. WHEN a Manager views their profile page, THE Dashboard SHALL display a list of auditors who were previously assigned to that manager but have since moved to a different manager, along with the date they were assigned and the date they left.
3. THE Dashboard SHALL list all auditors under Skip Managers by default when no explicit manager assignment exists in `AuditorManagerHistory`.
4. THE Dashboard SHALL not display the same auditor in both the current and old auditor lists simultaneously.

---

### Requirement 11: Skip Manager Dashboard Features

**User Story:** As a Skip Manager, I want to filter the dashboard by a specific manager and search for any auditor or manager profile, so that I can quickly navigate large teams.

#### Acceptance Criteria

1. WHILE the current user has the `skip_manager` role, THE Dashboard SHALL display a manager filter dropdown that lists all known manager aliases.
2. WHEN a Skip Manager selects a manager from the filter dropdown, THE Dashboard SHALL restrict the displayed data table and KPIs to cases belonging to auditors under that manager.
3. WHILE the current user has the `skip_manager` role, THE Dashboard SHALL display a search input that accepts an alias string.
4. WHEN a Skip Manager types an alias into the search input and submits, THE Dashboard SHALL navigate to the profile page of the matching auditor or manager.
5. IF the searched alias does not match any known user, THEN THE Dashboard SHALL display a "no user found" message without navigating away.

---

### Requirement 12: Remove Resolution Types Pie Chart from Auditor Dashboard

**User Story:** As an Auditor, I want the dashboard to show only relevant charts, so that the page is not cluttered with charts that do not help me understand my performance.

#### Acceptance Criteria

1. THE Dashboard SHALL not render the "🔧 Resolution Types" pie chart (`ch-res` canvas element) on the Auditor dashboard page.
2. THE Dashboard SHALL preserve all other existing charts on the Auditor dashboard page (Revert Trend, Judgement Split, QC2 Reasons, Appeal Outcomes).

---

### Requirement 13: Upload Parser — Column Presence Tracking

**User Story:** As a Manager, I want the system to track which columns were present in each upload, so that the dashboard can dynamically show only the columns that exist in the data.

#### Acceptance Criteria

1. WHEN an Excel file is uploaded, THE Excel_Parser SHALL record the set of column names present in that file and associate it with the `Upload` record.
2. WHEN the Dashboard renders a data table, THE Dashboard SHALL query the `Column_Presence_Set` of the active upload and use it to determine which columns to display.
3. THE Excel_Parser SHALL store the `Column_Presence_Set` in a format that allows the Dashboard to perform an O(1) membership check per column name.
4. WHEN a new upload is activated, THE Dashboard SHALL use the `Column_Presence_Set` of the newly activated upload for all subsequent column display decisions.

---

### Requirement 14: Database Migration

**User Story:** As a developer deploying this upgrade, I want all new database tables and columns to be created via a migration script, so that the existing data is preserved and the schema is updated safely.

#### Acceptance Criteria

1. THE Dashboard SHALL provide a Flask-Migrate (Alembic) migration script that adds all new columns listed in Requirement 6 to the `RevertCase` table.
2. THE Dashboard SHALL provide a migration script that creates the `AuditorManagerHistory` table with the schema defined in Requirement 4.
3. THE Dashboard SHALL provide a migration script that creates the `ColumnConfig` table with the schema defined in Requirement 5.
4. WHEN the migration is applied to a database containing existing `RevertCase` rows, THE Dashboard SHALL preserve all existing rows and set new columns to `NULL`.
5. THE Dashboard SHALL add a `columns_present` column (or equivalent JSON field) to the `Upload` table to support Requirement 13.
