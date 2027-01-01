#!/usr/bin/env python3
"""Regression tests for corpus-wide relation and adjudication reasoning."""
import csv
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import fingerprint_corpus_reasoning as FCR
import spectral_proposition_engine as SPE


def library():
    return {
        "version_control": {"revision": 1, "history": []},
        "samples": [
            {"entry": "A", "groups": [], "features": [{"uid": "F001", "feature_type": "band", "source": {"record": "R1"}}]},
            {"entry": "B", "groups": [], "features": [{"uid": "F001", "feature_type": "band", "source": {"record": "R2"}}]},
        ],
    }


def ledger(directory):
    path = Path(directory) / "ledger.csv"
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["entry", "uid", "verdict", "note", "source_export_revision"])
        writer.writeheader()
        writer.writerow({"entry": "A", "uid": "F001", "verdict": "corrected", "note": "reviewed", "source_export_revision": "1"})
    return path


def relation_result(entry, state="candidate_supported_not_confirmed"):
    return {
        "summary": {
            "relation_contracts_compiled": 1 if entry == "A" else 0,
            "relation_contracts_unresolved": 0,
            "relation_compilation_issues": [],
        },
        "fingerprint_reasoning": {
            "evaluations": [{"rule_id": f"{entry}:PARENT", "state": state}] if entry == "A" else [],
        },
    }


