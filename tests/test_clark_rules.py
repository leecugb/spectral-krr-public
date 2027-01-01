#!/usr/bin/env python3
"""Regression tests for Clark-derived physical inference guards."""
import json
import math
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import clark_rules as CR
import mechanism_audit as mechanism
import spectral_proposition_engine as SPE
import spectral_semantics as SS


class ClarkRuleRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.registry = CR.load_registry()
        cls.library = json.loads((ROOT / "sample_parse_library.json").read_text(encoding="utf-8"))
        cls.samples = {sample["entry"]: sample for sample in cls.library["samples"]}
        cls.repository = SPE.CardRepository(mechanism.CARD_DIR)

    def test_registry_is_complete_and_nonwriting(self):
        self.assertEqual(len(self.registry["rules"]), 16)
        ids = [rule["id"] for rule in self.registry["rules"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn("wavelength_axis_calibration_guard", ids)
        self.assertTrue(all(rule["writeback_eligible"] is False for rule in self.registry["rules"]))

    def test_goethite_uses_wavelength_scoped_coating_guards(self):
        sample = self.samples["Goethite MPCMA2-C M-Crsgrad2"]
        feature = next(feature for feature in sample["features"] if feature["uid"] == "F004")
        result = SPE.evaluate_feature(sample, feature, self.repository)
        context = result["clark_context"]
        self.assertIn("coating_optical_thickness", context["rule_ids"])
        self.assertNotIn("jarosite_weak_combination", context["rule_ids"])
        coating = next(guard for guard in context["guards"] if guard["rule_id"] == "coating_optical_thickness")
        self.assertEqual(coating["state"], "coating_dominant_masking_unresolved")
        self.assertFalse(context["new_adjudication_required"])
        self.assertFalse(context["mineral_attribution_proven"])
        self.assertEqual(result["evaluation"]["state"], "absence_unresolved_raw_edge_minimum")

        f006 = next(feature for feature in sample["features"] if feature["uid"] == "F006")
        early = SPE.evaluate_feature(sample, f006, self.repository)
        coating = next(guard for guard in early["clark_context"]["guards"] if guard["rule_id"] == "coating_optical_thickness")
        self.assertEqual(coating["state"], "coating_dominant_early_OH_candidate_allowed")

        f009 = next(feature for feature in sample["features"] if feature["uid"] == "F009")
        candidate = SPE.evaluate_feature(sample, f009, self.repository)
        self.assertIn("jarosite_weak_combination", candidate["clark_context"]["rule_ids"])
        coating = next(guard for guard in candidate["clark_context"]["guards"] if guard["rule_id"] == "coating_optical_thickness")
        self.assertEqual(coating["state"], "underlying_visibility_allowed_candidate_only")
        self.assertFalse(candidate["clark_context"]["mineral_attribution_proven"])

    def test_ratio_prose_does_not_trigger_ratio_geometry_on_band_observation(self):
        feature = {
            "uid": "F001", "feature_type": "band", "wavelength": 2.2,
            "polarity": "present", "sentence_ids": ["S01"],
            "semantic": "the depth ratio of two bands is mentioned without requesting a ratio observation",
        }
        sample = {
            "entry": "synthetic_non_ratio",
            "sentences": [{"id": "S01", "text": "the depth ratio of two bands"}],
            "features": [feature],
        }
        packet = SS.build_packet(sample, feature)
        context = CR.evaluate_clark_context(
            sample, feature, packet,
            evaluation={"records": [{"record": "R1", "depth": 0.05}]},
        )
        self.assertEqual(packet["source_proposition"]["type"], "band_observation")
        self.assertNotIn("ratio_artifact_control", context["rule_ids"])

    def test_ratio_requires_artifact_control(self):
        sample = self.samples["Vermiculite+ wt%amph. GDS"]
        feature = next(feature for feature in sample["features"] if feature["uid"] == "F002")
        result = SPE.evaluate_feature(sample, feature, self.repository)
        self.assertIn("ratio_artifact_control", result["clark_context"]["rule_ids"])
        guard = next(guard for guard in result["clark_context"]["guards"] if guard["rule_id"] == "ratio_artifact_control")
        self.assertEqual(guard["status"], "violated")
        self.assertTrue(guard["overlap_records"])
        self.assertEqual(result["guard_state"], "violated")
        self.assertFalse(result["evaluation"]["ratio_range_accepted"])

    def test_water_hydroxyl_pair_is_required(self):
        feature = {
            "uid": "F001", "wavelength": 1.4, "feature_type": "band",
            "polarity": "present", "sentence_ids": ["S01"],
            "semantic": "1.4 and 1.9 micron water and hydroxyl bands",
        }
        sample = {
            "entry": "synthetic_water_review",
            "sentences": [{"id": "S01", "text": "The 1.4 and 1.9 micron bands test water and hydroxyl."}],
            "features": [feature],
        }
        packet = SS.build_packet(sample, feature)
        context = CR.evaluate_clark_context(sample, feature, packet)
        self.assertIn("water_hydroxyl_pair", context["rule_ids"])
        self.assertIn("acquisition_context", context["required_evidence"])
        laboratory = {"acquisition_context": "laboratory"}
        context = CR.evaluate_clark_context(sample, feature, packet, measurement_metadata=laboratory)
        self.assertIn("same_record_1.4um", context["required_evidence"])
        self.assertIn("same_record_1.9um", context["required_evidence"])
        pair = next(guard for guard in context["guards"] if guard["rule_id"] == "water_hydroxyl_pair")
        self.assertEqual(pair["status"], "evidence_missing")
        curves = {
            "record": {
                "x": [1.3 + index * 0.005 for index in range(141)],
                "y": [1.0 - 0.1 * math.exp(-((1.3 + index * 0.005 - 1.4) / 0.012) ** 2) - 0.08 * math.exp(-((1.3 + index * 0.005 - 1.9) / 0.012) ** 2) for index in range(141)],
            }
        }
        context = CR.evaluate_clark_context(sample, feature, packet, curves=curves, measurement_metadata=laboratory)
        pair = next(guard for guard in context["guards"] if guard["rule_id"] == "water_hydroxyl_pair")
        self.assertEqual(pair["status"], "satisfied")

    def test_water_pair_respects_declared_record_and_position(self):
        x = [1.3 + i * 0.002 for i in range(351)]
        def curve(center):
            return {"x": x, "y": [1 - 0.1 * math.exp(-((v-1.4)/0.01)**2)
                                   - 0.1 * math.exp(-((v-center)/0.01)**2) for v in x]}
        sample = {"entry": "synthetic", "sentences": []}
        f = {"uid": "F001", "feature_type": "band", "polarity": "present",
             "wavelength": 1.4, "semantic": "water", "source": {"record": "R1"}}
        ctx = CR.evaluate_clark_context(sample, f, SS.build_packet(sample, f),
            curves={"R1": curve(1.922), "R2": curve(1.9)}, center_tolerance=0.005,
            measurement_metadata={"acquisition_context": "laboratory"})
        guard = next(g for g in ctx["guards"] if g["rule_id"] == "water_hydroxyl_pair")
        self.assertEqual([r["record"] for r in guard["pair_records"]], ["R1"])
        self.assertFalse(guard["molecular_water_supported"])
        self.assertEqual(guard["status"], "evidence_missing")

    def test_ratio_guard_distinguishes_satisfied_and_missing_geometry(self):
        sample = self.samples["Vermiculite+ wt%amph. GDS"]
        feature = next(feature for feature in sample["features"] if feature["uid"] == "F002")
        packet = SS.build_packet(sample, feature)
        component_a = {"endpoints": [1.35, 1.39], "position_compatible": True}
        component_b = {"endpoints": [1.41, 1.45], "position_compatible": True}
        incomplete = {"records": [{"record": "R1", "depth_a": component_a, "depth_b": component_b}]}
        context = CR.evaluate_clark_context(sample, feature, packet, evaluation=incomplete)
        guard = next(guard for guard in context["guards"] if guard["rule_id"] == "ratio_artifact_control")
        self.assertEqual(guard["status"], "evidence_missing")
        self.assertIn("numerator_denominator_order", guard["missing_evidence"])
        complete = {
            "numerator_denominator_order": {"numerator_center_um": 1.37, "denominator_center_um": 1.43},
            "records": [{
                "record": "R1", "depth_a": component_a, "depth_b": component_b,
                "numerator_center_um": 1.37, "denominator_center_um": 1.43,
            }],
        }
        context = CR.evaluate_clark_context(sample, feature, packet, evaluation=complete)
        guard = next(guard for guard in context["guards"] if guard["rule_id"] == "ratio_artifact_control")
        self.assertEqual(guard["status"], "satisfied")
        self.assertIn("component_position_compatibility", guard["satisfied_evidence"])
        self.assertNotIn("wavelength_stability", guard["satisfied_evidence"])
        self.assertFalse(guard["mechanism_review_performed"])
        self.assertEqual(guard["H_state"], "not_independently_evaluated")
        context = CR.evaluate_clark_context(
            sample, feature, packet,
            evaluation={"records": [{"record": "R1", "depth_a": {}, "depth_b": {}}]},
        )
        guard = next(guard for guard in context["guards"] if guard["rule_id"] == "ratio_artifact_control")
        self.assertEqual(guard["status"], "evidence_missing")
    def test_continuum_guard_does_not_invent_CR_or_depth_evidence(self):
        sample = {
            "entry": "synthetic_continuum_evidence", "sentences": [{"id": "S01", "text": "2.2 micron band"}],
            "features": [{"uid": "F001", "feature_type": "band", "wavelength": 2.2, "polarity": "present", "sentence_ids": ["S01"]}],
        }
        feature = sample["features"][0]
        packet = SS.build_packet(sample, feature)
        context = CR.evaluate_clark_context(
            sample, feature, packet,
            evaluation={"records": [{"record": "R1", "raw_band_pos": 2.21, "band_pos": 2.20}]},
        )
        guard = next(guard for guard in context["guards"] if guard["rule_id"] == "continuum_division")
        self.assertEqual(guard["status"], "evidence_missing")
        self.assertNotIn("continuum_endpoints", guard["satisfied_evidence"])
        self.assertIn("continuum_endpoints", guard["missing_evidence"])
        self.assertIn("depth_definition", guard["missing_evidence"])
        depth = next(guard for guard in context["guards"] if guard["rule_id"] == "depth_not_abundance")
        self.assertEqual(depth["status"], "not_applicable")
        self.assertFalse(depth["abundance_quantification_performed"])

    def test_generic_coating_does_not_inherit_goethite_1p5um_boundary(self):
        feature = {
            "uid": "F001", "feature_type": "band", "wavelength": 1.8,
            "polarity": "present", "sentence_ids": ["S01"], "semantic": "coating transmission",
        }
        sample = {
            "entry": "synthetic_generic_coating",
            "sentences": [{"id": "S01", "text": "A coating may modify the 1.8 micron band."}],
            "features": [feature],
        }
        context = CR.evaluate_clark_context(sample, feature, SS.build_packet(sample, feature))
        coating = next(guard for guard in context["guards"] if guard["rule_id"] == "coating_optical_thickness")
        self.assertEqual(coating["state"], "coating_transmission_geometry_unresolved")
        self.assertNotIn("jarosite", coating["competing_explanations"])

    def test_region_guards_are_not_applicable_and_coating_is_not_measured(self):
        sample = self.samples["Plywood GDS365 Fresh Pine"]
        feature = next(feature for feature in sample["features"] if feature["uid"] == "F001")
        context = SPE.evaluate_feature(sample, feature, self.repository)["clark_context"]
        for rule_id in ("continuum_division", "depth_not_abundance"):
            guard = next(guard for guard in context["guards"] if guard["rule_id"] == rule_id)
            self.assertEqual(guard["status"], "not_applicable")
        goethite = self.samples["Goethite MPCMA2-C M-Crsgrad2"]
        f004 = next(feature for feature in goethite["features"] if feature["uid"] == "F004")
        context = SPE.evaluate_feature(goethite, f004, self.repository)["clark_context"]
        coating = next(guard for guard in context["guards"] if guard["rule_id"] == "coating_optical_thickness")
        self.assertEqual(coating["status"], "evidence_missing")
        self.assertEqual(coating["evidence_scope"], "expert_prior_scope_not_measured")

    def test_water_guard_uses_typed_target_and_current_parameters(self):
        sample = self.samples["Goethite MPCMA2-C M-Crsgrad2"]
        feature = next(feature for feature in sample["features"] if feature["uid"] == "F006")
        result = SPE.evaluate_feature(sample, feature, self.repository, noise_multiplier=2.0, center_tolerance=0.03)
        guard = next(guard for guard in result["clark_context"]["guards"] if guard["rule_id"] == "water_hydroxyl_pair")
        self.assertEqual(guard["noise_multiplier"], 2.0)
        self.assertEqual(guard["center_tolerance_um"], 0.03)
        self.assertTrue(guard["phase_scope"])
        unrelated = {
            "entry": "unrelated_iron_band",
            "sentences": [{"id": "S01", "text": "The 0.5 micron band and a separate 1.4 micron water band are described."}],
            "features": [{"uid": "F001", "wavelength": 0.5, "feature_type": "band", "polarity": "present", "sentence_ids": ["S01"]}],
        }
        context = CR.evaluate_clark_context(unrelated, unrelated["features"][0], SS.build_packet(unrelated, unrelated["features"][0]))
        self.assertNotIn("water_hydroxyl_pair", context["rule_ids"])

    def test_wavelength_calibration_guard_uses_current_position_tolerance(self):
        feature = {"uid": "F001", "feature_type": "band", "wavelength": 0.9, "polarity": "present", "sentence_ids": []}
        sample = {"entry": "synthetic_axis_calibration", "sentences": [], "features": [feature]}
        packet = SS.build_packet(sample, feature)
        metadata = {"wavelength_calibration": {
            "source": "synthetic_standard", "method": "centroid", "independent_standard_scan": True,
            "valid_range_um": [0.4, 2.5],
            "standards": [{"standard_record": "INDEPENDENT_SCAN", "independent_of_target": True,
                           "reference_um": 2.2086, "measured_um": 2.2087, "uncertainty_um": 0.0002}],
        }}
        passed = CR.evaluate_clark_context(sample, feature, packet, center_tolerance=0.001, measurement_metadata=metadata)
        guard = next(guard for guard in passed["guards"] if guard["rule_id"] == "wavelength_axis_calibration_guard")
        self.assertEqual(guard["status"], "satisfied")
        self.assertEqual(guard["position_tolerance_um"], 0.001)
        failed = CR.evaluate_clark_context(sample, feature, packet, center_tolerance=0.0001, measurement_metadata=metadata)
        guard = next(guard for guard in failed["guards"] if guard["rule_id"] == "wavelength_axis_calibration_guard")
        self.assertEqual(guard["status"], "violated")
        self.assertEqual(guard["position_tolerance_um"], 0.0001)
        self.assertFalse(failed["mineral_attribution_proven"])

    def test_measurement_metadata_can_be_satisfied_without_inference(self):
        sample = self.samples["Goethite MPCMA2-C M-Crsgrad2"]
        feature = next(feature for feature in sample["features"] if feature["uid"] == "F004")
        metadata = {"fwhm_um": 0.01, "spectral_sampling_um": 0.005, "snr": 100.0, "source": "synthetic_test_metadata"}
        result = SPE.evaluate_feature(sample, feature, self.repository, measurement_metadata=metadata)
        guard = next(guard for guard in result["clark_context"]["guards"] if guard["rule_id"] == "measurement_preconditions")
        self.assertEqual(guard["status"], "satisfied")
        self.assertEqual(guard["evidence_scope"], "record_range_and_user_supplied_instrument_metadata")
        self.assertTrue(guard["record_measurement_inventory"])
        self.assertTrue(all(row["measurement"] for row in guard["record_measurement_inventory"]))
        self.assertFalse(result["clark_context"]["mineral_attribution_proven"])
    def test_water_noise_floor_uses_local_window(self):
        x = [1.0 + index * 0.005 for index in range(221)]
        y = [
            1.0
            - 0.05 * math.exp(-((value - 1.4) / 0.015) ** 2)
            - 0.04 * math.exp(-((value - 1.9) / 0.015) ** 2)
            + (0.2 * math.sin(index * 1.7) if abs(value - 1.9) <= 0.03 else 0.0)
            for index, value in enumerate(x)
        ]
        records = CR._same_record_water_pair({"R1": {"sensor": "synthetic", "x": x, "y": y}})
        components = records[0]["components"]
        self.assertGreater(components["1.9"]["depth_floor"], components["1.4"]["depth_floor"])

    def test_fingerprint_raw_continuum_records_are_flattened(self):
        sample = {"entry": "synthetic_fm", "sentences": []}
        feature = {"uid": "F001", "wavelength": 1.4, "feature_type": "band", "polarity": "present", "sentence_ids": []}
        packet = SS.build_packet(sample, feature)
        evaluation = {"records": [{"records": [{
            "continuum_left_reflectance": 0.9,
            "continuum_right_reflectance": 0.8,
            "raw_continuum_slope_per_um": -1.0,
            "measurement": "AREF",
            "r2": 0.99,
        }]}]}
        context = CR.evaluate_clark_context(
            sample, feature, packet, evaluation=evaluation,
            measurement_metadata={"raw_continuum_requirements": {"slope": "falling"}},
            execution_kind="fingerprint_match",
        )
        guard = next(guard for guard in context["guards"] if guard["rule_id"] == "raw_continuum_sanity")
        self.assertEqual(guard["status"], "satisfied")


if __name__ == "__main__":
    unittest.main()
