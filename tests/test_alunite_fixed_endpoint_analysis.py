#!/usr/bin/env python3
"""Offline controls for exact-endpoint alunite linear-continuum analysis."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import alunite_fixed_endpoint_analysis as AF


class FixedEndpointRegression(unittest.TestCase):
    def test_exact_endpoint_interpolation_and_v_band(self):
        # Neither exact continuum endpoint is a sampled channel.
        left, right = AF.INTERVALS["OH_1.47"]
        x = [1.44, 1.46, 1.47, 1.48, 1.49, 1.50, 1.52]
        y = [1.0, 0.95, 0.9, 0.8, 0.9, 0.95, 1.0]
        record = object()
        lib = type("Lib", (), {"load": lambda self, rec: type("Spec", (), {
            "wavelength": x, "reflectance": y,
        })()})()
        result = AF.interval_measurement(record, lib, "OH_1.47")
        self.assertEqual(result["point_count"], 7)
        self.assertAlmostEqual(result["continuum_left_reflectance"], 0.9625)
        self.assertAlmostEqual(result["continuum_right_reflectance"], 0.97925)
        self.assertEqual(result["continuum_method"], "linear_endpoint_exact_interpolation")

    def test_absorption_wavelength_uses_raw_minimum_parabola(self):
        left, right = AF.INTERVALS["alunite_1.77"]
        x = [1.68, 1.70, 1.72, 1.74, 1.76, 1.78, 1.80, 1.82]
        # True raw vertex is 1.753 µm, between sampled channels.
        y = [(value - 1.753) ** 2 + 0.8 for value in x]
        record = object()
        lib = type("Lib", (), {"load": lambda self, rec: type("Spec", (), {
            "wavelength": x, "reflectance": y,
        })()})()
        result = AF.interval_measurement(record, lib, "alunite_1.77")
        self.assertAlmostEqual(result["absorption_wavelength_nm"], 1753.0, places=6)
        self.assertAlmostEqual(result["absorption_wavelength_nm"], result["raw_center_nm"], places=8)
        self.assertEqual(result["absorption_wavelength_source"],
                         "raw_minimum_with_one_neighbor_each_side_parabola")

    def test_symmetric_band_depth_and_center(self):
        left, right = AF.INTERVALS["alunite_1.77"]
        x = [left + (right - left) * i / 20 for i in range(21)]
        y = [1.0 - 0.2 * (1.0 - ((value - (left + right) / 2) / ((right - left) / 2)) ** 2)
             for value in x]
        record = object()
        lib = type("Lib", (), {"load": lambda self, rec: type("Spec", (), {
            "wavelength": x, "reflectance": y,
        })()})()
        result = AF.interval_measurement(record, lib, "alunite_1.77")
        self.assertEqual(result["state"], "ok")
        self.assertAlmostEqual(result["CR_depth"], 0.2, places=8)
        self.assertAlmostEqual(result["CR_center_nm"], (left + right) * 500, places=5)
        self.assertEqual(result["continuum_method"], "linear_endpoint_exact_interpolation")

    def test_endpoint_minimum_is_not_a_qualified_band(self):
        left, right = AF.INTERVALS["alunite_2.32"]
        x = [left + (right - left) * i / 20 for i in range(21)]
        y = list(range(20, -1, -1))
        record = object()
        lib = type("Lib", (), {"load": lambda self, rec: type("Spec", (), {
            "wavelength": x, "reflectance": y,
        })()})()
        result = AF.interval_measurement(record, lib, "alunite_2.32")
        self.assertNotEqual(result["state"], "ok")
        self.assertTrue(result["edge_pinned"] or not result["reliable"])
        self.assertFalse(result["signal_qualified"])

    def test_missing_coverage_fails_closed(self):
        record = object()
        lib = type("Lib", (), {"load": lambda self, rec: type("Spec", (), {
            "wavelength": [0.4, 0.5, 0.6], "reflectance": [1.0, 1.0, 1.0],
        })()})()
        result = AF.interval_measurement(record, lib, "OH_1.47")
        self.assertEqual(result["state"], "insufficient_spectrum_coverage")
        self.assertEqual(result["raw_state"], "raw_not_evaluated")
        self.assertIsNone(result["absorption_wavelength_nm"])
        self.assertFalse(result["signal_qualified"])

    def test_cr_success_does_not_hide_raw_endpoint_minimum(self):
        left, right = AF.INTERVALS["alunite_1.77"]
        x = [left + (right - left) * i / 20 for i in range(21)]
        # Raw reflectance falls throughout, while the endpoint-ratio continuum
        # leaves an interior CR minimum. Raw must remain explicitly unresolved.
        y = [1.0 - 0.9 * i / 20 + 0.4 * (i / 20) ** 2 for i in range(21)]
        record = object()
        lib = type("Lib", (), {"load": lambda self, rec: type("Spec", (), {
            "wavelength": x, "reflectance": y,
        })()})()
        result = AF.interval_measurement(record, lib, "alunite_1.77")
        self.assertTrue(result["reliable"])
        self.assertFalse(result["raw_reliable"])
        self.assertTrue(result["raw_edge_pinned"])
        self.assertEqual(result["state"], "partial_raw_review")
        self.assertEqual(result["raw_state"], "raw_edge_pinned_review")

    def test_interval_contract_is_exact(self):
        self.assertEqual(AF.INTERVALS["OH_1.47"], (1.4550, 1.5117))
        self.assertEqual(AF.INTERVALS["alunite_1.77"], (1.68975, 1.81137))
        self.assertEqual(AF.INTERVALS["alunite_2.32"], (2.29185, 2.35751))


if __name__ == "__main__":
    unittest.main()
