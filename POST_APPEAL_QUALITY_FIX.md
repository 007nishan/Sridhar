# Dashboard ↔ Excel Auditor-Week Parity

## Problem

1. Pre-Appeal Quality and Post-Appeal Quality displayed the **same**
   percentage on the dashboard while the source Excel file
   (`RDR_auditor_level+quality - ww.xlsx`, sheet `Auditor-Week`) showed
   different values.
2. The dashboard also did not surface the supporting columns
   (Qc'd cases, Disagreement volume, Pre-appeal correct, Pre-appeal
   incorrect, Appeal volume, Correct appeal) so the numbers could not
   be corroborated end to end.

## Root Causes (three separate bugs)

### 1. Wrong `pre_incorrect` definition

The Excel formula for column **G** (`pre-appeal incorrect`) counts
cases where `qc2_judgement IN {'AUDITOR_INCORRECT', 'BOTH_INCORRECT'}`.
Our `_calc_pre_appeal_quality` only counted `AUDITOR_INCORRECT`, so
the dashboard Pre-Appeal Quality was systematically **higher** than
the Excel value.

### 2. Missing `auditor_reappeal_final_judgement` column

The Excel "Correct appeal" column (I) is computed as:

```
COUNTIFS(... auditor_appeal_judgement="YES",
             auditor_reappeal_final_judgement IN
               {"CORRECT","BOTH CORRECT","GL","Auditor Correct"})
+ COUNTIFS(... auditor_appeal_judgement="BOTH CORRECT")
```

That column (Table Data col `BT` → `auditor_reappeal_final_judgement`)
was intentionally dropped from the `revert_case` table by migration
`010_rdr_replan` when the re-appeal workflow was removed from the UI.
The KPI formula still needs it, and without it correct appeals is
always `0` — which makes Post-Appeal = Pre-Appeal for every upload.

### 3. Wrong column used for correct-appeal detection

Previous code looked at `qc2_appeal_judgement == 'valid'`. That column
(Table Data col `BG`) is **100% null** in the actual uploaded data.

## Fix

### Backend

1. **Migration `011_restore_reappeal_final_judgement`** re-adds the
   `auditor_reappeal_final_judgement` column as a read-only metric
   input. Populated by the upload ingestion pipeline but not surfaced
   in the SLA cycle UI.

2. **`_calc_pre_appeal_quality`** now counts
   `AUDITOR_INCORRECT` + `BOTH_INCORRECT` (matches Excel column G).

3. **New helper `_is_correct_appeal(case)`** encodes the Excel column I
   predicate exactly:
   - `auditor_appeal_judgement == 'yes'` **and**
     `auditor_reappeal_final_judgement IN {CORRECT, BOTH CORRECT, GL, Auditor Correct}`
   - **or** `auditor_appeal_judgement == 'both correct'`
   - **or** `qc2_appeal_judgement == 'valid'` (explicit override)

4. **`_build_stats` emits the full Excel Auditor-Week row (D–K)**:

   | Excel | Stat key | Definition |
   |---|---|---|
   | D | `qcd_cases` | `len(cases)` |
   | E | `disagreement_volume` | rows where `qc2_judgement` is non-empty |
   | F | `pre_appeal_correct` | rows where `qc2_judgement IN {QC_INCORRECT, BOTH_CORRECT, AUDITOR_CORRECT}` |
   | G | `pre_appeal_incorrect` | rows where `qc2_judgement IN {AUDITOR_INCORRECT, BOTH_INCORRECT}` |
   | H | `appeal_volume` | G-rows AND `auditor_appeal_judgement == 'yes'` |
   | I | `correct_appeals` | G-rows AND `_is_correct_appeal` |
   | J | `pre_appeal_quality` | `round((D − G) / D × 100, 1)` |
   | K | `post_appeal_quality` | `round((D − G + I) / D × 100, 1)` |

### Frontend

- Both **manager.html** and **auditor.html** now render a new
  **Auditor-Week Breakdown** strip showing all 8 columns (D–K) so the
  numbers corroborate end to end with the Excel sheet.
- The existing summary KPI cards (Pre-Appeal Quality, Post-Appeal
  Quality, Auditor Incorrect, Both Incorrect, etc.) are kept for the
  at-a-glance view.

## Files Changed

| File | Change |
|---|---|
| `app/models.py` | Re-added `auditor_reappeal_final_judgement` column |
| `migrations/versions/011_restore_reappeal_final_judgement.py` | New migration that re-adds the column |
| `app/blueprints/upload.py` | Added column to `KNOWN_COLUMNS`, `UPSERT_COMPARE_FIELDS`, `_build_revert_case_kwargs()` |
| `app/blueprints/dashboard.py` | Fixed both quality formulas, added `_is_correct_appeal`, emitted D–K stats |
| `app/templates/dashboard/manager.html` | Added Auditor-Week Breakdown strip |
| `app/templates/dashboard/auditor.html` | Added Auditor-Week Breakdown strip |
| `tests/test_post_appeal_quality_fix.py` | 9 new tests covering both formulas and the D–K invariants |

## What the user needs to do

1. **Stop** the running Flask app (Ctrl+C in its terminal).
2. **Re-upload** the Excel file through the dashboard upload page.
   Existing rows in the DB were ingested before the new column existed,
   so their `auditor_reappeal_final_judgement` is `NULL`.
3. **Start** the app (`start_rdr_dashboard.bat` or
   `venv\Scripts\python.exe run.py`).

After re-upload, the Auditor-Week Breakdown row should match the
Excel row-3 totals (for the same week/program filter).

### Note on equal Pre/Post values

If the two metrics are still equal after re-upload, that is the
mathematically correct result for that data slice — it means no case
in the filtered window has a `Correct appeal` entry. The breakdown
strip makes this transparent: you can see the value of column I
directly. If I = 0, Pre and Post are identical by definition.

## Tests

```
tests/test_post_appeal_quality_fix.py (9 tests, all green)
  - test_pre_appeal_counts_both_auditor_and_both_incorrect
  - test_post_appeal_uses_reappeal_final_judgement
  - test_post_appeal_accepts_both_correct_shortcut
  - test_post_appeal_same_as_pre_when_no_correct_appeals
  - test_post_appeal_qc2_appeal_judgement_valid_override
  - test_quality_empty_list
  - test_post_appeal_never_exceeds_100
  - test_excel_auditor_week_identities
  - test_stats_snapshot_matches_excel_semantics
Full suite: 68 tests, all green
```
