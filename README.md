# Change Request Risk Assessor

A small Python CLI that reads a change calendar export CSV and
scores each upcoming change from 0 to 100, riskiest first, so a
change review meeting can start with the work most likely to cause
an incident.

*Portfolio project by Jay Doshi, built to demonstrate IT support and
change management basics. The sample changes are made up, not from a
real workplace.*

## Why I built it

Change calendars usually sort by date, which hides the real
question: which of these changes can hurt us? An emergency fix with
no testing and no approver is a different risk from a standard patch
with a rollback plan, even when both land on the same day. This tool
turns the fields a change export already has into one score and a
plain list of what is missing, so the risky rows get discussed
first instead of discovered during the outage.

## How the score works

Points add up from four things, capped at 100:

- Change type: standard 5, normal 15, emergency 35
- Impact: low 5, medium 15, high 30
- Users affected: 2 points up to 49 users, then 6, 12, and 20 at
  50, 250, and 1000 users
- Missing controls: no rollback plan 20, no testing 15, no approver
  15, backup not verified on a medium or high impact change 10

Bands: under 30 is low, 30 to 54 moderate, 55 to 74 high, and 75
or more critical. A small standard change with every control in
place scores 12. An emergency change with no testing and no
approver lands in the critical band even at medium impact.

## What it also flags

- Duplicate change IDs, so nobody approves the wrong row
- Unknown change type, impact, or status values in the export
- Open changes whose planned start date already passed, so they get
  closed or rescheduled instead of sitting stale
- Missing title, service, planned start date, or a user count of 0
- Closed changes (implemented, completed, cancelled) are skipped
  and counted, not scored

## Tech

Python 3.10+ standard library only. No external dependencies.

## Usage

Input CSV columns: `change_id, title, service, change_type, impact,
users_affected, planned_start, status, rollback_plan, testing_done,
approver, backup_verified`, with dates in `YYYY-MM-DD` format and
yes or no for the control fields. Sample data is in
`data/sample_changes.csv`.

```bash
git clone https://github.com/jaydoshi2510/change-request-risk-assessor.git
cd change-request-risk-assessor
python3 change_risk.py data/sample_changes.csv --as-of 2026-12-30
```

Real output from the sample file:

```text
Change request risk check
=========================
As of    : 2026-12-30
Assessed : 7 open change(s), 1 closed skipped
Bands    : 2 critical, 1 high, 3 moderate, 1 low
Findings : 6 change(s) need attention

  [CRITICAL 95] CHG-1002 Upgrade ERP database (ERP)
      - no rollback plan on a high risk change
      - backup not verified before a medium or high impact change
  [CRITICAL 92] CHG-1003 Fix VPN gateway outage (VPN)
      - emergency change, confirm the expedited review happened
      - no testing recorded on a high risk change
      - no approver recorded
  [HIGH 72] CHG-1006 Move mailboxes to new server (Email)
      - no approver recorded
  [MODERATE 37] CHG-1005 Replace file share permissions (File shares)
      - no testing recorded
      - planned start was 10 day(s) ago but status is still 'scheduled', close it or reschedule it
  [MODERATE 36] CHG-1004 Update CRM workflow (CRM)
      - duplicate change_id in export, confirm which row is current
  [MODERATE 36] CHG-1004 Update CRM workflow copy (CRM)
      - duplicate change_id in export, confirm which row is current
  [LOW 12] CHG-1001 Patch print server (Printing)
```

The `--as-of` flag pins the check date so a report can be repeated
later and give the same answer. Without it, the tool uses today.

More options:

```bash
# Only the changes a review board must see
python3 change_risk.py data/sample_changes.csv --min-score 55

# JSON report for piping into other tools
python3 change_risk.py data/sample_changes.csv --json
```

Exit codes: 0 when no open change is high or critical, 1 when at
least one is, 2 for a missing or invalid file. That makes it easy
to run before a change window and fail a checklist when a risky
change is still missing its controls.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

23 tests cover the scoring tiers and band boundaries, each missing
control, duplicate IDs, overdue open changes, closed change
skipping, CSV loading with line level errors, the min score filter,
JSON output, and CLI exit codes.

## Project structure

```text
change_risk.py               # loader, scoring rules, report, CLI
data/sample_changes.csv      # made up sample change calendar
tests/test_change_risk.py    # unit and CLI tests
```

## What this demonstrates

Change management basics turned into code: why type, impact, blast
radius, and missing controls combine into risk, defensive parsing of
messy exports with clear line level errors, and a small CLI with
script friendly exit codes. Built as a portfolio project with
simulated data.

## Future improvements

- Change freeze window checks for holiday periods
- Conflict detection when two changes touch the same service on the
  same day
- Group summary by service owner for follow up lists

## License

MIT, see [LICENSE](LICENSE).
