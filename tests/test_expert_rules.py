#!/usr/bin/env python3
"""Validate the expert-derived rule registry and its scientific boundaries."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import expert_rule_registry as ERR


class ExpertRuleRegistryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.registry = ERR.load_registry()
        cls.rules = {rule["id"]: rule for rule in cls.registry["rules"]}

    def test_registry_is_complete_and_writeback_is_disabled(self):
        self.assertGreaterEqual(len(self.rules), 10)
        self.assertTrue(all(rule["source"] for rule in self.rules.values()))
        self.assertTrue(all(rule["required_evidence"] for rule in self.rules.values()))
        self.assertTrue(all(rule["writeback_eligible"] is False for rule in self.rules.values()))

    def test_goethite_model_is_progressive_and_phase_aware(self):
        rule = self.rules["layered_transmission_goethite"]
        self.assertTrue(rule["progressive"])
        self.assertIn("1.4_um_OH_feature_may_already_be_detectable", rule["pretransition_evidence_allowed"])
        self.assertEqual(rule["candidate_features"][0]["wavelength_um"], 2.265)
        self.assertEqual(rule["candidate_features"][0]["source_typo_um"], 2.65)
        self.assertIn("transmission_edge", rule["behavior_anchor"])
        self.assertIn("goethite_absorption_at_1um_is_direct_contradiction_of_jarosite_absence", rule["forbidden_inference"])
        support = rule["literature_support"]
        self.assertIn("jarosite_has_weak_OH_FeOH_combination_band_near_2.27_um_that_may_be_masked", support["supported_claims"])
        self.assertIn("exact_1.5um_transition_for_this_sample", support["not_established_by_this_source"])

    def test_plywood_and_microcline_keep_measured_differences(self):
        self.assertEqual(self.rules["superposition_region_plywood"]["measured_start_um"], 0.96)
        self.assertTrue(self.rules["superposition_region_plywood"]["nonmonotonic"])
        self.assertEqual(self.rules["microcline_dual_track"]["historical_center_um"], 1.3)
        self.assertEqual(self.rules["microcline_dual_track"]["cr_center_um"], 1.412)

    def test_narrowing_is_not_a_universal_default(self):
        rule = self.rules["overlap_separation_cobalt"]
        self.assertTrue(rule["narrowing_priority_withdrawn"])
        self.assertEqual(rule["subband_split_default"], "off")
        self.assertGreater(rule["wide_window_iou_median"], rule["half_depth_iou_median"])

    def test_negative_and_ratio_rules_preserve_conditions(self):
        negative = self.rules["negative_evidence"]
        self.assertIn("absence_unresolved_no_usable_record", negative["states"])
        self.assertIn("target_phase", negative["required_evidence"])
        ratio = self.rules["same_record_ratio"]
        self.assertIn("same_record", ratio["required_evidence"])
        self.assertIn("geometry_method", ratio["required_evidence"])

    def test_saturation_and_red_edge_are_behavior_scoped_not_peak_mechanisms(self):
        saturation = self.rules["saturation_region_renyolds"]
        self.assertFalse(saturation["execution_scope"]["single_band_depth_allowed"])
        self.assertFalse(saturation["execution_scope"]["saturation_caused_reflectance_peak_expert_adjudicated"])
        self.assertIn("reflectance_peak_mechanism", saturation["forbidden_inference"])
        red_edge = self.rules["red_edge_hematite"]
        self.assertIn("max_slope_position", red_edge["required_evidence"])
        self.assertIn("discrete_absorption_band_depth", red_edge["forbidden_inference"])

    def test_registry_summary_does_not_overclaim(self):
        summary = ERR.summarize(self.registry)
        self.assertEqual(summary["writeback_eligible_objects"], 0)
        self.assertTrue(summary["goethite_progressive_boundary"])
        self.assertTrue(summary["narrowing_priority_withdrawn"])
        self.assertIn("expert_rules_prove_attribution_accuracy", summary["non_claims"])

    def test_duplicate_ids_fail_closed(self):
        broken = copy.deepcopy(self.registry)
        broken["rules"].append(copy.deepcopy(broken["rules"][0]))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "broken.json"
            path.write_text(json.dumps(broken), encoding="utf-8")
            with self.assertRaises(ValueError):
                ERR.load_registry(path)


if __name__ == "__main__":
    unittest.main()
