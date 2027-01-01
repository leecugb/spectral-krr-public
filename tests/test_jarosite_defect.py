#!/usr/bin/env python3
"""Regression controls for Jarosite H2O/H3O+ defect reasoning."""
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import expert_reasoning as ER
import expert_rule_registry as ERR
import jarosite_defect as JD
import mechanism_audit as mechanism
import spectral_proposition_engine as SPE
import spectral_semantics as SS


class JarositeDefectReasoningRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.library = json.loads((ROOT / "sample_parse_library.json").read_text(encoding="utf-8"))
        cls.sample = next(sample for sample in cls.library["samples"] if sample["entry"] == JD.ENTRY)
        cls.parent = next(feature for feature in cls.sample["features"] if feature["uid"] == JD.PARENT_UID)
        cls.feature = next(feature for feature in cls.sample["features"] if feature["uid"] == JD.FEATURE_UID)
        cls.repository = SPE.OfficialRecordRepository(mechanism.CARD_DIR, ROOT / "usgs_splib07")
        cls.parent_result = SPE.evaluate_feature(cls.sample, cls.parent, cls.repository, measurement_metadata={"acquisition_context": "laboratory"})
        cls.result = SPE.evaluate_feature(cls.sample, cls.feature, cls.repository)

    def test_registry_preserves_respectively_and_charge_boundaries(self):
        rule = next(rule for rule in ERR.load_registry()["rules"] if rule["id"] == JD.RULE_ID)
        self.assertEqual(rule["status"], "expert_given_and_system_formalized")
        self.assertIn("independent_Fe_site_chemistry", rule["required_evidence"])
        self.assertIn("independent_A_site_H3O_evidence", rule["required_evidence"])
        self.assertIn("H2O", rule["respectively_mapping"]["F001_1.93um"])
        self.assertIn("isovalent", rule["charge_boundary"])
        self.assertFalse(rule["ordinary_phase_mixture_model_implied"])
        self.assertFalse(rule["writeback_eligible"])

    def test_expert_route_preserves_source_type_and_uses_defect_specific_evaluator(self):
        self.assertEqual(self.result["proposition_type"], "band_observation")
        self.assertEqual(self.result["execution_type"], JD.EXECUTION_TYPE)
        self.assertEqual(self.result["evaluation_method"], JD.EVALUATION_METHOD)
        self.assertNotEqual(self.result["execution_type"], "shoulder_significance_observation")
        self.assertEqual(self.result["evaluation"]["parent_uid"], JD.PARENT_UID)
        self.assertFalse(self.result["evaluation"]["parent_band_absence_implied"])

    def test_default_shoulder_is_unresolved_not_absence_or_hydronium_proof(self):
        evaluation = self.result["evaluation"]
        self.assertEqual(evaluation["state"], "shoulder_unresolved_raw_endpoint_below_threshold")
        self.assertFalse(evaluation["current_unresolved_state_contradicts_source"])
        self.assertEqual(evaluation["H_state"], "not_independently_evaluated")
        self.assertFalse(evaluation["Fe_deficiency_proven"])
        self.assertFalse(evaluation["H3O_alkali_site_proven"])
        self.assertFalse(evaluation["coupled_charge_compensation_proven"])
        self.assertIsNone(evaluation["hydronium_content_estimate"])
        record = evaluation["records"][0]
        self.assertTrue(record["parent_qualified"])
        candidate = record["candidate"]
        self.assertTrue(candidate["geometry_qualified"])
        self.assertTrue(candidate["long_side_of_parent"])
        self.assertFalse(candidate["parent_leakage"])
        self.assertFalse(candidate["raw_minimum_interior"])
        self.assertAlmostEqual(candidate["depth"], 0.00164, places=5)
        self.assertEqual(candidate["depth_floor"], 0.003)
        self.assertEqual(candidate["species_candidate"], "H3O+")
        self.assertEqual(candidate["site_candidate"], "alkali_A_site")

    def test_parent_band_support_does_not_prove_Fe_deficiency(self):
        self.assertEqual(self.parent_result["execution_type"], "band_observation")
        self.assertEqual(self.parent_result["evaluation"]["state"], "weak_support_on_qualified_record")
        guard = next(
            guard for guard in self.parent_result["expert_context"]["guards"]
            if guard["rule_id"] == JD.RULE_ID
        )
        self.assertEqual(guard["state"], "H2O_band_present_Fe_deficiency_protonated_OH_candidate_unconfirmed")
        self.assertTrue(guard["H3O_for_K_is_isovalent_A_site_substitution"])
        self.assertFalse(guard["H3O_directly_compensates_Fe_vacancy"])
        self.assertFalse(guard["Fe_deficiency_proven"])
        self.assertIn("independent_Fe_site_chemistry", guard["missing_evidence"])
        self.assertIn("independent_A_site_H3O_evidence", guard["missing_evidence"])

    def test_sensitivity_retains_unresolved_states_without_voting(self):
        sensitivity = JD.evaluate_sensitivity(self.sample, self.feature, self.repository)
        self.assertEqual(sensitivity["trajectory_count"], 36)
        self.assertEqual(sum(sensitivity["state_counts"].values()), 36)
        self.assertIn("shoulder_unresolved_parent_leakage", sensitivity["state_counts"])
        self.assertIn("shoulder_unresolved_raw_endpoint_below_threshold", sensitivity["state_counts"])
        self.assertIn("shoulder_unresolved_raw_minimum_at_endpoint", sensitivity["state_counts"])
        self.assertTrue(all(row["H_state"] == "not_independently_evaluated" for row in sensitivity["trajectories"]))
        self.assertFalse(sensitivity["majority_vote_is_truth"])

    def test_reference_candidates_are_not_gold_or_cross_instrument_abundance_controls(self):
        rows = JD.evaluate_reference_candidates(self.library, self.repository)
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(not row["positive_or_negative_gold_control"] for row in rows))
        self.assertTrue(all(not row["cross_instrument_depth_comparison_allowed"] for row in rows))
        self.assertTrue(all(row["chemistry_control_status"].endswith("not_supplied") for row in rows))
        natural, synthetic = rows
        self.assertEqual(natural["targets"]["H2O_1.93um"]["status"], "noise_level")
        self.assertEqual(natural["targets"]["H3O_shoulder_1.97um"]["status"], "noise_level")
        self.assertEqual(synthetic["targets"]["H3O_shoulder_1.97um"]["status"], "ok")
        self.assertAlmostEqual(synthetic["targets"]["H3O_shoulder_1.97um"]["depth"], 0.00401, places=5)
        self.assertTrue(synthetic["targets"]["H3O_shoulder_1.97um"]["CR_center_um"] > 1.93)

    def test_guard_stack_and_unassessed_dimensions_fail_closed(self):
        context = self.result["expert_context"]
        self.assertIn(JD.RULE_ID, context["rule_ids"])
        self.assertEqual(self.result["combined_guard_state"], "evidence_missing")
        self.assertEqual(self.result["evaluation"]["defect_H_state"], "not_independently_evaluated")
        self.assertFalse(self.result["evaluation"]["depth_to_defect_abundance_allowed"])
        self.assertIn("Fe_site_deficiency_and_protonated_OH_charge_compensation", self.result["unassessed_dimensions"])
        self.assertIn("A_site_hydronium_occupancy", self.result["unassessed_dimensions"])
        self.assertIn("absolute_H3O_or_Fe_deficiency_abundance", self.result["unassessed_dimensions"])
        depth_guard = next(
            guard for guard in self.result["clark_context"]["guards"]
            if guard["rule_id"] == "depth_not_abundance"
        )
        self.assertEqual(depth_guard["status"], "not_applicable")
        self.assertEqual(depth_guard["state"], "abundance_not_evaluated")
        self.assertFalse(depth_guard["abundance_quantification_performed"])
        self.assertFalse(self.result["writeback_eligible"])

    def test_route_is_entry_and_uid_scoped(self):
        other = next(sample for sample in self.library["samples"] if sample["entry"] == "Jarosite GDS636 K Pena")
        other_feature = next(feature for feature in other["features"] if feature["uid"] == "F004")
        packet = SS.build_packet(other, other_feature)
        execution = ER.execution_scope(other, other_feature, packet)
        self.assertEqual(execution["execution_type"], "band_observation")
        self.assertIsNone(execution["routing_rule_id"])


if __name__ == "__main__":
    unittest.main()
