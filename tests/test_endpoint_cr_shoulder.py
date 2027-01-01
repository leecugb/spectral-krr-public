#!/usr/bin/env python3
"""Regression for adjudicated local-CR shoulder morphology versus true peaks."""
import json
import math
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import mechanism_audit as mechanism
import spectral_proposition_engine as SPE
from card_audit.B033_geometry import fingerprint_shoulder_geometry


class EndpointLinearCRShoulderRegression(unittest.TestCase):
    def test_synthetic_wing_is_morphology_not_independent_peak(self):
        x = [0.9 + 0.01 * index for index in range(31)]
        y = [0.2 + 0.2 * (value - 0.9) + 0.02 * math.exp(-((value - 1.05) / 0.08) ** 2) for value in x]
        vector = fingerprint_shoulder_geometry(x, y, 1.05, 0.9, 1.2)
        self.assertEqual(vector["method"], "local_CR_shoulder_morphology")
        self.assertGreaterEqual(vector["raw_monotonic_fraction"], 0.9)
        self.assertFalse(vector["independent_reflectance_peak_implied"])
        self.assertFalse(vector["secondary_absorption_center_implied"])

    def test_f010_uses_adjudicated_shoulder_protocol(self):
        library = json.loads((ROOT / "sample_parse_library.json").read_text(encoding="utf-8"))
        sample = next(sample for sample in library["samples"] if sample["entry"] == "Muscov+Jaros CU93-314 coating")
        feature = next(feature for feature in sample["features"] if feature["uid"] == "F010")
        self.assertEqual(feature.get("geometry_profile"), "fingerprint_endpoint_linear_CR_shoulder_morphology_v1")
        self.assertEqual(feature["feature_type"], "peak")
        self.assertNotEqual(feature.get("computed_semantic"), "geometry_unresolved")
        result = SPE.evaluate_feature(sample, feature, SPE.CardRepository(mechanism.CARD_DIR))
        self.assertEqual(result["execution_type"], "fingerprint_endpoint_linear_CR_shoulder")
        self.assertEqual(result["evaluation_method"], "fingerprint_endpoint_linear_CR_shoulder_morphology_v1")
        self.assertEqual(result["evaluation"]["state"], "shoulder_observation_available_for_review")
        record = result["evaluation"]["records"][0]
        self.assertAlmostEqual(record["cr_morphology_max_pos"], 1.0885)
        self.assertEqual(record["raw_monotonic_fraction"], 1.0)
        self.assertFalse(record["raw_local_peak_present"])
        self.assertTrue(record["observation_qualified"])
        self.assertFalse(record["independent_reflectance_peak_implied"])
        self.assertFalse(record["secondary_absorption_center_implied"])
        self.assertFalse(result["evaluation"]["mechanism_evaluated"])
        self.assertIsNone(feature.get("parent_uid"))

    def test_f009_peak_and_f010_shoulder_methods_remain_distinct(self):
        library = json.loads((ROOT / "sample_parse_library.json").read_text(encoding="utf-8"))
        repository = SPE.CardRepository(mechanism.CARD_DIR)
        peak_sample = next(sample for sample in library["samples"] if sample["entry"] == "Chlorite+Muscovite CU93-65A")
        peak = next(feature for feature in peak_sample["features"] if feature["uid"] == "F009")
        shoulder_sample = next(sample for sample in library["samples"] if sample["entry"] == "Muscov+Jaros CU93-314 coating")
        shoulder = next(feature for feature in shoulder_sample["features"] if feature["uid"] == "F010")
        peak_result = SPE.evaluate_feature(peak_sample, peak, repository)
        shoulder_result = SPE.evaluate_feature(shoulder_sample, shoulder, repository)
        self.assertEqual(peak_result["evaluation_method"], "fingerprint_endpoint_linear_CR_peak_v1")
        self.assertEqual(shoulder_result["evaluation_method"], "fingerprint_endpoint_linear_CR_shoulder_morphology_v1")
        self.assertNotEqual(peak_result["execution_type"], shoulder_result["execution_type"])


if __name__ == "__main__":
    unittest.main()
