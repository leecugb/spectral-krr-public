#!/usr/bin/env python3
"""Regression tests for the independent CRAMM rule-fit evaluator."""
from pathlib import Path
import sys
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import cramm_rule_fit as CRF


class CrammRuleFitRegression(unittest.TestCase):
    def setUp(self):
        self.wl = np.array([1.0, 2.0, 3.0, 4.0])
        self.reference = np.array([1.0, 2.0, 4.0, 8.0])
        self.feature = {
            "continuum_endpoints": [1.0, 1.0, 4.0, 4.0],
            "continuum_constraints": None,
            "feature_weight": 1.0,
            "fit_constraint": None,
            "depth_constraints": [None, None],
        }

    def test_fit_recovers_scale_and_r2(self):
        scaled_con_spectrum = np.array([1.0, 4.0 / 3.0, 19.0 / 6.0, 8.0])
        result = CRF.evaluate_feature(scaled_con_spectrum, self.reference, self.wl, self.feature)
        self.assertTrue(result["accepted"])
        self.assertAlmostEqual(result["k0"], 1.5)
        self.assertAlmostEqual(result["k1"], -0.5)
        self.assertAlmostEqual(result["r2"], 1.0)

    def test_rule_candidate_has_fit_not_accuracy(self):
        rule = {
            "diagnostic_features": [self.feature],
            "not_absolute_features": [],
            "not_relative_features": [],
            "weighted_constraints": {},
        }
        result = CRF.evaluate_rule(self.reference, self.reference, self.wl, rule, "synthetic")
        self.assertEqual(result["state"], "rule_fit_candidate")
        self.assertGreater(result["fit"], 0)
        self.assertFalse(result["mineral_attribution_accuracy_established"])
        self.assertFalse(result["writeback_eligible"])

    def test_negative_reference_missing_fails_closed(self):
        rule = {
            "diagnostic_features": [self.feature],
            "not_absolute_features": [{
                "continuum_endpoints": self.feature["continuum_endpoints"],
                "reflectance_record": "missing",
                "fit_constraint": 0,
                "absolute_depth_constraint": 0,
            }],
            "weighted_constraints": {},
        }
        result = CRF.evaluate_rule(self.reference, self.reference, self.wl, rule, "synthetic")
        self.assertEqual(result["state"], "rule_unresolved_negative_reference")

    def test_depth_ratio_rejection_uses_raw_components(self):
        rule = {
            "diagnostic_features": [self.feature, dict(self.feature)],
            "max_depth_ratio_feat1_over_feat0": 0.5,
            "weighted_constraints": {},
        }
        result = CRF.evaluate_rule(self.reference, self.reference, self.wl, rule, "synthetic")
        self.assertEqual(result["state"], "rule_rejected")
        self.assertEqual(result["rejection_reason"], "depth_ratio_constraint")
        self.assertAlmostEqual(result["raw_depth_ratio"], 1.0)

    def test_weighted_threshold_is_not_probability(self):
        rule = {
            "diagnostic_features": [self.feature],
            "weighted_constraints": {"min_weighted_fit": 999.0},
        }
        result = CRF.evaluate_rule(self.reference, self.reference, self.wl, rule, "synthetic")
        self.assertEqual(result["state"], "rule_rejected")
        self.assertEqual(result["rejection_reason"], "min_weighted_fit")
        self.assertIsNone(result["fit"])

    def test_rule_set_retains_rejection_reasons(self):
        accepted = {"diagnostic_features": [self.feature], "weighted_constraints": {}}
        rejected = {"diagnostic_features": [self.feature], "weighted_constraints": {"min_weighted_fit": 999.0}}
        result = CRF.evaluate_rule_set(
            self.reference, self.wl, {"accepted": accepted, "rejected": rejected},
            {"accepted": self.reference, "rejected": self.reference},
        )
        self.assertEqual(result["candidate_count"], 1)
        self.assertEqual(result["rejections"], [{"rule": "rejected", "reason": "min_weighted_fit"}])

    def test_resampling_scale_is_explicitly_uncalibrated(self):
        bundle = {"grid": self.wl, "rule_names": ["synthetic"], "spectra": np.array([self.reference])}
        target = np.array([1.0, 1.5, 2.5, 4.0])
        reference_map, method, fwhm = CRF.prepare_reference_map(bundle, target, fwhm_scale=2.0)
        self.assertEqual(method, "gaussian_resample_estimated_sampling_fwhm")
        self.assertTrue(np.allclose(fwhm, 2.0))
        self.assertIn("synthetic", reference_map)

    def test_residual_metrics_and_structure_veto(self):
        result = CRF.evaluate_feature(self.reference, self.reference, self.wl, dict(self.feature, residual_max_abs=0.0))
        self.assertFalse(result["accepted"])
        self.assertEqual(result["reason"], "residual_structure_constraint")
        self.assertEqual(result["residual_degrees_of_freedom"], 2)
        self.assertTrue(result["low_dof_review_required"])
        allowed = CRF.evaluate_feature(self.reference, self.reference, self.wl, dict(self.feature, residual_max_abs=1.0))
        self.assertTrue(allowed["accepted"])
        self.assertLess(allowed["residual_max_abs"], 1e-12)

    def test_nonfinite_residual_with_declared_limit_fails_closed(self):
        from unittest import mock
        with mock.patch.object(
            CRF, "fit_r2_depth",
            return_value=(0.99, 0.25, 1.2, 0.1, float("nan"), float("nan"), 2),
        ):
            result = CRF.evaluate_feature(
                self.reference, self.reference, self.wl,
                dict(self.feature, residual_max_abs=0.05),
            )
            self.assertFalse(result["accepted"])
            self.assertEqual(result["reason"], "residual_structure_unavailable")
            # Without a residual limit declared, NaN residual does not add a residual veto.
            unconstrained = CRF.evaluate_feature(self.reference, self.reference, self.wl, self.feature)
            self.assertTrue(unconstrained["accepted"])

    def test_malformed_residual_limit_direct_call_fails_closed(self):
        for bad in (float("nan"), float("inf"), -0.01, True, "0.1"):
            with self.subTest(limit=bad):
                result = CRF.evaluate_feature(
                    self.reference, self.reference, self.wl,
                    dict(self.feature, residual_max_abs=bad),
                )
                self.assertFalse(result["accepted"])
                self.assertEqual(result["reason"], "invalid_residual_max_abs")


if __name__ == "__main__":
    unittest.main()
