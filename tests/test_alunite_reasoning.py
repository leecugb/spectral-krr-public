#!/usr/bin/env python3
"""Regression controls for alunite composition/temperature reasoning and cards."""
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import alunite_reasoning as AR
import expert_rule_registry as ERR
import mechanism_audit as mechanism
import spectral_proposition_engine as SPE
from card_audit import card_writeback_service as CWS


class AluniteReasoningRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.library = json.loads((ROOT / "sample_parse_library.json").read_text(encoding="utf-8"))
        cls.samples = {sample["entry"]: sample for sample in cls.library["samples"]}
        cls.repository = SPE.CardRepository(mechanism.CARD_DIR)

    def test_label_composition_is_not_a_spectral_prediction(self):
        label = AR.parse_label_composition(AR.SERIES_ENTRIES[2])
        self.assertEqual(label["K_fraction"], 0.73)
        self.assertEqual(label["Na_fraction"], 0.27)
        self.assertAlmostEqual(label["K_Na_ratio"], 0.73 / 0.27)
        self.assertEqual(label["source"], "entry_label_not_spectral_inference")
        result = AR.evaluate_entry(self.library, AR.SERIES_ENTRIES[2])
        self.assertFalse(result["composition"]["spectral_ratio_inferred"])
        self.assertIsNone(result["composition"]["spectral_ratio_estimate"])
        self.assertEqual(len(result["features"]), len(self.samples[AR.SERIES_ENTRIES[2]]["features"]))
        unassigned = {feature["uid"] for feature in result["features"] if feature["band_key"] is None}
        calibration_uids = {
            point["uid"] for band in result["composition"]["series"]["bands"] for point in band["points"]
        }
        self.assertTrue(unassigned)
        self.assertFalse(unassigned & calibration_uids)

    def test_mixed_instrument_series_cannot_be_used_as_a_three_point_calibration(self):
        series = AR.analyze_series(self.library)
        self.assertEqual(series["composition_domain_status"], "label_range_only_not_a_validated_calibration_domain")
        self.assertFalse(series["automatic_ratio_inference_enabled"])
        for band in series["bands"]:
            self.assertEqual(band["point_count"], 3)
            self.assertFalse(band["instrument_compatible"])
            self.assertEqual(band["observed_direction"], "unresolved_mixed_instruments")
            self.assertIsNone(band["linear_candidate"])
            nic4 = next(group for group in band["instrument_groups"] if group["sensor"] == "NIC4")
            self.assertEqual(nic4["point_count"], 2)
            self.assertEqual(nic4["calibration_state"], "observation_only_two_points_no_stable_calibration")

    def test_intermediate_card_has_one_qualified_relative_depth_comparison(self):
        result = AR.evaluate_entry(self.library, AR.INTERMEDIATE)
        temperature = result["temperature"]
        self.assertEqual(temperature["state"], "relative_lower_crystallization_temperature_candidate_not_confirmed")
        self.assertEqual(temperature["qualified_comparison_count"], 1)
        comparison = temperature["comparisons"][0]
        self.assertEqual(comparison["band_key"], "alunite_1.77")
        self.assertAlmostEqual(comparison["target_depth"], 0.11878207321556267)
        self.assertAlmostEqual(comparison["reference_depth"], 0.20793023147339262)
        self.assertAlmostEqual(comparison["depth_ratio_target_over_reference"], 0.5712592746801342)
        self.assertEqual(temperature["required_controls"]["matched_instrument_and_geometry"], "satisfied")
        self.assertEqual(temperature["required_controls"]["Al_deficiency"], "evidence_missing")
        self.assertFalse(temperature["temperature_proven"])
        self.assertIsNone(temperature["absolute_temperature_estimate"])
        self.assertEqual(result["H_state"], "not_independently_evaluated")

    def test_cross_instrument_depth_is_not_a_qualified_temperature_comparison(self):
        result = AR.compare_temperature(self.samples[AR.SERIES_ENTRIES[2]], self.samples[AR.HIGH_REFERENCE])
        self.assertEqual(result["state"], "temperature_unresolved_no_qualified_matched_band")
        self.assertEqual(result["qualified_comparison_count"], 0)
        self.assertTrue(any(not row["instrument_compatible"] for row in result["comparisons"]))

    def test_high_temperature_reference_retains_Al_condition(self):
        result = AR.evaluate_entry(self.library, AR.HIGH_REFERENCE)
        self.assertEqual(result["temperature"]["state"], "relative_high_crystallization_temperature_candidate_conditional_on_Al_deficiency")
        self.assertEqual(result["temperature"]["required_controls"]["Al_deficiency"], "evidence_missing")
        self.assertFalse(result["temperature"]["temperature_proven"])

    def test_proposition_output_contains_alunite_guard_without_ratio_or_temperature_claim(self):
        result = SPE.evaluate_feature(
            self.samples[AR.INTERMEDIATE],
            next(feature for feature in self.samples[AR.INTERMEDIATE]["features"] if feature["uid"] == "F001"),
            self.repository,
        )
        self.assertIn(AR.RULE_ID, result["expert_context"]["rule_ids"])
        guard = next(guard for guard in result["expert_context"]["guards"] if guard["rule_id"] == AR.RULE_ID)
        self.assertFalse(guard["automatic_K_Na_ratio_inference"])
        self.assertFalse(guard["absolute_temperature_estimate_allowed"])
        self.assertIn("absolute_crystallization_temperature", result["unassessed_dimensions"])
        self.assertFalse(result["writeback_eligible"])

    def test_rule_registry_preserves_scientific_boundary(self):
        registry = ERR.load_registry()
        rule = next(rule for rule in registry["rules"] if rule["id"] == AR.RULE_ID)
        self.assertIn("composition_series_calibration", rule["required_evidence"])
        self.assertIn("Al_deficiency", rule["required_evidence"])
        self.assertIn("absolute_crystallization_temperature", rule["forbidden_inference"])
        self.assertFalse(rule["writeback_eligible"])

    def test_unsupported_entry_fails_closed(self):
        with self.assertRaises(ValueError):
            AR.evaluate_entry(self.library, "Goethite MPCMA2-C M-Crsgrad2")


class AluniteCardInjectionRegression(unittest.TestCase):
    def test_only_supported_cards_receive_read_only_reasoning_script(self):
        card_dir = ROOT / "sample_parse_cards_20261022" / "sample_parse_cards"
        card_name = AR.CARD_FILES[AR.INTERMEDIATE]
        source = (card_dir / card_name).read_bytes()
        rendered = CWS.inject_alunite_reasoning(source, card_name)
        self.assertIn(b"/static/wb/alunite.js?v=", rendered)
        self.assertNotIn(b"writeback_eligible=true", rendered)
        self.assertEqual((card_dir / card_name).read_bytes(), source)
        other = (card_dir / "195_Chalcedony_CU91-6A.html").read_bytes()
        self.assertEqual(CWS.inject_alunite_reasoning(other, "195_Chalcedony_CU91-6A.html"), other)

    def test_asset_version_is_stable_hex_and_supported_api_result_is_read_only(self):
        self.assertRegex(CWS.alunite_asset_version(), r"^[0-9a-f]{16}$")
        result = AR.evaluate_entry(json.loads((ROOT / "sample_parse_library.json").read_text(encoding="utf-8")), AR.INTERMEDIATE)
        self.assertTrue(result["ok"])
        self.assertFalse(result["writeback_eligible"])
        self.assertFalse(result["main_library_modified"])


if __name__ == "__main__":
    unittest.main()
