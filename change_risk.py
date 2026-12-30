"""Change request risk assessor.

Reads a change calendar export CSV and scores each upcoming change
from 0 to 100 using its type, impact, number of users affected, and
the controls that are missing, such as a rollback plan, testing, an
approver, or a verified backup. High scoring changes are listed
first so a change review can start with the riskiest work.

Portfolio project by Jay Doshi. Sample data is made up.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path

REQUIRED_COLUMNS = [
    "change_id", "title", "service", "change_type", "impact",
    "users_affected", "planned_start", "status", "rollback_plan",
    "testing_done", "approver", "backup_verified",
]
TYPE_POINTS = {"standard": 5, "normal": 15, "emergency": 35}
IMPACT_POINTS = {"low": 5, "medium": 15, "high": 30}
OPEN_STATUSES = {"draft", "scheduled", "approved"}
CLOSED_STATUSES = {"implemented", "completed", "cancelled", "closed"}


@dataclass
class Change:
    change_id: str
    title: str
    service: str
    change_type: str
    impact: str
    users_affected: int
    planned_start: date | None
    status: str
    rollback_plan: bool
    testing_done: bool
    approver: str
    backup_verified: bool


@dataclass
class Assessment:
    change_id: str
    title: str
    service: str
    score: int
    band: str  # low, moderate, high, or critical
    findings: list[str] = field(default_factory=list)


def _is_yes(value: str) -> bool:
    return value.strip().lower() in {"yes", "true", "1", "y"}


def _parse_users(value: str, line: int) -> int:
    value = value.strip().replace(",", "")
    if not value:
        raise ValueError(f"line {line}: users_affected is empty")
    try:
        return int(value)
    except ValueError:
        raise ValueError(
            f"line {line}: users_affected '{value}' is not a whole number"
        ) from None


def _parse_date(value: str, line: int) -> date | None:
    value = value.strip()
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValueError(
            f"line {line}: planned_start '{value}' is not a YYYY-MM-DD date"
        ) from None


def load_changes(path: str | Path) -> list[Change]:
    with open(path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        if reader.fieldnames is None:
            raise ValueError("file has no header row")
        missing = [c for c in REQUIRED_COLUMNS if c not in reader.fieldnames]
        if missing:
            raise ValueError(f"missing column(s): {', '.join(missing)}")
        changes = []
        for line, row in enumerate(reader, start=2):
            change_id = (row["change_id"] or "").strip()
            if not change_id:
                raise ValueError(f"line {line}: change_id is empty")
            changes.append(Change(
                change_id=change_id,
                title=(row["title"] or "").strip(),
                service=(row["service"] or "").strip(),
                change_type=(row["change_type"] or "").strip().lower(),
                impact=(row["impact"] or "").strip().lower(),
                users_affected=_parse_users(row["users_affected"] or "", line),
                planned_start=_parse_date(row["planned_start"] or "", line),
                status=(row["status"] or "").strip().lower(),
                rollback_plan=_is_yes(row["rollback_plan"] or ""),
                testing_done=_is_yes(row["testing_done"] or ""),
                approver=(row["approver"] or "").strip(),
                backup_verified=_is_yes(row["backup_verified"] or ""),
            ))
    return changes


def users_points(users: int) -> int:
    if users >= 1000:
        return 20
    if users >= 250:
        return 12
    if users >= 50:
        return 6
    if users > 0:
        return 2
    return 0


def band_for(score: int) -> str:
    if score >= 75:
        return "critical"
    if score >= 55:
        return "high"
    if score >= 30:
        return "moderate"
    return "low"


def assess_change(change: Change, as_of: date,
                  duplicate: bool = False) -> Assessment:
    findings: list[str] = []
    score = 0

    if duplicate:
        findings.append("duplicate change_id in export, confirm which row is current")
    if not change.title:
        findings.append("no title recorded")
    if not change.service:
        findings.append("no service recorded, impact cannot be routed to an owner")

    if change.change_type in TYPE_POINTS:
        score += TYPE_POINTS[change.change_type]
    else:
        score += 20
        findings.append(
            f"unknown change type '{change.change_type}', "
            "expected standard, normal, or emergency")
    if change.change_type == "emergency":
        findings.append("emergency change, confirm the expedited review happened")

    if change.impact in IMPACT_POINTS:
        score += IMPACT_POINTS[change.impact]
    else:
        score += 15
        findings.append(
            f"unknown impact '{change.impact}', expected low, medium, or high")

    score += users_points(change.users_affected)
    if change.users_affected < 0:
        findings.append("users_affected is negative, fix the export")
    elif change.users_affected == 0:
        findings.append("users_affected is 0, confirm nobody is affected")

    if not change.rollback_plan:
        score += 20
        if change.impact == "high" or change.change_type == "emergency":
            findings.append("no rollback plan on a high risk change")
        else:
            findings.append("no rollback plan recorded")
    if not change.testing_done:
        score += 15
        if change.impact == "high" or change.change_type == "emergency":
            findings.append("no testing recorded on a high risk change")
        elif change.change_type != "standard":
            findings.append("no testing recorded")
    if not change.approver:
        score += 15
        if change.change_type in {"normal", "emergency"}:
            findings.append("no approver recorded")
        else:
            findings.append("no approver recorded for a standard change")
    if not change.backup_verified and change.impact in {"medium", "high"}:
        score += 10
        findings.append("backup not verified before a medium or high impact change")

    if change.planned_start is None:
        findings.append("no planned start date recorded")
    elif change.planned_start < as_of and change.status in OPEN_STATUSES:
        days = (as_of - change.planned_start).days
        findings.append(
            f"planned start was {days} day(s) ago but status is still "
            f"'{change.status}', close it or reschedule it")

    score = min(score, 100)
    return Assessment(
        change_id=change.change_id,
        title=change.title,
        service=change.service,
        score=score,
        band=band_for(score),
        findings=findings,
    )


def assess_changes(changes: list[Change], as_of: date) -> tuple[list[Assessment], int]:
    """Return assessments for open changes, sorted riskiest first.

    The second value is the count of closed changes that were skipped.
    """
    counts = Counter(c.change_id.lower() for c in changes)
    assessments = []
    skipped = 0
    for change in changes:
        if change.status in CLOSED_STATUSES:
            skipped += 1
            continue
        assessment = assess_change(
            change, as_of, duplicate=counts[change.change_id.lower()] > 1)
        if change.status not in OPEN_STATUSES:
            assessment.findings.append(
                f"unknown status '{change.status}', treated as open")
        assessments.append(assessment)
    assessments.sort(key=lambda a: (-a.score, a.change_id.lower()))
    return assessments, skipped


def summarize(assessments: list[Assessment], skipped: int) -> dict:
    bands = Counter(a.band for a in assessments)
    return {
        "assessed": len(assessments),
        "skipped_closed": skipped,
        "low": bands.get("low", 0),
        "moderate": bands.get("moderate", 0),
        "high": bands.get("high", 0),
        "critical": bands.get("critical", 0),
        "with_findings": sum(1 for a in assessments if a.findings),
        "highest_score": max((a.score for a in assessments), default=0),
    }


def format_report(assessments: list[Assessment], skipped: int,
                  as_of: date) -> str:
    summary = summarize(assessments, skipped)
    lines = [
        "Change request risk check",
        "=========================",
        f"As of    : {as_of.isoformat()}",
        f"Assessed : {summary['assessed']} open change(s), "
        f"{summary['skipped_closed']} closed skipped",
        f"Bands    : {summary['critical']} critical, {summary['high']} high, "
        f"{summary['moderate']} moderate, {summary['low']} low",
        f"Findings : {summary['with_findings']} change(s) need attention",
        "",
    ]
    if not assessments:
        lines.append("No open changes to assess.")
    for item in assessments:
        label = item.title or "(no title)"
        lines.append(
            f"  [{item.band.upper()} {item.score}] {item.change_id} "
            f"{label} ({item.service or 'no service'})")
        for finding in item.findings:
            lines.append(f"      - {finding}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Score upcoming change requests by risk.")
    parser.add_argument("csv_file", help="change calendar export CSV to check")
    parser.add_argument("--as-of", type=date.fromisoformat,
                        default=date.today(),
                        help="check date in YYYY-MM-DD format (default: today)")
    parser.add_argument("--min-score", type=int, default=0, metavar="SCORE",
                        help="only show changes scoring at least this "
                             "(default: 0, show all)")
    parser.add_argument("--json", action="store_true",
                        help="output JSON instead of text")
    args = parser.parse_args(argv)

    if not 0 <= args.min_score <= 100:
        parser.error("--min-score must be between 0 and 100")

    try:
        changes = load_changes(args.csv_file)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    assessments, skipped = assess_changes(changes, args.as_of)
    shown = [a for a in assessments if a.score >= args.min_score]
    if args.json:
        print(json.dumps({
            "as_of": args.as_of.isoformat(),
            "summary": summarize(assessments, skipped),
            "assessments": [asdict(a) for a in shown],
        }, indent=2))
    else:
        print(format_report(shown, skipped, args.as_of))
    risky = any(a.band in {"high", "critical"} for a in assessments)
    return 1 if risky else 0


if __name__ == "__main__":
    sys.exit(main())
