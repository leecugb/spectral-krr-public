#!/usr/bin/env python3
"""Regression for actual atmospheric masks and diagnostic availability binding."""
import math
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import diagnostic_decision as DD
import physical_guards as PG
import spectral_proposition_engine as SPE


class AtmosphericMaskExecutionRegression(unittest.TestCase):
    def setUp(self):
        self.x = [1.8 + 0.005 * index for index in range(41)]
        self.y = [0.8 - 0.12 * math.exp(-((value - 1.9) / 0.015) ** 2) for value in self.x]
        self.feature = {
            "uid": "F001", "feature_type": "band", "wavelength": 1.9,
            "polarity": "present", "sentence_ids": ["S01"], "semantic": "1.9 micron water band",
        }
        self.sample = {
            "entry": "synthetic_atmosphere", "sentences": [{"id": "S01", "text": "1.9 micron water band"}],
            "features": [self.feature],
        }

        class Repository:
            def __init__(self, outer):
                self.outer = outer
            def curves(self, entry):
                return {"card": "synthetic", "curves": {"R1": {"sensor": "ASDFR", "measurement": "AREF", "x": self.outer.x, "y": self.outer.y}}}
        self.repository = Repository(self)

    def metadata(self, transmittance=None, intervals=None):
        mask = {"source": "synthetic_mask", "minimum_transmittance": 0.1}
        if transmittance is not None:
            mask.update({"wavelength_um": [1.8, 2.0], "transmittance": transmittance})
        else:
            mask.update({"excluded_intervals_um": intervals, "spectral_range": [1.8, 2.0]})
        return {
            "acquisition_context": "earth_atmosphere_remote",
            "atmospheric_correction": {"method": "synthetic_method", "source": "synthetic_correction", "applied_to_record": True},
            "atmospheric_transmittance_mask": mask,
        }

    def evaluate(self, metadata=None):
        return SPE.evaluate_feature(self.sample, self.feature, self.repository, measurement_metadata=metadata)

    def test_unknown_context_downgrades_scoring_observation_but_retains_records(self):
        result = self.evaluate()
        evaluation = result["evaluation"]
        self.assertIn(evaluation["pre_availability_state"], {"support_on_qualified_record", "weak_support_on_qualified_record"})
        self.assertEqual(evaluation["state"], "unresolved_not_testable_acquisition_context_missing_or_unrecognized")
        self.assertTrue(evaluation["availability_downgrade_applied"])
        self.assertTrue(evaluation["unmasked_or_unverified_records_retained_for_diagnosis"])
        self.assertFalse(evaluation["physical_absence_proven"])
        adapted = DD.presence_observation(result)
        self.assertEqual(adapted["state"], "evidence_missing")
        self.assertIn("not_testable", adapted["diagnostic_availability"])

    def test_laboratory_and_valid_remote_mask_allow_B_but_not_H_confirmation(self):
        laboratory = self.evaluate({"acquisition_context": "laboratory"})
        self.assertIn(laboratory["evaluation"]["state"], {"support_on_qualified_record", "weak_support_on_qualified_record"})
        remote = self.evaluate(self.metadata(transmittance=[1.0, 1.0]))
        self.assertIn(remote["evaluation"]["state"], {"support_on_qualified_record", "weak_support_on_qualified_record"})
        self.assertTrue(remote["evaluation"]["atmospheric_mask_application"]["applied"])
        self.assertTrue(remote["evaluation"]["residual_atmospheric_review_required"])
        self.assertEqual(remote["H_state"], "not_independently_evaluated")

    def test_truthy_strings_do_not_pass_and_original_curve_is_not_mutated(self):
        original = list(self.y)
        invalid = {
            "acquisition_context": "earth_atmosphere_remote",
            "atmospheric_correction": "synthetic_correction",
            "atmospheric_transmittance_mask": "synthetic_mask",
        }
        result = self.evaluate(invalid)
        self.assertEqual(result["evaluation"]["state"], "unresolved_not_testable_atmospheric_window")
        self.assertIn("structured_atmospheric_correction", result["evaluation"]["availability_evidence_missing"])
        self.assertEqual(self.y, original)

    def test_real_mask_is_applied_before_geometry_and_creates_channel_gap(self):
        original = list(self.y)
        result = self.evaluate(self.metadata(intervals=[[1.86, 1.94]]))
        evaluation = result["evaluation"]
        self.assertNotIn(evaluation["state"], {"support_on_qualified_record", "weak_support_on_qualified_record"})
        self.assertTrue(evaluation["atmospheric_mask_application"]["applied"])
        self.assertGreater(evaluation["atmospheric_mask_application"]["records"][0]["masked_point_count"], 0)
        self.assertEqual(evaluation["records"][0]["status"], "not_testable_channel_gap")
        self.assertEqual(evaluation["records"][0]["diagnostic_availability"], "not_testable_channel_gap")
        self.assertFalse(evaluation["physical_absence_proven"])
        self.assertEqual(self.y, original)

    def test_mask_must_cover_target_and_use_valid_numeric_values(self):
        metadata = self.metadata(transmittance=[1.0, 1.0])
        metadata["atmospheric_transmittance_mask"]["wavelength_um"] = [2.1, 2.2]
        validation = PG.atmospheric_correction_validation(1.9, metadata)
        self.assertFalse(validation["valid"])
        self.assertIn("atmospheric_mask_target_wavelength_coverage", validation["missing_evidence"])
        invalid = self.metadata(transmittance=[1.0, float("nan")])
        validation = PG.atmospheric_correction_validation(1.9, invalid)
        self.assertFalse(validation["valid"])
        self.assertIn("transmittance_axis_and_values_must_be_finite_numeric", validation["invalid_evidence"])


if __name__ == "__main__":
    unittest.main()
