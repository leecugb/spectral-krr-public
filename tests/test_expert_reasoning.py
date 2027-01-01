#!/usr/bin/env python3
"""Execution controls for integrated expert-given spectral reasoning."""
import json
import math
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import mechanism_audit as mechanism
import spectral_proposition_engine as SPE


class ExpertReasoningExecutionControls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.library = json.loads((ROOT / "sample_parse_library.json").read_text(encoding="utf-8"))
        cls.samples = {sample["entry"]: sample for sample in cls.library["samples"]}
        cls.repository = SPE.CardRepository(mechanism.CARD_DIR)

    def feature(self, entry, uid):
        return next(feature for feature in self.samples[entry]["features"] if feature["uid"] == uid)

    def test_renyolds_turning_points_use_edge_execution_without_source_rewrite(self):
        entry = "Renyolds_Tnl_Sludge SM93-15"
        for uid in ("F001", "F002"):
            feature = self.feature(entry, uid)
            result = SPE.evaluate_feature(self.samples[entry], feature, self.repository)
            self.assertEqual(result["proposition_type"], "band_observation")
            self.assertEqual(result["execution_type"], "edge_observation")
            self.assertEqual(result["evaluation_method"], "outside_plateau_edge_transition_v2")
            self.assertEqual(result["evaluation"]["saturation_scope"], "saturation_edge_anchor_not_independent_narrow_peak")
            self.assertFalse(result["evaluation"]["independent_narrow_peak_inferred"])
            self.assertFalse(result["evaluation"]["saturation_caused_reflectance_peak_evaluated"])
            self.assertEqual(feature["feature_type"], "band")
            self.assertIn("saturation_region_renyolds", result["expert_context"]["rule_ids"])
            continuum = next(guard for guard in result["clark_context"]["guards"] if guard["rule_id"] == "continuum_division")
            self.assertEqual(continuum["status"], "not_applicable")
            self.assertFalse(result["writeback_eligible"])

    def test_cobalt_reflectance_peak_is_measured_but_mechanism_is_not(self):
        entry = "Cobalt_violet GDS803"
        result = SPE.evaluate_feature(self.samples[entry], self.feature(entry, "F001"), self.repository)
        evaluation = result["evaluation"]
        self.assertEqual(evaluation["state"], "peak_observation_available_for_review")
        self.assertEqual(result["evaluation_method"], "fingerprint_endpoint_linear_CR_peak_v1")
        self.assertEqual(evaluation["window_basis"], "stored_fingerprint_endpoints")
        self.assertAlmostEqual(evaluation["records"][0]["peak_pos"], 0.384, places=6)
        self.assertTrue(evaluation["records"][0]["raw_CR_position_consistent"])
        self.assertGreater(evaluation["records"][0]["prominence"], 0.0)
        self.assertFalse(evaluation["mechanism_evaluated"])
        self.assertEqual(evaluation["reflection_mechanism_state"], "not_independently_evaluated")
        self.assertEqual(result["H_state"], "not_independently_evaluated")

    def test_synthetic_true_peak_passes_raw_and_CR_cross_check(self):
        x = [0.9 + index * 0.01 for index in range(21)]
        y = [0.2 + 0.1 * math.exp(-((value - 1.0) / 0.03) ** 2) + 0.01 * (value - 0.9) for value in x]
        packet = {"source_proposition": {"type": "peak_observation", "target": {"wavelength": 1.0, "interval": [0.9, 1.1]}}}
        result = SPE.evaluate_peak(packet, {"R1": {"sensor": "synthetic", "x": x, "y": y}})
        self.assertEqual(result["state"], "peak_observation_available_for_review")
        self.assertFalse(result["mechanism_evaluated"])
        self.assertFalse(result["saturation_caused_reflectance_peak_evaluated"])

    def test_monotonic_concave_record_cannot_be_promoted_to_peak_by_CR(self):
        x = [0.9 + index * 0.01 for index in range(21)]
        y = [math.sqrt(value - 0.89) for value in x]
        packet = {"source_proposition": {"type": "peak_observation", "target": {"wavelength": 1.0, "interval": [0.9, 1.1]}}}
        result = SPE.evaluate_peak(packet, {"R1": {"sensor": "synthetic", "x": x, "y": y}})
        self.assertEqual(result["state"], "peak_unresolved_no_qualified_record")
        self.assertEqual(result["records"][0]["geometry_status_before_noise"], "geometry_unresolved_no_raw_peak")
        self.assertFalse(result["records"][0]["observation_qualified"])

    def test_synthetic_edge_uses_plateau_delta_not_band_depth(self):
        x = [0.8 + index * 0.01 for index in range(41)]
        y = [0.2 + 0.3 * max(0.0, min(1.0, (value - 0.98) / 0.04)) for value in x]
        packet = {"source_proposition": {"type": "edge_observation", "target": {"wavelength": 1.0, "interval": [0.98, 1.02]}}}
        result = SPE.evaluate_edge(packet, {"R1": {"sensor": "synthetic", "x": x, "y": y}})
        self.assertEqual(result["state"], "edge_observation_available_for_review")
        record = result["records"][0]
        self.assertGreater(record["delta_reflectance"], 0.29)
        self.assertNotIn("depth", record)
        self.assertFalse(result["mechanism_evaluated"])

    def test_goethite_transmission_edge_belongs_to_coating(self):
        entry = "Goethite MPCMA2-C M-Crsgrad2"
        result = SPE.evaluate_feature(self.samples[entry], self.feature(entry, "F007"), self.repository)
        self.assertEqual(result["execution_type"], "edge_observation")
        self.assertEqual(result["evaluation"]["state"], "edge_observation_available_for_review")
        self.assertEqual(result["evaluation"]["edge_scope"], "goethite_coating_not_underlying_phase")
        self.assertFalse(result["evaluation"]["underlying_absorption_inferred"])

    def test_reliability_is_sample_scoped_and_confidence_is_not_invented(self):
        entry = "Phlogopite HS23"
        result = SPE.evaluate_feature(self.samples[entry], self.feature(entry, "F001"), self.repository)
        self.assertIn("phlogopite_reliability", result["expert_context"]["rule_ids"])
        strength = result["evidence_strength"]
        self.assertTrue(strength["reliability_sentence_ids"])
        self.assertTrue(strength["reliability_constraints_propagated"])
        self.assertFalse(strength["confidence_score_computed"])
        self.assertFalse(strength["independent_expert_review_of_this_algorithm_output"])
        self.assertIn("unique_mineral_attribution", result["unassessed_dimensions"])

    def test_mica_structure_guard_does_not_spill_into_off_target_bands(self):
        entry = "Hematite_Coatd_Qtz BR93-34C"
        result = SPE.evaluate_feature(self.samples[entry], self.feature(entry, "F002"), self.repository)
        self.assertNotIn("mica_oh_structure", result["expert_context"]["rule_ids"])

    def test_invalid_shape_interval_fails_closed_with_explicit_state(self):
        packet = {"source_proposition": {"type": "peak_observation", "target": {"wavelength": 1.0, "interval": [1.1, 0.9]}}}
        result = SPE.evaluate_peak(packet, {})
        self.assertEqual(result["state"], "peak_unresolved_invalid_interval")
        self.assertFalse(result["mechanism_evaluated"])

    def test_nonmonotonic_region_is_not_collapsed_to_overall_decline(self):
        entry = "Plywood GDS365 Fresh Pine"
        result = SPE.evaluate_feature(self.samples[entry], self.feature(entry, "F001"), self.repository)
        self.assertTrue(result["evaluation"]["nonmonotonic_records"])
        guard = next(guard for guard in result["expert_context"]["guards"] if guard["rule_id"] == "superposition_region_plywood")
        self.assertEqual(guard["state"], "nonmonotonic_region_and_local_structure_separate")
        self.assertFalse(guard["single_band_assignment_allowed"])


if __name__ == "__main__":
    unittest.main()
