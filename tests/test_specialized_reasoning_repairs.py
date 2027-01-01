#!/usr/bin/env python3
"""Regression for specialized CO/JD/IFR reasoning repairs."""
import copy
import json
import math
from pathlib import Path
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import chalcedony_opal as CO
import illite_fe_rich as IFR
import jarosite_defect as JD
import mechanism_audit as mechanism
import spectral_proposition_engine as SPE
import spectral_semantics as SS


class SpecializedReasoningRepairRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.library = json.loads((ROOT / "sample_parse_library.json").read_text(encoding="utf-8"))
        cls.repository = SPE.OfficialRecordRepository(mechanism.CARD_DIR, ROOT / "usgs_splib07")

    def sample(self, entry):
        return next(sample for sample in self.library["samples"] if sample["entry"] == entry)

    def test_CO_and_JD_nonpositive_candidate_returns_unresolved_not_TypeError(self):
        x = [1.35 + 0.001 * index for index in range(201)]
        y = [0.8 - 0.1 * math.exp(-((value - 1.4211) / 0.01) ** 2) for value in x]
        for index, value in enumerate(x):
            if 1.435 <= value <= 1.485:
                y[index] = 0.0
        packet = {"source_proposition": {"target": {"wavelength": 1.4211}}, "measured_observation": {"source": {"record": "R1"}}}
        result = CO.evaluate_shoulder_significance(packet, {"R1": {"sensor": "synthetic", "x": x, "y": y}})
        self.assertEqual(result["state"], "shoulder_unresolved_no_qualified_record")
        self.assertFalse(any(row["observation_qualified"] for row in result["records"]))
        x = [1.85 + 0.001 * index for index in range(201)]
        y = [0.8 - 0.1 * math.exp(-((value - 1.93) / 0.01) ** 2) for value in x]
        for index, value in enumerate(x):
            if 1.945 <= value <= 1.995:
                y[index] = 0.0
        packet = {"source_proposition": {"target": {"wavelength": 1.93}}, "measured_observation": {"source": {"record": "R1"}}}
        result = JD.evaluate_shoulder(packet, {"R1": {"sensor": "synthetic", "x": x, "y": y}})
        self.assertNotEqual(result["state"], "shoulder_detected_candidate_requires_review")
        self.assertFalse(any(row["observation_qualified"] for row in result["records"]))

    def test_CO_gap_cannot_be_bridged_and_remote_downgrades_special_H(self):
        sample = self.sample(CO.ENTRY)
        feature = next(feature for feature in sample["features"] if feature["uid"] == CO.FEATURE_UID)
        packet = SS.build_packet(sample, feature)
        record = feature["source"]["record"]
        raw = copy.deepcopy(self.repository.curves(CO.ENTRY)["curves"][record])
        for index, value in enumerate(raw["x"]):
            if 1.464 <= value <= 1.474:
                raw["y"][index] = float("nan")
        result = CO.evaluate_shoulder_significance(packet, {record: raw})
        self.assertNotEqual(result["state"], "shoulder_detected_candidate_requires_review")
        self.assertFalse(any(row["observation_qualified"] for row in result["records"]))
        self.assertTrue(any(candidate.get("diagnostic_availability") == "not_testable_channel_gap" for row in result["records"] for candidate in row["candidates"]))
        remote = SPE.evaluate_feature(sample, feature, self.repository, measurement_metadata={"acquisition_context": "earth_atmosphere_remote"})
        self.assertEqual(remote["evaluation"]["state"], "unresolved_not_testable_atmospheric_window")
        self.assertEqual(remote["evaluation"]["H_state"], "not_independently_evaluated")
        self.assertEqual(remote["evaluation"]["pre_availability_H_state"], "opal_low_content_or_below_reliable_detection_candidate")

    def test_IFR_noise_multiplier_gap_and_masked_curve_path(self):
        sample = self.sample(IFR.ENTRY)
        default = IFR.evaluate_shoulder(sample, self.repository)
        high = IFR.evaluate_shoulder(sample, self.repository, noise_multiplier=1000.0)
        self.assertNotEqual(high["state"], default["state"])
        self.assertEqual(high["state"], "shoulder_not_significant_below_threshold")
        self.assertFalse(high["records"][0]["observation_qualified"])
        record = sample["features"][0]["source"]["record"]
        parent = next(feature for feature in sample["features"] if feature["uid"] == IFR.PARENT_UID)
        record = parent["source"]["record"]
        raw = copy.deepcopy(self.repository.curves(IFR.ENTRY)["curves"][record])
        for index, value in enumerate(raw["x"]):
            if 2.240 <= value <= 2.248:
                raw["y"][index] = float("nan")
        gap = IFR.evaluate_shoulder(sample, self.repository, curves={record: raw})
        self.assertEqual(gap["state"], "shoulder_unresolved_parent_or_component_geometry")
        self.assertFalse(gap["records"][0]["observation_qualified"])
        self.assertTrue(gap["records"][0]["diagnostic_availability"].startswith("not_testable_"))
        clean_raw = self.repository.curves(IFR.ENTRY)["curves"][record]
        blocked = mock.Mock()
        blocked.curves.side_effect = AssertionError("masked curves must not re-read repository")
        passthrough = IFR.evaluate_shoulder(sample, blocked, curves={record: clean_raw})
        self.assertIn(passthrough["state"], {"shoulder_detected_candidate", "shoulder_CR_structure_present_raw_endpoint_limited", "shoulder_not_significant_below_threshold"})


if __name__ == "__main__":
    unittest.main()
