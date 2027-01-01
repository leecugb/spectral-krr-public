#!/usr/bin/env python3
"""Tests for explicit expert-fingerprint calibration references."""
import csv
import json
import math
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import expert_calibration as EC
from card_audit import B033_geometry as BG


def feature(**changes):
    value = {
        "uid": "F001", "feature_type": "band", "status": "ok",
        "fingerprint_available": True, "polarity": "present",
        "wavelength": 1.0, "sentence_ids": ["S01"],
        "semantic": "absorption near 1.0 microns", "computed_semantic": "computed",
        "source": {"record": "R1", "sensor": "ASDFR", "measurement": "AREF"},
        "vector": {"method": "other"},
        "spectral_fingerprint": {"status": "recorded", "parts": [{
            "sensor": "ASDFR", "curve": 0, "left": 0.8, "right": 1.2,
            "points": [[0.8, 0.8], [1.0, 0.4], [1.2, 0.8]], "sha256": "abc",
        }]},
    }
    value.update(changes)
    return value


def sample(**feature_changes):
    return {"entry": "A", "sentences": [{"id": "S01", "text": "absorption near 1.0 microns"}], "features": [feature(**feature_changes)]}


def review(verdict="corrected"):
    return {"recorded": True, "verdict": verdict, "source_change_id": "srv-1", "source_export_revision": 1}


def library():
    return {"version_control": {"revision": 1, "history": []}, "samples": [sample()]}


def ledger(directory, verdict="corrected"):
    path = Path(directory) / "ledger.csv"
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["entry", "uid", "verdict", "note", "source_export_revision"])
        writer.writeheader()
        writer.writerow({"entry": "A", "uid": "F001", "verdict": verdict, "source_export_revision": "1"})
    return path


def card_markup(checked=True, kind="band", text=None):
    f = feature()
    flag = json.dumps({"F001": checked})
    return (
        'var HANDLES = {"F001":{}};\n'
        f'var FINGERPRINT_AVAILABILITY = {flag};\n'
        f'<tr data-fk="F001"><td>1</td><td>{kind}</td><td></td><td></td>'
        f'<td><span class="semantic-text">{text or f["semantic"]}</span></td><td></td>'
        f'<td><pre class="fingerprint-json" data-uid="F001">{json.dumps(f["spectral_fingerprint"])}</pre></td></tr>'
    )


