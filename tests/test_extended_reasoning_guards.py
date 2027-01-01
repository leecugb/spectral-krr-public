#!/usr/bin/env python3
"""Regression controls for newly extracted expert-reasoning guard families."""
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import alunite_temperature as AT
import expert_reasoning as ER
import expert_rule_registry as ERR
import mechanism_audit as mechanism
import spectral_proposition_engine as SPE
import spectral_semantics as SS


class ExtendedReasoningGuardRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.library = json.loads((ROOT / "sample_parse_library.json").read_text(encoding="utf-8"))
        cls.samples = {sample["entry"]: sample for sample in cls.library["samples"]}
        cls.repository = SPE.CardRepository(mechanism.CARD_DIR)

    def context(self, entry, uid):
        sample = self.samples[entry]
        feature = next(feature for feature in sample["features"] if feature["uid"] == uid)
        packet = SS.build_packet(sample, feature)
        return ER.evaluate_expert_context(sample, feature, packet)

    def test_synthetic_temperature_guard_is_endmember_specific_and_nonpredictive(self):
        context = self.context("Alunite GDS95 Na Syn (150C)", "F002")
        guard = next(guard for guard in context["guards"] if guard["rule_id"] == AT.RULE_ID)
        self.assertEqual(guard["endmember"], "Na")
        self.assertEqual(guard["temperature_label_C"], 150.0)
        self.assertFalse(guard["Na_K_pooling_allowed"])
        self.assertFalse(guard["temperature_prediction_allowed"])
        self.assertIn("absolute_crystallization_temperature", context["unassessed_dimensions"])

    def test_rare_earth_competition_keeps_water_attribution_unresolved(self):
        sample = {
            "entry": "Praseodymium_Oxide GDS35",
            "groups": ["Praseodymium"],
            "sentences": [{"id": "S09", "text": "Absorption features near 1.4 and 1.9 µm cannot be unambiguously assigned to water or hydroxyl because rare earth oxides have electronic bands here."}],
        }
        feature = {"uid": "X1", "feature_type": "band", "wavelength": 1.4, "polarity": "present", "sentence_ids": ["S09"]}
        sample["features"] = [feature]
        context = ER.evaluate_expert_context(sample, feature, SS.build_packet(sample, feature))
        guard = next(guard for guard in context["guards"] if guard["rule_id"] == "water_rare_earth_competition")
        self.assertIn("rare_earth_electronic_band", guard["competing_explanations"])
        self.assertFalse(guard["water_pair_support_resolves_H"])
        self.assertIn("unique_water_hydroxyl_attribution", context["unassessed_dimensions"])

    def test_resolution_limited_phase_is_not_absence_or_unique_identification(self):
        entry = "Illite CU00-5B Hi-Al+Quartz"
        feature = next(feature for feature in self.samples[entry]["features"] if feature["uid"] == "F001")
        result = SPE.evaluate_feature(self.samples[entry], feature, self.repository)
        self.assertIn("resolution_limited_identifiability", result["expert_context"]["rule_ids"])
        self.assertEqual(result["evaluation"]["phase_identifiability_state"], "unresolved_at_declared_resolution")
        self.assertFalse(result["evaluation"]["physical_absence_proven"])
        self.assertEqual(result["H_state"], "not_independently_evaluated")

    def test_opaque_grain_rule_does_not_turn_reflectance_into_band_depth(self):
        context = self.context("Pyrite GDS483", "F001")
        guard = next(guard for guard in context["guards"] if guard["rule_id"] == "opaque_reflectance_grain_size")
        self.assertEqual(guard["observable_scope"], "reflectance_level_not_CR_band_depth")
        self.assertFalse(guard["CR_band_depth_substitution_allowed"])
        self.assertIn("grain_size_and_abundance_from_reflectance", context["unassessed_dimensions"])

    def test_instrument_shift_requires_calibration_before_composition_inference(self):
        context = self.context("Jarosite GDS98 K 90C Syn", "F001")
        guard = next(guard for guard in context["guards"] if guard["rule_id"] == "instrument_band_position_calibration")
        self.assertFalse(guard["composition_shift_inferred"])
        self.assertFalse(guard["mechanism_shift_inferred"])
        self.assertIn("known_calibration_band", guard["missing_evidence"])

    def test_all_new_rule_families_are_registered_without_writeback(self):
        registry = ERR.load_registry()
        ids = {rule["id"] for rule in registry["rules"]}
        expected = {
            AT.RULE_ID, "water_rare_earth_competition", "resolution_limited_identifiability",
            "opaque_reflectance_grain_size", "instrument_band_position_calibration",
        }
        self.assertTrue(expected <= ids)
        for rule in registry["rules"]:
            if rule["id"] in expected:
                self.assertEqual(rule["status"], "expert_given")
                self.assertFalse(rule["writeback_eligible"])
                self.assertTrue(rule["source"])
                self.assertTrue(rule["required_evidence"])


if __name__ == "__main__":
    unittest.main()
