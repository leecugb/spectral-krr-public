#!/usr/bin/env python3
"""Regression for generic residual reasoning and geometry repairs."""
import math
from pathlib import Path
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import diagnostic_decision as DD
import fingerprint_match as FM
import physical_guards as PG
import spectral_proposition_engine as SPE
from card_audit.B033_geometry import band_geometry, peak_geometry_endpoint_cr


class GenericReasoningRepairRegression(unittest.TestCase):
    def test_detected_band_outranks_other_record_raw_edge_unresolved(self):
        x1 = [0.8 + 0.005 * index for index in range(81)]
        y1 = [0.8 - 0.15 * math.exp(-((value - 1.0) / 0.02) ** 2) for value in x1]
        x2 = [0.8 + 0.005 * index for index in range(81)]
        y2 = [0.4 + 0.2 * (value - 0.8) for value in x2]
        feature = {"uid": "F001", "feature_type": "band", "wavelength": 1.0, "polarity": "absent", "sentence_ids": [], "status": "ok"}
        sample = {"entry": "synthetic_absence", "sentences": [], "features": [feature]}
        class Repository:
            def curves(self, entry):
                return {"card": "synthetic", "curves": {
                    "R1": {"sensor": "synthetic", "measurement": "AREF", "x": x1, "y": y1},
                    "R2": {"sensor": "synthetic", "measurement": "AREF", "x": x2, "y": y2},
                }}
        result = SPE.evaluate_feature(sample, feature, Repository())
        self.assertEqual(result["evaluation"]["state"], "absence_contradicted_by_detected_band")
        self.assertEqual(result["evaluation"]["legacy_unqualified_state"], "absence_contradicted_by_detected_band")
        self.assertEqual(DD.presence_observation(result)["state"], "satisfied")

    def test_region_direction_and_flat_mismatch_cannot_support_presence(self):
        x = [1.0 + 0.005 * index for index in range(81)]
        y = [1.0 - 0.2 * (value - 1.0) for value in x]
        curves = {"R1": {"sensor": "synthetic", "x": x, "y": y}}
        upturn = SPE.evaluate_region({"source_proposition": {"target": {"interval": [1.0, 1.4]}, "feature_type": "upturn"}}, curves)
        self.assertEqual(upturn["state"], "region_trend_semantic_mismatch")
        self.assertEqual(upturn["trend_semantic_compatibility"], "contradicted")
        self.assertTrue(upturn["records"][0]["geometry_observation_qualified"])
        self.assertFalse(upturn["records"][0]["observation_qualified"])
        self.assertEqual(DD.presence_observation({"evaluation": upturn})["state"], "violated")
        flat = SPE.evaluate_region({"source_proposition": {"target": {"interval": [1.0, 1.4]}, "feature_type": "flat_region"}}, curves)
        self.assertEqual(flat["state"], "region_flat_structure_not_detected")
        self.assertEqual(DD.presence_observation({"evaluation": flat})["state"], "evidence_missing")

    def test_specialized_and_FM_positive_states_map_to_B_support(self):
        for state in ("fingerprint_present_on_qualified_record", "shoulder_detected_candidate", "shoulder_detected_candidate_requires_review", "shoulder_CR_structure_present_raw_endpoint_limited"):
            with self.subTest(state=state):
                observation = DD.presence_observation({"evaluation": {"state": state}, "H_state": "not_independently_evaluated"})
                self.assertEqual(observation["state"], "satisfied")
                self.assertEqual(observation["H_state"], "not_independently_evaluated")
        review = DD.presence_observation({"evaluation": {"state": "shoulder_detected_candidate_requires_review"}})
        self.assertTrue(review["review_required"])

    def test_raw_continuum_non_numeric_values_fail_closed(self):
        for values in ((float("nan"), 0.4, float("nan")), ("bad", 0.4, 0.1)):
            with self.subTest(values=values):
                record = {"record": "R1", "measurement": "AREF", "continuum_left_reflectance": values[0], "continuum_right_reflectance": values[1], "raw_continuum_slope_per_um": values[2]}
                result = PG.raw_continuum([record], {"min_reflectance": 0.2, "slope": "rising"})
                self.assertEqual(result["status"], "evidence_missing")
                self.assertIn("raw_continuum_fields_non_finite_or_non_numeric", result["records"][0]["failures"])
        invalid = PG.raw_continuum([], {"flat_slope_tolerance": float("nan")})
        self.assertEqual(invalid["status"], "evidence_missing")

    def test_peak_half_width_stays_with_main_peak_and_NaN_fails(self):
        x = [1.0 + 0.001 * index for index in range(201)]
        y = [1.0 + 0.05 * math.exp(-((value - 1.05) / 0.005) ** 2) + 0.15 * math.exp(-((value - 1.15) / 0.005) ** 2) for value in x]
        vector = peak_geometry_endpoint_cr(x, y, 1.15, 1.0, 1.2)
        self.assertAlmostEqual(vector["peak_pos"], 1.15)
        self.assertGreater(vector["half_left"], 1.13)
        self.assertLess(vector["width"], 0.05)
        bad = list(y)
        bad[0] = float("nan")
        with self.assertRaises(ValueError):
            band_geometry(x, bad, 1.1, 1.0, 1.2)
        with self.assertRaises(ValueError):
            peak_geometry_endpoint_cr(x, bad, 1.15, 1.0, 1.2)

    def test_FM_uses_effective_metadata_and_CR_peak_guard_sees_geometry(self):
        feature = {
            "uid": "F001", "feature_type": "band", "wavelength": 2.2, "polarity": "present", "sentence_ids": [],
            "status": "ok", "measurement_metadata": {"fwhm_um": 0.12345, "fingerprint_constraints": {"fit_constraint": 0.8}},
        }
        sample = {"entry": "synthetic_FM_metadata", "sentences": [], "features": [feature]}
        class Repository:
            def curves(self, entry):
                x = [2.0 + 0.005 * index for index in range(81)]
                y = [1.0 - 0.1 * math.exp(-((value - 2.2) / 0.02) ** 2) for value in x]
                return {"card": "synthetic", "curves": {"R1": {"sensor": "BECK", "x": x, "y": y}}}
        with mock.patch.object(SPE.FM, "evaluate_feature", return_value={"records": [], "state": "evidence_missing"}) as evaluate:
            SPE.evaluate_feature(sample, feature, Repository(), execution_override=FM.EXECUTION_TYPE)
        self.assertEqual(evaluate.call_args.kwargs["fwhm_um"], 0.12345)
        self.assertEqual(evaluate.call_args.kwargs["constraints"], {"fit_constraint": 0.8})
        self.assertIn("R1", evaluate.call_args.kwargs["curves"])
        peak = {"uid": "F002", "feature_type": "peak", "wavelength": 1.0, "polarity": "present", "sentence_ids": [], "status": "ok"}
        sample = {"entry": "synthetic_peak_guard", "sentences": [], "features": [peak]}
        class PeakRepository:
            def curves(self, entry):
                x = [0.8 + 0.005 * index for index in range(81)]
                y = [0.5 + 0.1 * math.exp(-((value - 1.0) / 0.02) ** 2) for value in x]
                return {"card": "synthetic", "curves": {"R1": {"sensor": "ASDFR", "measurement": "AREF", "x": x, "y": y}}}
        result = SPE.evaluate_feature(sample, peak, PeakRepository())
        guard = next(guard for guard in result["clark_context"]["guards"] if guard["rule_id"] == "continuum_division")
        self.assertEqual(result["evaluation"]["state"], "peak_observation_available_for_review")
        self.assertEqual(guard["status"], "satisfied")
        self.assertNotEqual(guard["state"], "no_CR_geometry_computed_for_this_type")


if __name__ == "__main__":
    unittest.main()
