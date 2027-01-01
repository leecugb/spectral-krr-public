#!/usr/bin/env python3
"""Regression controls for mica Al band position and Fe-rich IMt-1 reasoning."""
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import expert_reasoning as ER
import expert_rule_registry as ERR
import illite_fe_rich as IFR
import mechanism_audit as mechanism
import mica_aluminum as MA
import spectral_proposition_engine as SPE
import spectral_semantics as SS


class MicaIlliteReasoningRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.library = json.loads((ROOT / "sample_parse_library.json").read_text(encoding="utf-8"))
        cls.repository = SPE.OfficialRecordRepository(mechanism.CARD_DIR, ROOT / "usgs_splib07")
        cls.sample = next(sample for sample in cls.library["samples"] if sample["entry"] == IFR.ENTRY)
        cls.mica = MA.evaluate_case(cls.library, cls.repository)
        cls.illite = IFR.evaluate_case(cls.library, cls.repository)

    def feature(self, uid):
        return next(feature for feature in self.sample["features"] if feature["uid"] == uid)

    def test_registry_separates_directional_rule_and_sample_mechanism(self):
        rules = {rule["id"]: rule for rule in ERR.load_registry()["rules"]}
        mica = rules[MA.RULE_ID]
        self.assertEqual(mica["Al_variable"], "octahedral_Al_not_bulk_Al2O3")
        self.assertFalse(mica["IMt1_in_quantitative_calibration"])
        self.assertIn("absolute_Al", mica["forbidden_inference"])
        illite = rules[IFR.RULE_ID]
        self.assertTrue(illite["nested_overlap_is_expected"])
        self.assertFalse(illite["saturation_proven_by_peak_alone"])
        self.assertFalse(illite["writeback_eligible"])

    def test_ordinal_series_supports_negative_direction_without_absolute_Al(self):
        summary = self.mica["summary"]
        self.assertEqual(summary["ordinal_pairwise_checks"], 3)
        self.assertEqual(summary["negative_direction_consistent_checks"], 3)
        self.assertFalse(summary["ordinal_labels_are_quantitative_Al_measurements"])
        self.assertEqual(summary["absolute_Al_estimates"], 0)
        centers = [row["CR_center_um"] for row in self.mica["evaluation"]["series"]]
        self.assertEqual(centers, sorted(centers))
        self.assertAlmostEqual(centers[0], 2.198)
        self.assertAlmostEqual(centers[1], 2.204)
        self.assertAlmostEqual(centers[2], 2.207)
        self.assertEqual(self.mica["evaluation"]["equation_status"], "referenced_not_transcribed_or_validated_here")

    def test_IMt1_is_not_an_extrapolated_Al_calibration_point(self):
        imt1 = self.mica["evaluation"]["IMt1"]
        self.assertAlmostEqual(imt1["CR_center_um"], 2.21)
        self.assertFalse(imt1["included_in_ordinal_calibration"])
        self.assertFalse(imt1["extrapolation_allowed"])
        self.assertIsNone(imt1["absolute_Al_estimate"])
        result = SPE.evaluate_feature(self.sample, self.feature(MA.IMT1_UID), self.repository)
        self.assertIn(MA.RULE_ID, result["expert_context"]["rule_ids"])
        guard = next(guard for guard in result["expert_context"]["guards"] if guard["rule_id"] == MA.RULE_ID)
        self.assertEqual(guard["relation_direction"], "higher_octahedral_Al_shorter_AlOH_wavelength")
        self.assertFalse(guard["universal_2p2um_threshold_allowed"])
        self.assertFalse(guard["single_band_Fe_rich_proof"])
        self.assertIsNone(guard["absolute_Al_estimate"])

    def test_FeOH_shoulder_preserves_source_type_and_expected_nesting(self):
        result = SPE.evaluate_feature(self.sample, self.feature(IFR.SHOULDER_UID), self.repository)
        self.assertEqual(result["proposition_type"], "band_observation")
        self.assertEqual(result["execution_type"], IFR.EXECUTION_TYPE)
        self.assertEqual(result["evaluation_method"], IFR.EVALUATION_METHOD)
        evaluation = result["evaluation"]
        self.assertEqual(evaluation["state"], "shoulder_CR_structure_present_raw_endpoint_limited")
        self.assertTrue(evaluation["nested_overlap_is_expected"])
        self.assertFalse(evaluation["parent_band_absence_implied"])
        record = evaluation["records"][0]
        candidate = record["candidate"]
        self.assertEqual(record["parent_uid"], IFR.PARENT_UID)
        self.assertTrue(candidate["nested_inside_parent"])
        self.assertTrue(candidate["long_side_of_parent"])
        self.assertTrue(candidate["raw_endpoint_limited"])
        self.assertAlmostEqual(candidate["CR_center_um"], 2.257)
        self.assertIsNone(evaluation["FeOH_content_estimate"])
        self.assertEqual(result["H_state"], "not_independently_evaluated")

    def test_shoulder_sensitivity_does_not_replace_stored_parent_or_vote_H(self):
        sensitivity = self.illite["sensitivity"]
        self.assertEqual(sensitivity["trajectory_count"], 36)
        self.assertEqual(sensitivity["state_counts"], {"shoulder_CR_structure_present_raw_endpoint_limited": 36})
        self.assertTrue(all(not row["stored_parent_fingerprint_replaced"] for row in sensitivity["trajectories"]))
        self.assertTrue(all(row["H_state"] == "not_independently_evaluated" for row in sensitivity["trajectories"]))
        self.assertFalse(sensitivity["majority_vote_is_truth"])

    def test_peak_remains_a_peak_and_saturation_is_not_automatically_proven(self):
        result = SPE.evaluate_feature(self.sample, self.feature(IFR.PEAK_UID), self.repository)
        self.assertEqual(result["proposition_type"], "peak_observation")
        self.assertEqual(result["execution_type"], "fingerprint_endpoint_linear_CR_peak")
        self.assertEqual(result["evaluation_method"], "fingerprint_endpoint_linear_CR_peak_v1")
        self.assertAlmostEqual(result["evaluation"]["records"][0]["peak_pos"], 0.557, places=6)
        self.assertAlmostEqual(result["evaluation"]["records"][0]["prominence"], 0.305648, places=6)
        self.assertEqual(result["evaluation"]["state"], "peak_observation_available_for_review")
        self.assertFalse(result["evaluation"]["saturation_proven_by_peak_alone"])
        self.assertFalse(result["evaluation"]["Fe_valence_or_site_occupancy_proven"])
        self.assertIn(IFR.RULE_ID, result["expert_context"]["rule_ids"])
        self.assertIn("saturation_as_the_reflectance_peak_mechanism", result["unassessed_dimensions"])
        self.assertFalse(result["writeback_eligible"])

    def test_edge_is_typed_and_not_converted_to_band_depth(self):
        edges = self.illite["edges"]
        self.assertEqual(edges["execution_type"], "edge_observation")
        self.assertFalse(edges["ordinary_band_depth_allowed"])
        observed = [row for row in edges["records"] if row["status"] == "edge_behavior_observed"]
        self.assertEqual(len(observed), 4)
        self.assertTrue(all(row["shortwave_drop_toward_0.35um"] for row in observed))
        self.assertTrue(all(not row["outside_plateau_assumption_validated"] for row in observed))
        self.assertTrue(all(not row["saturation_proven"] for row in observed))
        self.assertFalse(edges["saturation_proven_by_edge_or_peak"])

    def test_strong_expert_Fe2_bands_are_not_redefined_by_local_core_depth(self):
        for uid in IFR.FE2_UIDS:
            result = SPE.evaluate_feature(self.sample, self.feature(uid), self.repository)
            guard = next(guard for guard in result["expert_context"]["guards"] if guard["rule_id"] == IFR.RULE_ID)
            self.assertEqual(guard["state"], "strong_Fe2_broad_absorption_expert_model_local_depth_not_strength_measure")
            self.assertFalse(guard["single_feature_inverse_Fe_rich_classification_allowed"])
            self.assertFalse(guard["Fe_valence_or_site_occupancy_proven"])
            self.assertIn("independent_Fe_valence_and_site_occupancy", guard["missing_evidence"])

    def test_scopes_fail_closed_on_other_entries_and_features(self):
        self.assertIsNone(MA.scope(self.sample, self.feature("F001")))
        other = next(sample for sample in self.library["samples"] if sample["entry"] == "Illite CU00-5B Hi-Al+Quartz")
        other_feature = next(feature for feature in other["features"] if feature["uid"] == "F002")
        packet = SS.build_packet(other, other_feature)
        execution = ER.execution_scope(other, other_feature, packet)
        self.assertEqual(execution["execution_type"], "band_observation")
        self.assertIsNone(execution["routing_rule_id"])

    def test_outputs_preserve_nonwriteback_and_nonvalidation_boundaries(self):
        for summary in (self.mica["summary"], self.illite["summary"]):
            self.assertEqual(summary["writeback_eligible_objects"], 0)
            self.assertFalse(summary["independent_external_validation"])
            self.assertFalse(summary["main_library_modified"])
        self.assertEqual(self.illite["summary"]["absolute_composition_estimates"], 0)
        self.assertFalse(self.illite["summary"]["Fe_valence_or_site_occupancy_independently_proven"])
        self.assertFalse(self.illite["summary"]["saturation_independently_proven"])


if __name__ == "__main__":
    unittest.main()
