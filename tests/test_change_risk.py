import json
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from change_risk import (
    Change, assess_change, assess_changes, band_for, load_changes,
    summarize, users_points,
)

AS_OF = date(2026, 12, 30)


def make_change(**overrides):
    values = dict(
        change_id="CHG-1", title="Patch server", service="Printing",
        change_type="standard", impact="low", users_affected=20,
        planned_start=date(2027, 1, 5), status="scheduled",
        rollback_plan=True, testing_done=True, approver="it-lead",
        backup_verified=True,
    )
    values.update(overrides)
    return Change(**values)


class ScoringTests(unittest.TestCase):
    def test_standard_low_change_scores_low_and_clean(self):
        result = assess_change(make_change(), AS_OF)
        self.assertEqual(result.score, 12)
        self.assertEqual(result.band, "low")
        self.assertEqual(result.findings, [])

    def test_emergency_scores_more_than_standard(self):
        emergency = assess_change(make_change(change_type="emergency"), AS_OF)
        standard = assess_change(make_change(), AS_OF)
        self.assertGreater(emergency.score, standard.score)

    def test_missing_rollback_adds_points_and_finding(self):
        result = assess_change(make_change(rollback_plan=False), AS_OF)
        self.assertEqual(result.score, 32)
        self.assertTrue(any("rollback" in f for f in result.findings))

    def test_high_impact_without_rollback_is_flagged_hard(self):
        result = assess_change(
            make_change(impact="high", rollback_plan=False), AS_OF)
        self.assertTrue(any("high risk" in f for f in result.findings))

    def test_missing_approver_on_normal_change(self):
        result = assess_change(
            make_change(change_type="normal", approver=""), AS_OF)
        self.assertTrue(any("approver" in f for f in result.findings))

    def test_unverified_backup_only_counts_for_medium_and_high(self):
        low = assess_change(make_change(backup_verified=False), AS_OF)
        high = assess_change(
            make_change(impact="high", backup_verified=False), AS_OF)
        self.assertFalse(any("backup" in f for f in low.findings))
        self.assertTrue(any("backup" in f for f in high.findings))

    def test_unknown_type_and_impact_are_flagged(self):
        result = assess_change(
            make_change(change_type="urgent", impact="huge"), AS_OF)
        text = " ".join(result.findings)
        self.assertIn("unknown change type", text)
        self.assertIn("unknown impact", text)

    def test_score_is_capped_at_100(self):
        result = assess_change(make_change(
            change_type="emergency", impact="high", users_affected=5000,
            rollback_plan=False, testing_done=False, approver="",
            backup_verified=False), AS_OF)
        self.assertEqual(result.score, 100)
        self.assertEqual(result.band, "critical")

    def test_overdue_open_change_is_flagged(self):
        result = assess_change(
            make_change(planned_start=date(2026, 12, 20)), AS_OF)
        self.assertTrue(any("reschedule" in f for f in result.findings))

    def test_missing_start_date_is_flagged(self):
        result = assess_change(make_change(planned_start=None), AS_OF)
        self.assertTrue(any("start date" in f for f in result.findings))

    def test_zero_users_is_flagged(self):
        result = assess_change(make_change(users_affected=0), AS_OF)
        self.assertTrue(any("users_affected is 0" in f for f in result.findings))

    def test_band_boundaries(self):
        self.assertEqual(band_for(29), "low")
        self.assertEqual(band_for(30), "moderate")
        self.assertEqual(band_for(55), "high")
        self.assertEqual(band_for(75), "critical")

    def test_users_points_tiers(self):
        self.assertEqual(users_points(0), 0)
        self.assertEqual(users_points(10), 2)
        self.assertEqual(users_points(50), 6)
        self.assertEqual(users_points(250), 12)
        self.assertEqual(users_points(1000), 20)


class BatchTests(unittest.TestCase):
    def test_closed_changes_are_skipped(self):
        assessments, skipped = assess_changes(
            [make_change(), make_change(change_id="CHG-2",
                                         status="implemented")], AS_OF)
        self.assertEqual(len(assessments), 1)
        self.assertEqual(skipped, 1)

    def test_duplicate_ids_are_flagged_on_both_rows(self):
        assessments, _ = assess_changes([make_change(), make_change()], AS_OF)
        for item in assessments:
            self.assertTrue(any("duplicate" in f for f in item.findings))

    def test_sorted_riskiest_first(self):
        changes = [make_change(change_id="CHG-LOW"),
                   make_change(change_id="CHG-HIGH", change_type="emergency",
                               impact="high", users_affected=2000)]
        assessments, _ = assess_changes(changes, AS_OF)
        self.assertEqual(assessments[0].change_id, "CHG-HIGH")

    def test_unknown_status_is_treated_as_open(self):
        assessments, skipped = assess_changes(
            [make_change(status="pending")], AS_OF)
        self.assertEqual(skipped, 0)
        self.assertTrue(any("unknown status" in f
                            for f in assessments[0].findings))

    def test_summary_counts_bands(self):
        assessments, skipped = assess_changes([make_change()], AS_OF)
        summary = summarize(assessments, skipped)
        self.assertEqual(summary["assessed"], 1)
        self.assertEqual(summary["low"], 1)
        self.assertEqual(summary["highest_score"], 12)


class LoaderAndCliTests(unittest.TestCase):
    def run_cli(self, *args):
        root = Path(__file__).resolve().parents[1]
        return subprocess.run(
            [sys.executable, str(root / "change_risk.py"), *args],
            capture_output=True, text=True)

    def test_sample_file_loads(self):
        root = Path(__file__).resolve().parents[1]
        changes = load_changes(root / "data/sample_changes.csv")
        self.assertEqual(len(changes), 8)
        self.assertEqual(changes[1].users_affected, 1200)

    def test_bad_users_value_reports_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.csv"
            path.write_text(
                "change_id,title,service,change_type,impact,users_affected,"
                "planned_start,status,rollback_plan,testing_done,approver,"
                "backup_verified\n"
                "CHG-1,T,S,normal,low,many,2027-01-05,scheduled,yes,yes,"
                "lead,yes\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "line 2"):
                load_changes(path)

    def test_sample_cli_exit_code_and_output(self):
        root = Path(__file__).resolve().parents[1]
        result = self.run_cli(str(root / "data/sample_changes.csv"),
                              "--as-of", "2026-12-30")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Assessed : 7 open change(s), 1 closed skipped",
                      result.stdout)
        self.assertIn("CHG-1002", result.stdout)

    def test_json_output_and_min_score_filter(self):
        root = Path(__file__).resolve().parents[1]
        result = self.run_cli(str(root / "data/sample_changes.csv"),
                              "--as-of", "2026-12-30", "--json",
                              "--min-score", "75")
        data = json.loads(result.stdout)
        self.assertEqual(data["summary"]["assessed"], 7)
        self.assertTrue(all(a["score"] >= 75 for a in data["assessments"]))
        self.assertGreaterEqual(len(data["assessments"]), 1)

    def test_missing_file_exit_2(self):
        self.assertEqual(self.run_cli("nope.csv").returncode, 2)


if __name__ == "__main__":
    unittest.main()
