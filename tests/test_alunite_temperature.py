#!/usr/bin/env python3
"""Regression controls for common-geometry alunite temperature replay."""
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import alunite_temperature as AT
import mechanism_audit as mechanism
import spectral_proposition_engine as SPE


class AluniteTemperatureRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.library = json.loads((ROOT / "sample_parse_library.json").read_text(encoding="utf-8"))
        cls.repository = SPE.OfficialRecordRepository(mechanism.CARD_DIR, ROOT / "usgs_splib07")
        cls.result = AT.evaluate_library(cls.library, cls.repository)

    def test_endmember_labels_and_targets_are_not_pooled(self):
        self.assertEqual(len(AT.TEMPERATURE_SERIES), 6)
        self.assertEqual(AT.selected_features(self.library, "Na", "alunite_1.77")[0]["temperature_C"], 150.0)
        self.assertEqual(len(AT.selected_features(self.library, "Na", "SO3_OH_2.17_complex")), 3)
        self.assertEqual(len(AT.selected_features(self.library, "K", "alunite_1.77")), 3)
        self.assertEqual(len(AT.selected_features(self.library, "K", "SO3_OH_2.17_complex")), 1)
        for trajectory in self.result["trajectories"]:
            self.assertIn(trajectory["endmember"], {"Na", "K"})
            self.assertNotEqual(trajectory["state"], "absolute_temperature_prediction")

    def test_fixed_interval_geometry_uses_upper_hull_and_dual_positions(self):
        x = [0.9 + index * 0.025 for index in range(9)]
        y = [1.0, 0.95, 0.9, 0.85, 0.8, 0.85, 0.9, 0.95, 1.0]
        result = AT.fixed_interval_band({"x": x, "y": y}, 0.9, 1.1, 1.0)
        self.assertEqual(result["status"], "ok")
        self.assertAlmostEqual(result["depth"], 0.2)
        self.assertEqual(result["CR_center_um"], 1.0)
        self.assertEqual(result["raw_center_um"], 1.0)
        self.assertEqual(result["continuum_method"], "upper_hull_v1")

    def test_common_windows_are_explicit_and_ordered(self):
        rows = AT.selected_features(self.library, "Na", "alunite_1.77")
        intersection = AT.common_window(rows, "intersection")
        union = AT.common_window(rows, "union")
        self.assertGreater(intersection[0], union[0])
        self.assertLess(intersection[1], union[1])

    def test_full_sensitivity_grid_has_observed_and_unresolved_targets(self):
        summary = self.result["summary"]
        self.assertEqual(summary["trajectories"], 72)
        self.assertEqual(summary["series_with_at_least_three_temperature_labels"], 3)
        self.assertEqual(summary["stable_direction_series"], 3)
        self.assertEqual(summary["unresolved_series_targets"], 1)
        self.assertEqual(summary["absolute_temperature_predictions"], 0)
        self.assertFalse(summary["independent_holdout_validation"])
        self.assertEqual(summary["writeback_eligible_objects"], 0)
        for series in self.result["series"]:
            if series["endmember"] == "Na":
                self.assertEqual(series["direction_counts"], {"increasing_with_temperature": 18})
                self.assertTrue(series["stable_direction_within_grid"])
            elif series["band_key"] == "alunite_1.77":
                self.assertEqual(series["direction_counts"], {"nonmonotonic": 18})
            else:
                self.assertEqual(series["available_trajectory_count"], 0)

    def test_default_common_geometry_preserves_observation_not_calibration(self):
        default = [
            row for row in self.result["trajectories"]
            if row.get("noise_multiplier") == 3.0 and row.get("center_tolerance_um") == 0.02
            and row.get("window_variant") == "intersection"
            and row.get("state") == "series_observation_available_for_review"
        ]
        self.assertEqual(len(default), 3)
        for row in default:
            self.assertFalse(row["temperature_prediction_performed"])
            self.assertFalse(row["independent_holdout_validation"])
            self.assertEqual(len(row["temperature_labels_C"]), 3)
            self.assertEqual(row["geometry_qualified_count"], 3)


if __name__ == "__main__":
    unittest.main()