class ExpertCalibrationTests(unittest.TestCase):
    def test_unchecked_card_overrides_library_and_positive_review(self):
        available = EC._card_availability_map(card_markup(False), [feature()])
        self.assertFalse(available["F001"])
        for verdict in ("agreed", "corrected"):
            valid, reasons = EC.eligibility(sample(), feature(), review(verdict), card_availability=False)
            self.assertFalse(valid)
            self.assertIn("geometry_checkbox_not_checked", reasons)

    def test_ratio_is_derived_even_with_stored_availability(self):
        f = feature(feature_type="ratio")
        self.assertFalse(EC._card_availability_map(card_markup(kind="ratio"), [f])["F001"])
        self.assertFalse(EC._validity_declaration(f, review(), True)["feature_validity_declared"])

    def test_checked_semantic_cannot_be_substituted_by_computed_text(self):
        with self.assertRaisesRegex(ValueError, "expert semantic"):
            EC._card_availability_map(card_markup(text="computed"), [feature()])
        self.assertIn("expert_semantic_missing", EC.eligibility(sample(), feature(semantic=None), review())[1])

    def test_saved_card_default_uses_embedded_fingerprint(self):
        markup = 'var HANDLES = {};\n' + card_markup().split("\n", 2)[2]
        self.assertTrue(EC._card_availability_map(markup, [feature()])["F001"])
        markup = markup.replace('"recorded"', '"unavailable"')
        self.assertFalse(EC._card_availability_map(markup, [feature()])["F001"])


    def test_explicit_usable_semantic_fingerprint_is_reference(self):
        included, reasons = EC.eligibility(sample(), feature(), review(), {"R1": {"sensor": "ASDFR", "measurement": "AREF"}})
        self.assertTrue(included)
        self.assertEqual(reasons, [])
        for verdict in ("agreed", "corrected"):
            self.assertTrue(EC.eligibility(sample(), feature(), review(verdict), {"R1": {"sensor": "ASDFR", "measurement": "AREF"}})[0])

    def test_pending_and_unresolved_geometry_are_not_positive_references(self):
        cases = [
            (sample(fingerprint_available=None), feature(fingerprint_available=None), review("pending"), {"R1": {"sensor": "ASDFR", "measurement": "AREF"}}, "geometry_checkbox_not_checked"),
            (sample(status="geometry_unresolved", fingerprint_available=None), feature(status="geometry_unresolved", fingerprint_available=None), review(), {"R1": {"sensor": "ASDFR", "measurement": "AREF"}}, "geometry_checkbox_not_checked"),
            (sample(), feature(), review(), {"R2": {}}, "declared_source_record_not_in_card"),
        ]
        for s, f, r, curves, reason in cases:
            with self.subTest(reason=reason):
                included, reasons = EC.eligibility(s, f, r, curves)
                self.assertFalse(included)
                self.assertIn(reason, reasons)

    def test_unanchored_adjudicated_fingerprint_is_valid_B_feature(self):
        s, f = sample(sentence_ids=[]), feature(sentence_ids=[])
        included, reasons = EC.eligibility(s, f, review(), {"R1": {"sensor": "ASDFR", "measurement": "AREF"}})
        self.assertTrue(included)
        self.assertEqual(reasons, [])
        scope = EC._semantic_scope(s, f)
        self.assertFalse(scope["resolved_sentence_anchor"])
        self.assertEqual(scope["expert_semantic_validity"], "valid_expert_semantics")
        self.assertFalse(scope["semantic_validity_unresolved"])
        self.assertFalse(scope["sentence_anchor_required_for_semantic_validity"])
        self.assertFalse(scope["sentence_anchor_required_for_B_validity"])
        validity = EC._validity_axes("noise_threshold_unresolved")
        self.assertEqual(validity["expert_feature_validity"], "valid_spectral_feature")
        self.assertFalse(validity["feature_validity_unresolved"])
        self.assertTrue(validity["algorithmic_replay_unresolved"])
        self.assertFalse(validity["algorithmic_replay_unresolved_implies_feature_invalid"])
        self.assertFalse(validity["expert_validity_proves_H_identity_or_mechanism"])

    def test_checked_fingerprint_semantics_and_relations_are_valid_expert_references(self):
        f = feature(sentence_ids=[], attributions=["kaolinite"], parent_uid="PARENT")
        s = sample(sentence_ids=[], attributions=["kaolinite"], parent_uid="PARENT")
        row = EC._reference_row(s, f, review())
        self.assertEqual(row["expert_semantic_validity"], "valid_expert_semantics")
        self.assertFalse(row["semantic_validity_unresolved"])
        candidate = row["source_proposition"]["attribution_candidates"][0]
        self.assertEqual(candidate["state"], "expert_adjudicated_semantic_candidate_not_independently_verified")
        self.assertEqual(candidate["expert_semantic_validity"], "valid_expert_semantics")
        self.assertFalse(candidate["unique_H_confirmed"])
        self.assertEqual(row["structure_relation"]["state"], "expert_adjudicated_valid_structure_semantics")
        self.assertFalse(row["structure_relation"]["independent_physical_verification_implied"])
        displayed = feature(sentence_ids=[], semantic=None)
        scope = EC._semantic_scope(sample(sentence_ids=[], semantic=None), displayed)
        self.assertEqual(scope["semantic_text_source"], "adjudicated_card_displayed_semantics")
        self.assertEqual(scope["expert_semantic_validity"], "valid_expert_semantics")
        structured = feature(sentence_ids=[], semantic=None, computed_semantic=None)
        scope = EC._semantic_scope(sample(sentence_ids=[], semantic=None, computed_semantic=None), structured)
        self.assertEqual(scope["semantic_anchor_state"], "structured_semantics_valid_text_not_recorded")
        self.assertFalse(scope["semantic_validity_unresolved"])

    def test_checkbox_checked_validity_does_not_require_native_ok_or_corrected_verdict(self):
        for status in ("geometry_unresolved", "excluded_sample"):
            with self.subTest(status=status):
                s = sample(status=status, fingerprint_available=True)
                f = feature(status=status, fingerprint_available=True)
                included, reasons = EC.eligibility(s, f, review("pending"), {"R1": {"sensor": "ASDFR", "measurement": "AREF"}})
                self.assertTrue(included)
                self.assertEqual(reasons, [])
                declaration = EC._validity_declaration(f, review("pending"))
                self.assertTrue(declaration["fingerprint_available_checkbox_checked"])
                self.assertFalse(declaration["prior_adjudicated_ok_reference"])
                self.assertEqual(declaration["feature_validity_basis"], ["geometry_fingerprint_available_checkbox_checked"])
                self.assertFalse(declaration["checkbox_unchecked_or_unspecified_means_physical_absence"])
        prior = feature(fingerprint_available=None, status="ok")
        self.assertFalse(EC.eligibility(sample(fingerprint_available=None), prior, review(), {"R1": {"sensor": "ASDFR", "measurement": "AREF"}})[0])

    def test_default_card_checkbox_is_valid_despite_pending_and_missing_explicit_field(self):
        f = feature(fingerprint_available=None)
        s = sample(fingerprint_available=None)
        included, reasons = EC.eligibility(
            s, f, review("pending"), {"R1": {"sensor": "ASDFR", "measurement": "AREF"}},
            card_availability=True,
        )
        self.assertTrue(included)
        self.assertEqual(reasons, [])
        declaration = EC._validity_declaration(f, review("pending"), card_availability=True)
        self.assertTrue(declaration["fingerprint_available_checkbox_checked"])
        self.assertTrue(declaration["card_runtime_default_checkbox_checked"])
        self.assertFalse(declaration["fingerprint_available_explicit_field_checked"])
        self.assertEqual(declaration["feature_validity_basis"], ["card_runtime_default_checkbox_checked"])

    def test_checked_legacy_fingerprint_uses_only_unambiguous_curve_mapping(self):
        f = feature(source={})
        curves = {"R1": {"sensor": "ASDFR", "measurement": "AREF"}}
        derived = EC._with_effective_source(f, curves)
        self.assertEqual(derived["source"]["record"], "R1")
        self.assertEqual(derived["source"]["record_mapping_basis"], "single_card_record_from_saved_fingerprint_curve_0")
        self.assertTrue(derived["source"]["source_field_not_modified"])
        self.assertEqual(f["source"], {})
        self.assertTrue(EC.eligibility(sample(), derived, review("pending"), curves)[0])
        ambiguous = {"R1": {"sensor": "ASDFR"}, "R2": {"sensor": "ASDFR"}}
        self.assertIs(EC._with_effective_source(f, ambiguous), f)

    def test_sensor_mismatch_and_invalid_interval_fail_closed(self):
        f = feature()
        f["spectral_fingerprint"]["parts"][0]["sensor"] = "BECK"
        self.assertIn("fingerprint_source_sensor_mismatch", EC.eligibility(sample(), f, review(), {"R1": {"sensor": "ASDFR", "measurement": "AREF"}})[1])
        f = feature()
        f["spectral_fingerprint"]["parts"][0]["left"] = 1.2
        self.assertIn("fingerprint_interval_invalid", EC.eligibility(sample(), f, review(), {"R1": {"sensor": "ASDFR", "measurement": "AREF"}})[1])
        self.assertIn("declared_source_sensor_mismatch", EC.eligibility(sample(), feature(), review(), {"R1": {"sensor": "BECK", "measurement": "AREF"}})[1])
        self.assertIn("declared_source_measurement_mismatch", EC.eligibility(sample(), feature(), review(), {"R1": {"sensor": "ASDFR", "measurement": "RREF"}})[1])

    def test_reference_compilation_excludes_bad_hash_and_context_errors_without_inventing_verdicts(self):
        base = mock.Mock()
        base.cards_dir = Path("cards")
        base.curves.return_value = {"card": "A.html", "curves": {"R1": {"sensor": "ASDFR", "measurement": "AREF"}}}
        with tempfile.TemporaryDirectory() as directory, mock.patch.object(EC.SPE, "CardRepository", return_value=base):
            base.cards_dir = Path(directory)
            (base.cards_dir / "A.html").write_text(card_markup(), encoding="utf-8")
            compiled = EC.compile_references(library(), ledger(directory), directory)
        self.assertEqual(compiled["references"], [])
        self.assertEqual(compiled["exclusions"][0]["primary_reason"], "fingerprint_integrity_invalid")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad.csv"
            path.write_text("entry,uid,verdict,source_export_revision\nA,F001,corrected,bad\n", encoding="utf-8")
            compiled = EC.compile_references(library(), path)
        self.assertEqual(compiled["references"], [])
        self.assertEqual(compiled["exclusions"][0]["primary_reason"], "adjudication_context_load_error")
        self.assertEqual(compiled["exclusions"][0]["verdict"], "unavailable")
        self.assertEqual(len(compiled["context_errors"]), 1)

    def test_exact_replay_exposes_downsampling_and_incomplete_metric_comparison(self):
        x = [0.8 + i * 0.005 for i in range(81)]
        y = [0.8 - 0.4 * (1.0 - ((value - 1.008) / 0.2) ** 2) + 0.03 * (value - 1.0) for value in x]
        vector = EC._linear_endpoint_band_geometry(x, y, 1.0, 0.8, 1.2)
        result = EC._exact_band_replay(feature(vector=vector), {"x": x[::2], "y": y[::2]})
        self.assertEqual(result["status"], "replayed")
        self.assertFalse(result["within_diagnostic_numeric_tolerance"])
        incomplete = dict(vector)
        incomplete.pop("slope")
        result = EC._exact_band_replay(feature(vector=incomplete), {"x": x, "y": y})
        self.assertFalse(result["complete_metric_comparison"])
        self.assertFalse(result["within_diagnostic_numeric_tolerance"])

    def test_declared_repository_never_substitutes_another_record(self):
        base = mock.Mock()
        base.cards_dir = Path("cards")
        base.curves.return_value = {"card": "A.html", "curves": {"R1": {"x": [1], "y": [1]}, "R2": {"x": [1], "y": [0]}}}
        repository = EC.DeclaredRecordRepository(base, "R1")
        self.assertEqual(set(repository.curves("A")["curves"]), {"R1"})
        with self.assertRaisesRegex(ValueError, "declared source record unavailable"):
            EC.DeclaredRecordRepository(base, "R3").curves("A")

    def test_official_record_source_uses_sensor_axis_and_preserves_hashes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            axis_name = EC.OfficialRecordSource.AXES["ASDFR"]
            (root / axis_name).write_text("0.8\n1.0\n1.2\n", encoding="utf-8")
            (root / "R1.txt").write_text("0.8\n0.4\n0.8\n", encoding="utf-8")
            source = EC.OfficialRecordSource(root)
            official = source.load("R1.txt", "ASDFR")
            self.assertEqual(official["x"], [0.8, 1.0, 1.2])
            self.assertEqual(official["y"], [0.8, 0.4, 0.8])
            self.assertEqual(len(official["provenance"]["record_sha256"]), 64)
            base = mock.Mock()
            base.cards_dir = root
            base.curves.return_value = {"card": "A.html", "curves": {"R1.txt": {"sensor": "ASDFR", "x": [9], "y": [9]}}}
            raw = EC.DeclaredRecordRepository(base, "R1.txt", source).curves("A")["curves"]["R1.txt"]
            self.assertEqual(raw["x"], official["x"])
            self.assertEqual(raw["official_provenance"]["data_source"], "local_official_splib07a")

    def test_calibration_classes_preserve_unresolved_and_noise(self):
        self.assertEqual(EC._classify({"state": "support_on_qualified_record", "records": []}, "present"), "concordant_positive_observation")
        self.assertEqual(EC._classify({"state": "unresolved_no_qualified_record", "records": [{"status": "noise_level"}]}, "present"), "noise_threshold_unresolved")
        self.assertEqual(EC._classify({"state": "unresolved_not_testable_acquisition_context_missing_or_unrecognized", "records": [{"status": "ok"}]}, "present"), "measurement_or_optical_context_unresolved")
        self.assertEqual(EC._classify({"state": "region_trend_semantic_mismatch", "records": []}, "present"), "negative_or_semantic_mismatch")
        self.assertEqual(EC._classify({"state": "region_trend_semantic_mismatch", "diagnostic_availability": "not_testable_atmospheric_window", "records": []}, "present"), "measurement_or_optical_context_unresolved")
        self.assertEqual(EC._classify({"state": "ratio_observation_available_for_review", "records": []}, "present"), "ratio_geometry_available_reference_range_not_tested")
        self.assertEqual(EC._classify({"state": "ratio_observation_available_for_review", "ratio_range_accepted": False, "records": []}, "present"), "ratio_geometry_available_reference_range_not_tested")
        self.assertEqual(EC._classify({"state": "ratio_observation_available_for_review", "ratio_range_accepted": True, "records": []}, "present"), "concordant_positive_observation")
        self.assertEqual(EC._classify({"state": "absence_not_detected_above_threshold", "records": [{"status": "noise_level"}]}, "absent"), "concordant_qualified_non_detection_not_physical_absence")

    def test_exact_band_replay_recomputes_reference_geometry(self):
        x = [0.8 + i * 0.01 for i in range(41)]
        y = [0.8 - 0.4 * (1.0 - ((value - 1.0) / 0.2) ** 2) for value in x]
        vector = BG.band_geometry(x, y, 1.0, 0.8, 1.2)
        f = feature(vector=vector)
        result = EC._exact_band_replay(f, {"x": x, "y": y})
        self.assertEqual(result["status"], "replayed")
        self.assertTrue(result["continuum_method_match"])
        self.assertTrue(result["within_diagnostic_numeric_tolerance"])
        self.assertLess(result["max_abs_difference"], 1e-12)

    def test_exact_band_replay_preserves_legacy_linear_endpoint_protocol(self):
        x = [0.8 + i * 0.01 for i in range(41)]
        y = [0.8 - 0.4 * (1.0 - ((value - 1.0) / 0.2) ** 2) + 0.03 * (value - 1.0) for value in x]
        vector = EC._linear_endpoint_band_geometry(x, y, 1.0, 0.8, 1.2)
        result = EC._exact_band_replay(feature(vector=vector), {"x": x, "y": y})
        self.assertEqual(result["status"], "replayed")
        self.assertEqual(result["continuum_method_replay"], "linear_endpoint_ratio")
        self.assertTrue(result["continuum_method_match"])
        self.assertLess(result["max_abs_difference"], 1e-12)

    def test_saved_edge_fingerprint_is_exact_position_reference(self):
        x = [0.4 + i * 0.005 for i in range(61)]
        y = [0.2 + 0.6 / (1.0 + math.exp(-(value - 0.55) / 0.008)) for value in x]
        vector = BG.edge_transition_geometry(x, y, 0.55, 0.50, 0.60)
        f = feature(feature_type="edge", wavelength=0.55, vector=vector)
        f["spectral_fingerprint"]["parts"][0].update({"left": 0.50, "right": 0.60})
        result = EC._exact_edge_replay(f, {"x": x, "y": y})
        self.assertEqual(result["status"], "replayed")
        self.assertTrue(result["within_diagnostic_numeric_tolerance"])
        self.assertTrue(result["geometry_safe"])
        self.assertLess(result["max_abs_difference"], 1e-12)

    def test_position_review_uses_saved_fingerprint_and_retains_nominal_offset(self):
        x = [0.8 + i * 0.01 for i in range(41)]
        y = [0.8 - 0.4 * (1.0 - ((value - 1.0) / 0.2) ** 2) for value in x]
        vector = EC._linear_endpoint_band_geometry(x, y, 0.97, 0.8, 1.2)
        f = feature(wavelength=0.97, vector=vector)
        saved = EC._exact_band_replay(f, {"x": x, "y": y})
        evaluation = {"state": "unresolved_no_qualified_record", "records": [{"status": "position_mismatch_review"}]}
        cls, reconciliation, base = EC._reconcile_saved_position(f, evaluation, {"all_recorded_and_hash_valid": True}, saved)
        self.assertEqual(base, "position_compatibility_review")
        self.assertEqual(cls, "concordant_saved_fingerprint_observation")
        self.assertTrue(reconciliation["resolved_by_actual_saved_fingerprint"])
        self.assertAlmostEqual(reconciliation["nominal_target_offset_um"], 0.03)
        self.assertFalse(reconciliation["nominal_target_within_generic_0.02um_tolerance"])
        self.assertFalse(reconciliation["nominal_target_semantics_overwritten"])
        unsafe = dict(saved, geometry_safe=False)
        cls, _, _ = EC._reconcile_saved_position(f, evaluation, {"all_recorded_and_hash_valid": True}, unsafe)
        self.assertEqual(cls, "position_compatibility_review")

    def test_end_to_end_calibration_uses_source_record_without_support_weight(self):
        data = library()
        base = mock.Mock()
        base.cards_dir = Path("cards")
        base.curves.return_value = {"card": "A.html", "curves": {"R1": {"sensor": "ASDFR", "measurement": "AREF", "x": [0.8, 1.0, 1.2], "y": [0.8, 0.4, 0.8]}}}
        native = [{"identity": {"entry": "A", "uid": "F001"}, "evaluation": {"state": "unresolved_no_qualified_record"}}]
        engine_result = {"evaluation": {"state": "support_on_qualified_record", "records": [{"status": "ok"}]}, "H_state": "not_independently_evaluated"}
        with tempfile.TemporaryDirectory() as directory, mock.patch.object(EC.SPE, "CardRepository", return_value=base), mock.patch.object(
            EC.SPE, "evaluate_feature", return_value=engine_result
        ) as evaluate, mock.patch.object(EC.FM, "feature_fingerprints", return_value=[{
            "status": "recorded", "part_hash_validated": True, "part_integrity_accepted": True,
        }]):
            base.cards_dir = Path(directory)
            (base.cards_dir / "A.html").write_text(card_markup(), encoding="utf-8")
            result = EC.calibrate(data, directory, ledger(directory), native)
            missing_native = EC.calibrate(data, directory, ledger(directory), None)
        self.assertEqual(result["summary"]["reference_count"], 1)
        self.assertEqual(result["summary"]["calibration_classes"], {"concordant_positive_observation": 1})
        self.assertEqual(result["summary"]["record_scope_changed_state_count"], 1)
        self.assertFalse(result["summary"]["verdicts_change_support"])
        self.assertFalse(result["summary"]["accuracy_estimated"])
        self.assertTrue(result["summary"]["all_features_accounted_for"])
        repository = evaluate.call_args.args[2]
        self.assertEqual(set(repository.curves("A")["curves"]), {"R1"})
        self.assertIsNone(result["evaluations"][0]["execution_error"])
        self.assertIsNone(missing_native["evaluations"][0]["record_scope_changed_state"])
        self.assertEqual(missing_native["summary"]["native_scope_comparison_missing_count"], 1)
        self.assertEqual(missing_native["summary"]["record_scope_changed_state_count"], 0)

    def test_profile_distributions_are_not_decision_thresholds(self):
        references = [{
            "identity": {"entry": "A", "uid": "F001"},
            "source_record": {"sensor": "ASDFR"},
            "source_proposition": {"feature_type": "band", "modifiers": ["weak"]},
            "reference_vector": {"depth": 0.01, "width": 0.1},
        }]
        evaluations = [{"identity": {"entry": "A", "uid": "F001"}, "calibration_class": "noise_threshold_unresolved"}]
        profile = EC._profile(references, evaluations)
        self.assertEqual(profile["modifier"]["weak"]["metrics"]["depth"]["median"], 0.01)
        self.assertFalse(profile["modifier"]["weak"]["metrics"]["depth"]["decision_threshold"])
        self.assertFalse(profile["modifier"]["weak"]["specificity_estimated"])


if __name__ == "__main__":
    unittest.main()
