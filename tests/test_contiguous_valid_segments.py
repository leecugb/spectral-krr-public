#!/usr/bin/env python3
"""Regression for contiguous valid segments and per-record measurement scope."""
import json
import math
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "skills" / "spectral-features"))
import analyze as A
import clark_rules as CR
import mechanism_audit as mechanism
import spectral_proposition_engine as SPE
import spectral_semantics as SS


class ContiguousSegmentRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.library = json.loads((ROOT / "sample_parse_library.json").read_text(encoding="utf-8"))
        cls.repository = SPE.CardRepository(mechanism.CARD_DIR)

    def test_deleted_channels_create_explicit_valid_segments(self):
        x = [0.8 + 0.01 * index for index in range(41)]
        y = [0.5 + 0.01 * index for index in range(41)]
        for index, value in enumerate(x):
            if 0.99 - 1e-9 <= value <= 1.01 + 1e-9:
                y[index] = -1.23e34
        cx, cy, qa = A.clean_with_qa(x, y)
        self.assertEqual(len(qa["contiguous_segments"]), 2)
        self.assertEqual(qa["channel_gap_count"], 1)
        self.assertEqual(qa["channel_gaps"][0]["dropped_channel_count"], 3)
        self.assertEqual(qa["channel_gaps"][0]["reason"], "dropped_channel_interval")
        self.assertIsNone(A.contiguous_segment(qa, 0.97, 1.03))
        self.assertIsNotNone(A.contiguous_segment(qa, 0.87, 0.93))
        self.assertEqual(len(cx), len(cy))

    def test_anchored_band_never_bridges_deleted_channels(self):
        x = [0.8 + 0.005 * index for index in range(81)]
        y = [0.8 - 0.1 * math.exp(-((value - 1.0) / 0.015) ** 2) for value in x]
        for index, value in enumerate(x):
            if 0.99 <= value <= 1.01:
                y[index] = -1.23e34
        raw = {"sensor": "synthetic", "measurement": "AREF", "x": x, "y": y}
        blocked = SPE._anchored("R1", raw, 1.0, 3.0, 0.02)
        self.assertEqual(blocked["status"], "not_testable_channel_gap")
        self.assertEqual(blocked["diagnostic_availability"], "not_testable_channel_gap")
        self.assertEqual(blocked["depth"], 0.0)
        self.assertFalse(blocked["observation_qualified"])
        outside = SPE._anchored("R1", raw, 0.9, 3.0, 0.02)
        self.assertNotEqual(outside["status"], "not_testable_channel_gap")
        self.assertIsNotNone(outside["contiguous_segment"])
        self.assertEqual(outside["measurement"], "AREF")

    def test_gap_at_1p9_does_not_support_OH_only(self):
        x = [1.3 + 0.005 * index for index in range(141)]
        y = [1.0 - 0.1 * math.exp(-((value - 1.4) / 0.012) ** 2) for value in x]
        for index, value in enumerate(x):
            if 1.86 <= value <= 1.94:
                y[index] = -1.23e34
        records = CR._same_record_water_pair({
            "R1": {"sensor": "synthetic", "measurement": "AREF", "x": x, "y": y},
        })
        row = records[0]
        self.assertFalse(row["same_record_coverage"])
        self.assertFalse(row["hydroxyl_only_candidate"])
        self.assertFalse(row["physical_absence_proven"])
        self.assertEqual(row["components"]["1.9"]["status"], "not_testable_channel_gap")
        self.assertFalse(row["components"]["1.9"]["qualified_non_detection"])

    def test_fingerprint_shoulder_and_region_reject_cross_gap_geometry(self):
        x = [0.45 + 0.005 * index for index in range(41)]
        y = [0.7 + 0.08 * math.exp(-((value - 0.55) / 0.02) ** 2) for value in x]
        for index, value in enumerate(x):
            if 0.54 <= value <= 0.56:
                y[index] = -1.23e34
        feature = {
            "uid": "F001", "feature_type": "peak", "wavelength": 0.55,
            "polarity": "present", "sentence_ids": [],
            "source": {"record": "R1"},
            "spectral_fingerprint": {"parts": [{"sensor": "synthetic", "left": 0.50, "right": 0.60}]},
        }
        sample = {"entry": "synthetic_gap", "sentences": [], "features": [feature]}
        curves = {"R1": {"sensor": "synthetic", "measurement": "AREF", "x": x, "y": y}}
        shoulder = SPE.evaluate_fingerprint_endpoint_shoulder(feature, SS.build_packet(sample, feature), curves)
        self.assertEqual(shoulder["records"][0]["status"], "not_testable_channel_gap")
        self.assertFalse(shoulder["records"][0]["observation_qualified"])
        packet = {"source_proposition": {"target": {"interval": [0.50, 0.60]}, "feature_type": "region"}}
        region = SPE.evaluate_region(packet, curves)
        self.assertEqual(region["records"][0]["state"], "not_testable_channel_gap")
        self.assertEqual(region["state"], "region_unresolved_no_usable_coverage")
        self.assertTrue(region["contiguous_interval_enforced"])

    def test_real_cheatgrass_1p9_gap_is_not_global_minmax_coverage(self):
        sample = next(sample for sample in self.library["samples"] if sample["entry"] == "Cheatgrass ANPC1 field calib")
        feature = next(feature for feature in sample["features"] if feature["wavelength"] == 1.9)
        result = SPE.evaluate_feature(sample, feature, self.repository)
        record = next(row for row in result["evaluation"]["records"] if row["record"] == feature["source"]["record"])
        self.assertEqual(record["status"], "not_testable_channel_gap")
        self.assertEqual(record["diagnostic_availability"], "not_testable_channel_gap")
        self.assertFalse(record["observation_qualified"])
        self.assertGreater(record["input_qa"]["channel_gap_count"], 0)
        self.assertFalse(result["evaluation"]["physical_absence_proven"])

    def test_card_repository_preserves_measurement_and_collapses_only_identical_duplicates(self):
        resolved = self.repository.curves("Alunite0.35K+.65Na CU91-217H")
        record = "splib07a_Alunite0.35K+.65Na_CU91-217H_ASDFRb_AREF.txt"
        self.assertEqual(resolved["curves"][record]["measurement"], "AREF")
        self.assertEqual(resolved["duplicate_identical_records_collapsed"], [record])
        rref = self.repository.curves("Muscovite+Chlorite CU91-253D")
        self.assertTrue(all(curve["measurement"] == "RREF" for curve in rref["curves"].values()))

    def test_official_repository_rechecks_card_no_coverage_without_writeback(self):
        feature = {
            "uid": "F001", "feature_type": "band", "wavelength": 2.2,
            "polarity": "present", "sentence_ids": ["S01"], "status": "no_spectrum_coverage",
        }
        sample = {
            "entry": "synthetic_official_recheck",
            "sentences": [{"id": "S01", "text": "2.2 micron band"}],
            "features": [feature],
        }
        x = [2.1 + 0.001 * index for index in range(201)]
        y = [0.8 - 0.1 * math.exp(-((value - 2.2) / 0.015) ** 2) for value in x]

        class OfficialLikeRepository:
            source_basis = SPE.OfficialRecordRepository.source_basis
            def curves(self, entry):
                return {"card": "synthetic", "curves": {"R1": {"sensor": "ASDNG", "measurement": "AREF", "x": x, "y": y}}}

        class CardOnlyRepository:
            def curves(self, entry):
                raise AssertionError("card passthrough must not request curves")

        passthrough = SPE.evaluate_feature(sample, feature, CardOnlyRepository())
        self.assertEqual(passthrough["evaluation"]["state"], "not_evaluable_no_spectrum_coverage")
        rechecked = SPE.evaluate_feature(sample, feature, OfficialLikeRepository())
        self.assertTrue(rechecked["evaluation"]["card_no_spectrum_coverage_rechecked_on_official_record"])
        self.assertFalse(rechecked["evaluation"]["card_scientific_status_modified"])
        self.assertNotEqual(rechecked["evaluation"]["state"], "not_evaluable_no_spectrum_coverage")
        self.assertEqual(rechecked["evaluation"]["records"][0]["measurement"], "AREF")
        self.assertFalse(rechecked["writeback_eligible"])
        same_source = SPE.evaluate_feature(sample, dict(feature, source={"record": "R1"}), OfficialLikeRepository())
        self.assertIn(same_source["evaluation"]["state"], {"support_on_qualified_record", "weak_support_on_qualified_record"})
        self.assertTrue(same_source["evaluation"]["declared_source_record_qualified"])
        other_source = SPE.evaluate_feature(sample, dict(feature, source={"record": "R0"}), OfficialLikeRepository())
        self.assertEqual(other_source["evaluation"]["state"], "unresolved_declared_source_record_no_qualified_observation")
        self.assertFalse(other_source["evaluation"]["declared_source_record_qualified"])
        self.assertTrue(other_source["evaluation"]["other_record_qualified_observations_retained"])
        self.assertFalse(other_source["evaluation"]["physical_absence_proven"])


if __name__ == "__main__":
    unittest.main()
