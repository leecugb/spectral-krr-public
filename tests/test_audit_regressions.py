"""Offline regressions for source provenance, evidence gates and per-run indexes."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import review_context as RC
import spectral_inference as SI
import spectral_proposition_engine as SPE


class EvidenceGateTests(unittest.TestCase):
    def test_truthy_values_are_not_position_evidence(self):
        for value in ("false", "true", 1, None, False):
            with self.subTest(value=value):
                row = dict(status="noise_level", depth=0.001,
                           geometry_status_before_noise="ok", position_compatible=value)
                result = SI.summarize_curve_evidence([row], decouple_negative=True)
                self.assertEqual(result["filtered_state"], "unresolved_no_qualified_record")
                self.assertFalse(result["qualified_negative"])
                self.assertEqual(result["non_detection_usable_count"], 0)
        with self.assertRaises(ValueError):
            SI.summarize_curve_evidence([row], decouple_negative="false")

    def test_both_grade_apis_reject_invalid_inputs(self):
        for depth in (True, False, None, "unmeasured"):
            with self.subTest(depth=depth):
                with self.assertRaises(ValueError):
                    SI.depth_grade(depth)
                with self.assertRaises(ValueError):
                    SI.summarize_curve_evidence([dict(status="ok", depth=depth)])
        for weak, strong in ((0, 0.02), (-1, 1), (0.1, 0.1), (0.2, 0.1),
                             (0.01, True), (0.01, None), ("0.01", 0.02)):
            with self.subTest(weak=weak, strong=strong):
                with self.assertRaises(ValueError):
                    SI.depth_grade(0.01, weak, strong)
                with self.assertRaises(ValueError):
                    SI.summarize_curve_evidence([dict(status="noise_level", depth=0.01)], weak, strong)


class SourceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.base = self.root / "ASCIIdata" / "ASCIIdata_splib07a"
        self.base.mkdir(parents=True)
        (self.base / SPE.OFFICIAL_AXES["BECK"]).write_text("1\n2\n", encoding="utf-8")

    def card(self, entry, record):
        spectra = [dict(record=record, sensor="BECK", x=[1, 2], y=[9, 9])]
        (self.root / f"{entry}.html").write_text(
            f'data-sample="{entry}"\nSPECTRA = {json.dumps(spectra)};\n', encoding="utf-8",
        )

    def test_failed_official_load_never_falls_back_to_card(self):
        self.card("A", "missing.txt")
        repo = SPE.OfficialRecordRepository(self.root, self.root)
        for _ in range(2):
            with self.assertRaisesRegex(ValueError, "match count.*: 0"):
                repo.curves("A")

    def test_official_record_must_be_unique_and_literal(self):
        self.card("A", "sample[2].txt")
        self.card("B", "sample2.txt")
        for folder in ("one", "two", "errorbars"):
            path = self.base / folder
            path.mkdir()
            (path / "sample2.txt").write_text("3\n4\n", encoding="utf-8")
        for folder in ("one", "errorbars"):
            (self.base / folder / "sample[2].txt").write_text("5\n6\n", encoding="utf-8")
        repo = SPE.OfficialRecordRepository(self.root, self.root)
        result = repo.curves("A")
        self.assertEqual(result["curves"]["sample[2].txt"]["y"], [5, 6])
        self.assertTrue(result["record_provenance"]["sample[2].txt"]["record_sha256"])
        for _ in range(2):
            with self.assertRaisesRegex(ValueError, "match count.*: 2"):
                repo.curves("B")

    def test_out_of_order_card_lookup_scans_directory_once(self):
        for name in "ABC":
            self.card(name, name + ".txt")
        repo = SPE.CardRepository(self.root)
        original = Path.glob
        with mock.patch.object(Path, "glob", autospec=True, side_effect=original) as scan:
            for name in "CABCA":
                self.assertEqual(repo.curves(name)["card"], name + ".html")
            with self.assertRaisesRegex(ValueError, "no card"):
                repo.curves("missing")
            self.assertEqual(scan.call_count, 1)


class ReviewLedgerTests(unittest.TestCase):
    def test_snapshot_is_local_to_run_and_per_entry_errors_stay_local(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ledger.csv"
            header = "entry,uid,source_export_revision\n"
            path.write_text(header + "A,F1,1\nB,F1,error\n", encoding="utf-8-sig")
            ledger = RC.ReviewLedger(path)
            path.write_text(header + "A,F1,2\n", encoding="utf-8")
            first = RC.load_adjudication_context({}, "A", ledger)
            self.assertEqual(first["features"]["F1"]["source_export_revision"], 1)
            with self.assertRaises(RC.AdjudicationLedgerError) as caught:
                RC.load_adjudication_context({}, "B", ledger)
            self.assertEqual(caught.exception.row_number, 3)
            new = RC.load_adjudication_context({}, "A", path)
            self.assertEqual(new["features"]["F1"]["source_export_revision"], 2)

    def test_malformed_csv_cannot_produce_partial_context(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ledger.csv"
            for content in ("entry,uid,source_export_revision,uid\nA,F1,1,F2\n",
                            "entry,uid,source_export_revision\nA,F1,1\nB,F2\n",
                            'entry,uid,source_export_revision\nA,F1,1\nB,F2,"3\n'):
                path.write_text(content, encoding="utf-8")
                with self.assertRaises(RC.AdjudicationLedgerError):
                    RC.load_adjudication_context({}, "A", path)


if __name__ == "__main__":
    unittest.main()
