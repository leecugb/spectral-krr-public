#!/usr/bin/env python3
"""Sparse-window geometry guards used by full-corpus evaluation."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "skills" / "spectral-features"))
import analyze as A
import spectral_proposition_engine as SPE


class SparseGeometryGuardTests(unittest.TestCase):
    def test_anchored_band_returns_unresolved_for_degenerate_local_window(self):
        result = A.anchored_band([1.0, 1.2], [1.0, 0.8], 1.0, 0.003)
        self.assertEqual(result["status"], "geometry_unresolved_insufficient_unique_wavelengths")
        self.assertFalse(result["position_compatible"])
        self.assertIsNone(result["center"])

    def test_native_anchored_record_does_not_divide_by_zero(self):
        raw = {"sensor": "SYNTHETIC", "x": [0.9, 1.0, 1.2], "y": [1.0, 0.9, 0.8]}
        result = SPE._anchored("R1", raw, 1.0, 3.0, 0.02)
        self.assertEqual(result["status"], "geometry_unresolved_insufficient_unique_wavelengths")
        self.assertFalse(result["position_compatible"])
        self.assertFalse(result["observation_qualified"])


if __name__ == "__main__":
    unittest.main()
