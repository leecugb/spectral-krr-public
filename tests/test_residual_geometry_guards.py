#!/usr/bin/env python3
"""Regression for residual edge-direction and MIR optical-context defects."""
import math
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import diagnostic_decision as DD
import physical_guards as PG
import spectral_proposition_engine as SPE


class ResidualGeometryRegression(unittest.TestCase):
    def edge_curve(self, spike=False):
        x = [0.35 + 0.005 * index for index in range(61)]
        y = [0.2 + 0.6 / (1.0 + math.exp(-(value - 0.45) / 0.008)) for value in x]
        if spike:
            for index, value in enumerate(x):
                if value >= 0.47:
                    y[index] -= 0.25
        return {"R1": {"sensor": "ASDFR", "measurement": "AREF", "x": x, "y": y}}

    def edge_packet(self):
        return {"source_proposition": {"target": {"wavelength": 0.45, "interval": [0.4, 0.6]}}}

    def test_opposing_dominant_slope_is_unresolved_not_a_qualified_edge(self):
        result = SPE.evaluate_edge(self.edge_packet(), self.edge_curve(spike=True), center_tolerance=0.05)
        record = result["records"][0]
        self.assertEqual(result["state"], "edge_unresolved_no_qualified_record")
        self.assertEqual(record["geometry_status_before_noise"], "geometry_unresolved_direction_competing_extreme")
        self.assertFalse(record["observation_qualified"])
        self.assertTrue(record["geometry"]["direction_competing_extreme"])
        self.assertEqual(record["geometry"]["dominant_slope_direction"], "falling")
        self.assertEqual(record["geometry"]["direction"], "rising")
        self.assertNotEqual(record["geometry"]["max_slope_wavelength"], record["geometry"]["absolute_max_slope_wavelength"])
        self.assertFalse(record["position_compatible"])

    def test_normal_rising_edge_remains_available(self):
        result = SPE.evaluate_edge(self.edge_packet(), self.edge_curve(spike=False), center_tolerance=0.05)
        self.assertEqual(result["state"], "edge_observation_available_for_review")
        geometry = result["records"][0]["geometry"]
        self.assertTrue(geometry["platform_direction_consistent_with_dominant_slope"])
        self.assertFalse(geometry["direction_competing_extreme"])

    def test_MIR_band_cannot_use_ordinary_VNIR_support_without_optical_context(self):
        feature = {"uid": "F001", "feature_type": "band", "wavelength": 7.0, "polarity": "present", "sentence_ids": ["S01"], "status": "ok"}
        sample = {"entry": "synthetic_MIR", "sentences": [{"id": "S01", "text": "7 micron feature"}], "features": [feature]}
        class Repository:
            def curves(self, entry):
                x = [6.8 + 0.001 * index for index in range(401)]
                y = [0.8 - 0.1 * math.exp(-((value - 7.0) / 0.015) ** 2) for value in x]
                return {"card": "synthetic", "curves": {"R1": {"sensor": "NIC4", "measurement": "RREF", "x": x, "y": y}}}
        result = SPE.evaluate_feature(sample, feature, Repository(), measurement_metadata={"acquisition_context": "laboratory"})
        evaluation = result["evaluation"]
        self.assertEqual(evaluation["state"], "unresolved_not_testable_MIR_optical_context")
        self.assertEqual(evaluation["pre_availability_state"], "support_on_qualified_record")
        self.assertTrue(evaluation["ordinary_VNIR_geometry_retained_for_diagnosis"])
        self.assertIn("complex_refractive_index_resonance", evaluation["availability_evidence_missing"])
        self.assertFalse(evaluation["physical_absence_proven"])
        self.assertEqual(result["H_state"], "not_independently_evaluated")
        self.assertEqual(DD.presence_observation(result)["state"], "evidence_missing")
        for feature_type in ("band", "peak", "feature_region", "edge"):
            guard = PG.restrahlen_scope(7.0, feature_type, {})
            self.assertEqual(guard["status"], "evidence_missing")
            self.assertEqual(guard["diagnostic_availability"], "not_testable_MIR_optical_context")
            self.assertFalse(guard["legacy_feature_type_alone_sufficient"])
        self.assertEqual(PG.restrahlen_scope(2.8, "band", {})["status"], "not_applicable")


if __name__ == "__main__":
    unittest.main()
