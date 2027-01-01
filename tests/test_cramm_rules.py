#!/usr/bin/env python3
"""Regression tests for the bounded CRAMM window-candidate layer."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import cramm_rules as C


class CrammRuleRegression(unittest.TestCase):
    def setUp(self):
        self.rules = {
            "candidate": {
                "diagnostic_features": [
                    {"continuum_endpoints": [1.0, 1.1, 1.2, 1.3], "feature_weight": 0.7},
                    {"continuum_endpoints": [2.0, 2.1, 2.2, 2.3], "feature_weight": 0.3},
                ],
                "not_absolute_features": [{"continuum_endpoints": [0.4, 0.5, 0.6, 0.7]}],
                "weighted_constraints": {"min_weighted_fit": 0.5},
                "max_depth_ratio_feat1_over_feat0": 1.5,
            }
        }

    def test_partial_match_is_not_full_rule_evaluation(self):
        bands = [{"center": 1.15, "status": "ok", "depth": 0.02, "endpoints": [1.1, 1.2]}]
        result = C.match_rules(bands, self.rules)[0]
        self.assertEqual(result["candidate_state"], "partial_window_candidate")
        self.assertEqual(result["unmatched_windows"], [(2.1, 2.2)])
        self.assertEqual(result["evaluation_scope"], "center_window_overlap_only")
        self.assertFalse(result["negative_features_evaluated"])
        self.assertFalse(result["depth_ratio_constraint_evaluated"])
        self.assertFalse(result["mineral_attribution_accuracy_established"])

    def test_all_window_match_still_requires_full_fit(self):
        bands = [
            {"center": 1.15, "status": "ok", "depth": 0.02, "endpoints": [1.1, 1.2]},
            {"center": 2.15, "status": "ok", "depth": 0.03, "endpoints": [2.1, 2.2]},
        ]
        result = C.match_rules(bands, self.rules)[0]
        self.assertEqual(result["candidate_state"], "all_windows_matched_pending_full_rule_fit")
        self.assertEqual(result["weighted_score"], 1.0)
        self.assertEqual(result["score_semantics"], "weighted_window_coverage_not_posterior")
        self.assertFalse(result["continuum_fit_and_depth_evaluated"])

    def test_no_band_means_no_candidate(self):
        self.assertEqual(C.match_rules([], self.rules), [])
        bands = [{"center": 0.8, "status": "noise_level", "depth": 0.001, "endpoints": [0.7, 0.9]}]
        self.assertEqual(C.match_rules(bands, self.rules), [])

    def test_rule_windows_use_inner_absorption_interval(self):
        rule = self.rules["candidate"]
        windows = C.rule_windows(rule)
        self.assertEqual(windows[0]["window"], (1.1, 1.2))
        self.assertEqual(windows[0]["full"], (1.0, 1.1, 1.2, 1.3))


if __name__ == "__main__":
    unittest.main()
