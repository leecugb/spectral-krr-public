#!/usr/bin/env python3
"""Offline controls for the USGS alunite candidate-modeling workflow."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import alunite_usgs_modeling as AM


class AluniteUSGSModelingRegression(unittest.TestCase):
    def test_labels_are_explicit_and_not_measurements(self):
        self.assertEqual(AM.label_composition("Alunite_RES10_NA56%_Syn_450C"), 0.56)
        self.assertEqual(AM.label_composition("Alunite0.66K+.34Na_CU91-217A"), 0.34)
        self.assertEqual(AM.label_composition("Alunite_GDS95_Na_Syn_(150C)"), 1.0)
        self.assertEqual(AM.label_composition("Alunite_GDS97_K_Syn_(150C)"), 0.0)
        self.assertIsNone(AM.label_composition("Alunite_HS295"))

    def test_archive_text_conflict_is_retained(self):
        result = AM.composition_note(
            "Alunite0.66K+.34Na_CU91-217A",
            "COMPOSITION_DISCUSSION: XRF indicated 0.176XNa composition.",
        )
        self.assertTrue(result["possible_conflict"])
        self.assertEqual(result["archive_text_XNa"], 0.176)
        self.assertEqual(result["label_Na_fraction"], 0.34)

    def test_protocols_are_explicit(self):
        for protocol in AM.PROTOCOLS.values():
            window, valid = protocol["window"], protocol["valid"]
            self.assertLess(window[0], window[1])
            self.assertLess(valid[0], valid[1])
            self.assertLessEqual(window[0], valid[0])
            self.assertLessEqual(valid[1], window[1])

    def test_qc_separates_raw_CR_and_depth(self):
        measurement = {
            "raw_center_nm": 1.0, "CR_center_nm": 1.1, "CR_depth": 0.01,
            "raw_reliable": False, "raw_edge_pinned": False,
            "reliable": True, "edge_pinned": False, "signal_qualified": False,
        }
        self.assertIsNone(AM.qualified_parameter(measurement, "raw_center_nm"))
        self.assertEqual(AM.qualified_parameter(measurement, "CR_center_nm"), 1.1)
        self.assertIsNone(AM.qualified_parameter(measurement, "CR_depth"))
        measurement["raw_reliable"] = True
        measurement["raw_edge_pinned"] = True
        self.assertIsNone(AM.qualified_parameter(measurement, "raw_center_nm"))

    def test_candidate_model_is_not_promotion(self):
        rows = []
        for index, label in enumerate((0.0, 0.56, 0.78, 1.0)):
            value = label / 2.0
            rows.append({
                "sample_id": str(index), "Na_label_fraction": label,
                "measurements": {"alunite_1.77": {
                    "CR_center_nm": value, "reliable": True, "edge_pinned": False,
                    "signal_qualified": True, "raw_reliable": True, "raw_edge_pinned": False,
                }},
            })
        result = AM.candidate_model("synthetic", rows, "CR_center_nm", "alunite_1.77")
        self.assertEqual(result["fit"]["state"], "identified")
        self.assertAlmostEqual(result["fit"]["coefficients"][0], 2.0, places=8)
        self.assertAlmostEqual(result["fit"]["coefficients"][1], 0.0, places=8)
        self.assertAlmostEqual(result["loo"]["rmse"], 0.0, places=8)
        self.assertFalse(result["independent_external_validation"])
        self.assertFalse(result["writeback_eligible"])
        insufficient = AM.candidate_model("two", rows[:2], "CR_center_nm", "alunite_1.77")
        self.assertEqual(insufficient["state"], "not_identifiable_insufficient_points")

    def test_temperature_direction_preserves_missing(self):
        self.assertEqual(AM.direction([1.0, 2.0, 3.0]), "increasing")
        self.assertEqual(AM.direction([3.0, 2.0, 1.0]), "decreasing")
        self.assertEqual(AM.direction([1.0, None, 2.0]), "unresolved_missing_parameter")
        self.assertEqual(AM.direction([1.0, 2.0, 1.0]), "nonmonotonic")


if __name__ == "__main__":
    unittest.main()
