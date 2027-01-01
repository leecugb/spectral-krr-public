#!/usr/bin/env python3
"""Regression controls for Chalcedony/opal parent-relative shoulder reasoning."""
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import chalcedony_opal as CO
import expert_rule_registry as ERR
import mechanism_audit as mechanism
import spectral_proposition_engine as SPE


class ChalcedonyOpalReasoningRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.library = json.loads((ROOT / "sample_parse_library.json").read_text(encoding="utf-8"))
        cls.sample = next(sample for sample in cls.library["samples"] if sample["entry"] == CO.ENTRY)
        cls.feature = next(feature for feature in cls.sample["features"] if feature["uid"] == CO.FEATURE_UID)
        cls.repository = SPE.OfficialRecordRepository(mechanism.CARD_DIR, ROOT / "usgs_splib07")
        cls.result = SPE.evaluate_feature(cls.sample, cls.feature, cls.repository, measurement_metadata={"acquisition_context": "laboratory"})

    def test_expert_route_preserves_source_type_and_replaces_parent_absence_error(self):
        self.assertEqual(self.result["proposition_type"], "band_observation")
        self.assertEqual(self.result["execution_type"], CO.EXECUTION_TYPE)
        self.assertEqual(self.result["evaluation_method"], "parent_relative_anchored_shoulder_v1")
        self.assertEqual(self.result["evaluation"]["state"], "shoulder_not_significant_below_threshold")
        self.assertNotEqual(self.result["evaluation"]["state"], "absence_contradicted_by_detected_band")
        self.assertFalse(self.result["evaluation"]["parent_band_absence_implied"])
        self.assertFalse(self.result["evaluation"]["physical_absence_proven"])
        self.assertEqual(self.result["evaluation"]["H_state"], "opal_low_content_or_below_reliable_detection_candidate")
        self.assertIsNone(self.result["evaluation"]["absolute_content_estimate"])
        self.assertFalse(self.result["writeback_eligible"])

    def test_default_qualified_geometry_has_weak_shoulder_not_zero_opal(self):
        records = self.result["evaluation"]["records"]
        self.assertEqual(len(records), 1)
        record = records[0]
        self.assertTrue(record["parent_qualified"])
        self.assertEqual(record["parent_uid"], CO.PARENT_UID)
        self.assertEqual(len(record["candidates"]), 2)
        for candidate in record["candidates"]:
            self.assertTrue(candidate["geometry_qualified"])
            self.assertEqual(candidate["state"], "shoulder_not_significant_below_threshold")
            self.assertAlmostEqual(candidate["depth"], 0.00081, places=5)
            self.assertEqual(candidate["depth_floor"], 0.003)
            self.assertGreater(candidate["candidate_center_um"], candidate["raw_center_um"])
        self.assertEqual(self.result["evaluation"]["detection_limit_calibration"], "missing")

    def test_parent_band_evaluation_remains_present(self):
        parent = next(feature for feature in self.sample["features"] if feature["uid"] == CO.PARENT_UID)
        result = SPE.evaluate_feature(self.sample, parent, self.repository, measurement_metadata={"acquisition_context": "laboratory"})
        self.assertEqual(result["execution_type"], "band_observation")
        self.assertEqual(result["evaluation"]["state"], "support_on_qualified_record")

    def test_sensitivity_retains_window_unresolved_states_without_voting(self):
        sensitivity = CO.evaluate_sensitivity(self.sample, self.feature, self.repository)
        self.assertEqual(sensitivity["trajectory_count"], 12)
        self.assertIn("shoulder_not_significant_below_threshold", sensitivity["state_counts"])
        self.assertTrue(any(state.startswith("shoulder_unresolved") for state in sensitivity["state_counts"]))
        self.assertFalse(sensitivity["majority_vote_is_truth"])

    def test_reference_controls_are_positive_but_not_guaranteed_at_every_window(self):
        default = CO.evaluate_reference_controls(self.library, self.repository)
        self.assertEqual([row["status"] for row in default], ["ok", "ok"])
        self.assertAlmostEqual(default[0]["depth"], 0.00338, places=5)
        self.assertAlmostEqual(default[1]["depth"], 0.00612, places=5)
        narrow = CO.evaluate_reference_controls(self.library, self.repository, half_window=0.015)
        self.assertEqual(narrow[0]["status"], "noise_level")
        self.assertEqual(narrow[1]["status"], "ok")
        self.assertTrue(all(row["positive_control_detection_is_not_guaranteed"] for row in narrow))
        self.assertTrue(all("not_unique_to_opal" in row["source_scope"] for row in default))

    def test_expert_guard_and_registry_preserve_H_and_cristobalite_boundary(self):
        context = self.result["expert_context"]
        self.assertIn(CO.RULE_ID, context["rule_ids"])
        self.assertNotIn("overlap_separation_cobalt", context["rule_ids"])
        guard = next(guard for guard in context["guards"] if guard["rule_id"] == CO.RULE_ID)
        self.assertTrue(guard["low_opal_content_candidate"])
        self.assertFalse(guard["physical_absence_proven"])
        self.assertEqual(guard["cristobalite_state"], "not_evaluated")
        self.assertIn("absolute_opal_content", self.result["unassessed_dimensions"])
        registry = ERR.load_registry()
        rule = next(rule for rule in registry["rules"] if rule["id"] == CO.RULE_ID)
        self.assertIn("OH_band_position_order", rule["required_evidence"])
        self.assertIn("detection_limit_calibration", rule["required_evidence"])
        self.assertIn("physical_opal_absence", rule["forbidden_inference"])
        self.assertFalse(rule["writeback_eligible"])


if __name__ == "__main__":
    unittest.main()