class CorpusReasoningTests(unittest.TestCase):
    def test_all_cards_receive_native_review_and_relation_processing(self):
        data = library()
        with tempfile.TemporaryDirectory() as directory:
            native = {
                "evaluations": [{"identity": {"entry": "A"}}, {"identity": {"entry": "B"}}],
                "summary": {"errors": [], "states": {"support_on_qualified_record": 2}},
            }
            with mock.patch("spectral_proposition_engine.evaluate_library", return_value=native) as native_call, mock.patch(
                "fingerprint_reasoning.evaluate_sample", side_effect=lambda sample, *args, **kwargs: relation_result(sample["entry"])
            ) as relation_call:
                result = FCR.evaluate_corpus(data, directory, ledger(directory))
            summary = result["summary"]
            self.assertEqual(summary["cards_selected"], 2)
            self.assertEqual(summary["features_selected"], 2)
            self.assertEqual(summary["native_evaluations"], 2)
            self.assertTrue(summary["all_selected_features_accounted_for"])
            self.assertTrue(summary["native_evaluations_by_card_complete"])
            self.assertEqual(summary["relation_samples_processed"], 2)
            self.assertEqual(summary["relation_contracts_compiled"], 1)
            self.assertEqual(summary["features_with_current_adjudication"], 1)
            self.assertFalse(summary["quantitative_constraints_invented"])
            self.assertFalse(summary["verdicts_change_support"])
            self.assertEqual(summary["confirmed_mineral_assignments"], 0)
            self.assertEqual(summary["writeback_eligible_objects"], 0)
            self.assertEqual(len(result["adjudication"]), 2)
            self.assertEqual(relation_call.call_count, 2)

    def test_feature_and_relation_errors_remain_visible(self):
        data = library()
        with tempfile.TemporaryDirectory() as directory:
            native = {
                "evaluations": [{"identity": {"entry": "A"}}],
                "summary": {"errors": [{"entry": "B", "uid": "F001", "error": "coverage"}], "states": {}},
            }
            def relation(sample, *args, **kwargs):
                if sample["entry"] == "B":
                    raise ValueError("relation geometry unavailable")
                return relation_result("A")
            with mock.patch("spectral_proposition_engine.evaluate_library", return_value=native), mock.patch(
                "fingerprint_reasoning.evaluate_sample", side_effect=relation,
            ):
                result = FCR.evaluate_corpus(data, directory, ledger(directory))
            summary = result["summary"]
            self.assertTrue(summary["all_selected_features_accounted_for"])
            self.assertEqual(summary["native_feature_errors"], 1)
            self.assertEqual(summary["relation_samples_with_errors"], 1)
            self.assertIn("geometry unavailable", summary["relation_errors"][0]["error"])
            self.assertFalse(summary["native_evaluations_by_card_complete"])
            self.assertEqual(summary["writeback_eligible_objects"], 0)

    def test_noncurrent_adjudication_rows_are_not_counted_as_current_features(self):
        data = library()
        with tempfile.TemporaryDirectory() as directory:
            path = ledger(directory)
            with path.open("a", encoding="utf-8-sig", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=["entry", "uid", "verdict", "note", "source_export_revision"])
                writer.writerow({"entry": "A", "uid": "OLD", "verdict": "excluded", "note": "historical", "source_export_revision": "1"})
            native = {
                "evaluations": [{"identity": {"entry": "A"}}, {"identity": {"entry": "B"}}],
                "summary": {"errors": [], "states": {}},
            }
            with mock.patch("spectral_proposition_engine.evaluate_library", return_value=native), mock.patch(
                "fingerprint_reasoning.evaluate_sample", side_effect=lambda sample, *args, **kwargs: relation_result(sample["entry"]),
            ):
                result = FCR.evaluate_corpus(data, directory, path)
            self.assertEqual(result["summary"]["features_with_current_adjudication"], 1)
            self.assertEqual(result["summary"]["adjudication_rows_including_noncurrent_features"], 2)

    def test_explicit_constraints_are_forwarded_not_invented(self):
        data = library()
        constraints = {"A": {"F001": {"fit_constraint": 0.8}}}
        with tempfile.TemporaryDirectory() as directory:
            native = {
                "evaluations": [{"identity": {"entry": "A"}}],
                "summary": {"errors": [], "states": {}},
            }
            with mock.patch("spectral_proposition_engine.evaluate_library", return_value=native), mock.patch(
                "fingerprint_reasoning.evaluate_sample", side_effect=lambda sample, *args, **kwargs: relation_result(sample["entry"]),
            ) as relation_call:
                FCR.evaluate_corpus(data, directory, ledger(directory), entries=["A"], constraints_by_entry=constraints)
            self.assertEqual(relation_call.call_args.kwargs["constraints_by_uid"], constraints["A"])
            self.assertEqual(relation_call.call_args.kwargs["constraints_by_uid"], {"F001": {"fit_constraint": 0.8}})
        with self.assertRaisesRegex(ValueError, "library entries not found"):
            FCR.evaluate_corpus(data, ".", "unused", entries=["MISSING"], use_adjudication=False)

    def test_malformed_ledger_revision_accounted_per_entry_without_verdict_invention(self):
        data = library()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "ledger.csv"
            with path.open("w", encoding="utf-8-sig", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=[
                    "entry", "uid", "verdict", "note", "source_export_revision",
                ])
                writer.writeheader()
                writer.writerow({"entry": "A", "uid": "F001", "verdict": "corrected", "source_export_revision": "abc"})
                writer.writerow({"entry": "B", "uid": "F001", "verdict": "corrected", "source_export_revision": "2"})
            native = {
                "evaluations": [{"identity": {"entry": "A"}}, {"identity": {"entry": "B"}}],
                "summary": {"errors": [], "states": {}},
            }
            seen_contexts = {}

            def relation(sample, *args, **kwargs):
                seen_contexts[sample["entry"]] = kwargs.get("adjudication_context")
                return relation_result(sample["entry"], "unresolved_required_evidence_missing")

            with mock.patch("spectral_proposition_engine.evaluate_library", return_value=native), mock.patch(
                "fingerprint_reasoning.evaluate_sample", side_effect=relation,
            ):
                result = FCR.evaluate_corpus(data, directory, path)
            summary = result["summary"]
            self.assertEqual(summary["adjudication_samples_attempted"], 2)
            self.assertEqual(summary["adjudication_samples_loaded"], 1)
            self.assertEqual(summary["adjudication_samples_with_errors"], 1)
            self.assertTrue(summary["adjudication_samples_accounted_for"])
            self.assertFalse(summary["adjudication_complete"])
            self.assertEqual(summary["adjudication_errors"][0]["entry"], "A")
            self.assertEqual(summary["adjudication_errors"][0]["reason"], "invalid_source_export_revision")
            self.assertNotIn("A", result["adjudication"])
            self.assertIn("B", result["adjudication"])
            # Failed context is omitted, never replaced by an invented verdict.
            self.assertIsNone(seen_contexts["A"])
            self.assertEqual(seen_contexts["B"]["features"]["F001"]["verdict"], "corrected")
            self.assertEqual(summary["features_with_current_adjudication"], 1)
            self.assertTrue(summary["verdicts_change_support"] is False)
            self.assertFalse(summary["quantitative_constraints_invented"])
            self.assertEqual(summary["writeback_eligible_objects"], 0)

    def test_unreadable_or_unselected_ledger_error_accounting(self):
        data = library()
        native = {
            "evaluations": [{"identity": {"entry": "A"}}, {"identity": {"entry": "B"}}],
            "summary": {"errors": [], "states": {}},
        }
        with tempfile.TemporaryDirectory() as directory:
            missing = Path(directory) / "absent.csv"
            with mock.patch("spectral_proposition_engine.evaluate_library", return_value=native), mock.patch(
                "fingerprint_reasoning.evaluate_sample", side_effect=lambda sample, *a, **k: relation_result(sample["entry"])
            ):
                result = FCR.evaluate_corpus(data, directory, missing)
                self.assertEqual(result["summary"]["adjudication_samples_with_errors"], 2)
                self.assertEqual(result["summary"]["adjudication_samples_loaded"], 0)
                self.assertTrue(result["summary"]["adjudication_samples_accounted_for"])
                result_no_adj = FCR.evaluate_corpus(data, directory, missing, use_adjudication=False)
                self.assertEqual(result_no_adj["summary"]["adjudication_samples_attempted"], 0)
                self.assertEqual(result_no_adj["summary"]["adjudication_samples_with_errors"], 0)
                self.assertTrue(result_no_adj["summary"]["adjudication_samples_accounted_for"])
                self.assertFalse(result_no_adj["summary"]["adjudication_complete"])

    def test_invalid_relation_contract_compiles_as_issue_not_corpus_sample_error(self):
        data = library()
        features = data["samples"][0]["features"]
        features[0]["wavelength"] = 0.95
        features.append({"uid": "F002", "feature_type": "band", "wavelength": 1.1, "source": {"record": "R1"}})
        features.append({
            "uid": "PARENT", "feature_type": "feature_region", "wavelength": 1.0,
            "component_uids": ["F001", "F002"], "relation": "doublet", "modifiers": ["doublet"],
            "masking": {
                "component_uid": "F002", "masked_by_uid": "F001",
                "mode": "truncated", "masking_side": "right_edge",
            },
        })
        native = {
            "evaluations": [{"identity": {"entry": "A"}} for _ in features] + [{"identity": {"entry": "B"}}],
            "summary": {"errors": [], "states": {}},
        }
        with tempfile.TemporaryDirectory() as directory, mock.patch(
            "spectral_proposition_engine.evaluate_library", return_value=native,
        ):
            result = FCR.evaluate_corpus(data, directory, ledger(directory))
        summary = result["summary"]
        self.assertEqual(summary["relation_samples_processed"], 2)
        self.assertEqual(summary["relation_samples_with_errors"], 0)
        self.assertEqual(summary["relation_errors"], [])
        self.assertEqual(summary["relation_contracts_unresolved"], 1)
        self.assertEqual(
            summary["relation_compilation_issues"][0]["reason"],
            "composite_contract_validation_failed",
        )

    def test_partial_native_feature_failure_is_not_card_complete(self):
        data = library()
        data["samples"][0]["features"].append({"uid": "F002", "feature_type": "band", "source": {"record": "R1"}})
        native = {
            "evaluations": [{"identity": {"entry": "A"}}, {"identity": {"entry": "B"}}],
            "summary": {"errors": [{"entry": "A", "uid": "F002", "error": "geometry"}], "states": {}},
        }
        with tempfile.TemporaryDirectory() as directory, mock.patch(
            "spectral_proposition_engine.evaluate_library", return_value=native,
        ), mock.patch("fingerprint_reasoning.evaluate_sample", side_effect=lambda sample, *args, **kwargs: relation_result(sample["entry"])):
            result = FCR.evaluate_corpus(data, directory, ledger(directory))
        self.assertFalse(result["summary"]["native_evaluations_by_card_complete"])
        self.assertEqual(result["summary"]["native_feature_errors"], 1)

    def test_calibration_requires_adjudication_and_preserves_ledger_error_accounting(self):
        data = library()
        with self.assertRaisesRegex(ValueError, "requires explicit adjudication"):
            FCR.evaluate_corpus(data, ".", "unused", use_adjudication=False, use_expert_calibration=True)
        native = {
            "evaluations": [{"identity": {"entry": "A"}}, {"identity": {"entry": "B"}}],
            "summary": {"errors": [], "states": {}},
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad.csv"
            with path.open("w", encoding="utf-8-sig", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=["entry", "uid", "verdict", "source_export_revision"])
                writer.writeheader()
                writer.writerow({"entry": "A", "uid": "F001", "verdict": "corrected", "source_export_revision": "bad"})
                writer.writerow({"entry": "B", "uid": "F001", "verdict": "corrected", "source_export_revision": "1"})
            base = mock.Mock()
            base.cards_dir = Path(directory)
            # B has a real, unchecked geometry row. Only A has a broken ledger.
            (base.cards_dir / "B.html").write_text(
                'var HANDLES = {};\nvar FINGERPRINT_AVAILABILITY = {"F001":false};\n'
                '<tr data-fk="F001"><td></td><td>band</td><td></td><td></td>'
                '<td></td><td></td><td data-field="geometry"></td></tr>', encoding="utf-8",
            )
            base.curves.return_value = {"card": "B.html", "curves": {"R2": {"sensor": "ASDFR", "measurement": "AREF"}}}
            with mock.patch("spectral_proposition_engine.evaluate_library", return_value=native), mock.patch(
                "spectral_proposition_engine.CardRepository", return_value=base,
            ), mock.patch("fingerprint_reasoning.evaluate_sample", side_effect=lambda sample, *args, **kwargs: relation_result(sample["entry"])):
                result = FCR.evaluate_corpus(data, directory, path, use_expert_calibration=True)
        self.assertEqual(result["summary"]["adjudication_samples_with_errors"], 1)
        self.assertEqual(result["summary"]["expert_calibration_context_errors"], 1)
        self.assertEqual(result["summary"]["expert_calibration_reference_count"], 0)
        self.assertEqual(result["expert_calibration"]["exclusions"][0]["verdict"], "unavailable")
        self.assertEqual(result["expert_calibration"]["exclusions"][1]["primary_reason"], "geometry_checkbox_not_checked")
        self.assertFalse(result["summary"]["all_checkbox_checked_features_included"])

    def test_official_records_are_shared_by_native_relation_and_calibration(self):
        data = library()
        calibration = {"references": [], "evaluations": [], "summary": {
            "reference_count": 0, "baseline_sha256": "abc", "calibration_classes": {},
            "execution_error_count": 0, "exact_band_replay_numeric_mismatch_count": 0,
            "adjudication_or_card_context_error_count": 0, "native_scope_comparison_missing_count": 0,
        }}
        native = {
            "evaluations": [{"identity": {"entry": "A", "uid": "F001"}, "evaluation": {"state": "support_on_qualified_record"}}],
            "summary": {"errors": [], "states": {"support_on_qualified_record": 1}, "input_basis": "official_full_record_candidate_reanalysis"},
        }
        with tempfile.TemporaryDirectory() as directory, mock.patch(
            "spectral_proposition_engine.evaluate_library", return_value=native,
        ) as native_call, mock.patch(
            "fingerprint_reasoning.evaluate_sample", return_value=relation_result("A"),
        ) as relation_call, mock.patch("expert_calibration.calibrate", return_value=calibration) as calibrate:
            result = FCR.evaluate_corpus(
                data, directory, ledger(directory), entries=["A"],
                use_expert_calibration=True, usgs_dir=Path("official"),
            )
        self.assertEqual(native_call.call_args.kwargs["usgs_dir"], Path("official"))
        self.assertIsInstance(relation_call.call_args.args[1], SPE.OfficialRecordRepository)
        self.assertTrue(calibrate.call_args.kwargs["native_uses_official_records"])
        self.assertEqual(calibrate.call_args.kwargs["official_root"], Path("official"))
        self.assertTrue(result["summary"]["official_full_record_reasoning"])
        self.assertEqual(result["summary"]["native_input_basis"], "official_full_record_candidate_reanalysis")

    def test_expert_calibration_is_explicit_and_does_not_change_native_support(self):
        data = library()
        calibration = {"references": [], "evaluations": [], "summary": {
            "reference_count": 1, "baseline_sha256": "abc",
            "calibration_classes": {"concordant_positive_observation": 1},
            "execution_error_count": 0,
            "exact_band_replay_numeric_mismatch_count": 0,
            "adjudication_or_card_context_error_count": 0,
            "native_scope_comparison_missing_count": 0,
        }}
        native = {
            "evaluations": [{"identity": {"entry": "A"}, "evaluation": {"state": "support_on_qualified_record"}}],
            "summary": {"errors": [], "states": {"support_on_qualified_record": 1}},
        }
        with tempfile.TemporaryDirectory() as directory, mock.patch(
            "spectral_proposition_engine.evaluate_library", return_value=native,
        ), mock.patch("fingerprint_reasoning.evaluate_sample", side_effect=lambda sample, *args, **kwargs: relation_result(sample["entry"])), mock.patch(
            "expert_calibration.calibrate", return_value=calibration,
        ) as calibrate:
            plain = FCR.evaluate_corpus(data, directory, ledger(directory), entries=["A"])
            calibrated = FCR.evaluate_corpus(data, directory, ledger(directory), entries=["A"], use_expert_calibration=True)
        self.assertFalse(plain["summary"]["expert_calibration_enabled"])
        self.assertIsNone(plain["expert_calibration"])
        self.assertIsNone(plain["synergy"])
        self.assertTrue(calibrated["summary"]["expert_calibration_enabled"])
        self.assertIsNotNone(calibrated["synergy"])
        self.assertTrue(calibrated["summary"]["synergy_enabled"])
        self.assertFalse(calibrated["summary"]["synergy_confidence_is_probability"])
        self.assertFalse(calibrated["summary"]["synergy_cross_record_support_added"])
        self.assertEqual(calibrated["summary"]["expert_calibration_reference_count"], 1)
        self.assertEqual(calibrated["native"], plain["native"])
        self.assertFalse(calibrated["summary"]["verdicts_change_support"])
        self.assertFalse(calibrated["summary"]["expert_calibration_is_external_validation"])
        self.assertEqual(calibrate.call_args.kwargs["native_evaluations"], native["evaluations"])


if __name__ == "__main__":
    unittest.main()
