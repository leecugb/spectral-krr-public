#!/usr/bin/env python3
"""Regression for raw slope-break absorption-superposition reasoning."""
import copy
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import diagnostic_decision as DD
import fingerprint_knowledge_graph as FKG
import mechanism_audit as mechanism
import slope_break_reasoning as SBR
import spectral_proposition_engine as SPE


def relations():
    return {
        "F004": {
            "shoulder_uid": "F004", "relation_type": "absorption_band_superposition_slope_break",
            "breakpoint_um": 2.17, "parent_uid": "F001", "parent_center_um": 2.2060001,
            "parent_role": "existing_2p2um_composite_main_band",
            "parent_geometry_source": "current_card_F001_and_official_same_record",
            "local_cr_morphology_extremum_um": 2.1589999,
            "raw_wing_direction": "falling", "expected_slope_change": "right_abs_slope_increase",
            "flank_windows_um": [0.005, 0.01, 0.015, 0.02, 0.025, 0.03],
            "representative_flank_window_um": 0.01, "min_qualified_windows": 2,
            "superposition_component_attribution": "kaolinite",
            "main_superposed_component_attribution": "muscovite",
            "evidence_role": "direct_raw_spectral_morphology_of_absorption_band_superposition",
            "absolute_weakening_proven": False, "crystallinity_evaluated": False,
        },
        "F005": {
            "shoulder_uid": "F005", "relation_type": "absorption_band_superposition_slope_break",
            "breakpoint_um": 1.40, "parent_uid": None, "parent_center_um": 1.413,
            "parent_role": "same_record_1p4um_composite_main_band_without_feature_uid",
            "parent_geometry_source": "official_same_record_free_detection_no_new_uid",
            "local_cr_morphology_extremum_um": 1.387,
            "raw_wing_direction": "falling", "expected_slope_change": "right_abs_slope_increase",
            "flank_windows_um": [0.005, 0.01, 0.015, 0.02, 0.025, 0.03],
            "representative_flank_window_um": 0.01, "min_qualified_windows": 2,
            "superposition_component_attribution": "kaolinite",
            "main_superposed_component_attribution": "muscovite",
            "evidence_role": "direct_raw_spectral_morphology_of_absorption_band_superposition",
            "absolute_weakening_proven": False, "crystallinity_evaluated": False,
        },
    }


class SlopeBreakRegression(unittest.TestCase):
    def synthetic_sample(self):
        feature = {
            "uid": "F002", "feature_type": "band", "wavelength": 1.39,
            "polarity": "present", "sentence_ids": [], "status": "ok",
            "geometry_profile": SBR.PROFILE, "source": {"record": "R1"},
            "spectral_fingerprint": {"parts": [{"sensor": "synthetic", "left": 1.35, "right": 1.45}]},
            "slope_break_relation": {
                "shoulder_uid": "F002", "breakpoint_um": 1.40, "parent_uid": None,
                "parent_center_um": 1.50, "raw_wing_direction": "falling",
                "expected_slope_change": "right_abs_slope_increase",
                "flank_windows_um": [0.005, 0.01, 0.02], "min_qualified_windows": 2,
            },
            "vector": {},
        }
        parent = {"uid": "F001", "feature_type": "feature_region", "wavelength": 1.5, "polarity": "present", "sentence_ids": []}
        return {"entry": "synthetic_slope_break", "sentences": [], "features": [parent, feature]}

    def synthetic_curve(self, broken=True):
        x = [1.30 + 0.0025 * index for index in range(101)]
        y = []
        for value in x:
            if value <= 1.40:
                y.append(0.8 - (value - 1.30))
            else:
                base = 0.8 - (1.40 - 1.30)
                y.append(base - (2.0 if broken else 1.0) * (value - 1.40))
        return {"R1": {"sensor": "synthetic", "measurement": "AREF", "x": x, "y": y}}

    def test_synthetic_slope_break_supports_B_superposition_not_H(self):
        sample = self.synthetic_sample()
        feature = sample["features"][1]
        result = SBR.evaluate_feature(sample, feature, self.synthetic_curve())
        self.assertEqual(result["state"], "slope_break_superposition_observation_available_for_review")
        self.assertTrue(result["absorption_superposition_morphology_supported"])
        vector = result["representative_vector"]
        self.assertAlmostEqual(vector["left_slope_per_um"], -1.0)
        self.assertAlmostEqual(vector["right_slope_per_um"], -2.0)
        self.assertEqual(vector["breakpoint_um"], 1.40)
        self.assertFalse(result["mineral_identity_proven"])
        self.assertFalse(result["crystallinity_evaluated"])
        self.assertFalse(result["shoulder_depth_used_as_primary_evidence"])
        self.assertEqual(result["independent_evidence_count_increment"], 0)
        adapted = DD.presence_observation({"evaluation": {"state": result["state"]}, "H_state": "not_independently_evaluated"})
        self.assertEqual(adapted["state"], "satisfied")
        self.assertEqual(adapted["H_state"], "not_independently_evaluated")

    def test_linear_wing_and_cross_gap_do_not_create_superposition(self):
        sample = self.synthetic_sample()
        feature = sample["features"][1]
        linear = SBR.evaluate_feature(sample, feature, self.synthetic_curve(broken=False))
        self.assertEqual(linear["state"], "slope_break_superposition_unresolved_no_qualified_record")
        self.assertFalse(linear["absorption_superposition_morphology_supported"])
        curves = self.synthetic_curve()
        for index, value in enumerate(curves["R1"]["x"]):
            if 1.395 <= value <= 1.405:
                curves["R1"]["y"][index] = -1.23e34
        gap = SBR.evaluate_feature(sample, feature, curves)
        self.assertEqual(gap["records"][0]["status"], "not_testable_channel_gap")
        self.assertFalse(gap["physical_absence_proven"])

    def test_official_011_breakpoints_and_parent_contamination(self):
        library = json.loads((ROOT / "sample_parse_library.json").read_text(encoding="utf-8"))
        original = next(sample for sample in library["samples"] if sample["entry"] == "Kaol+Musc_intimate CU93-5C")
        sample = copy.deepcopy(original)
        features = {feature["uid"]: feature for feature in sample["features"]}
        for uid, relation in relations().items():
            features[uid]["geometry_profile"] = SBR.PROFILE
            features[uid]["slope_break_relation"] = relation
        repository = SPE.OfficialRecordRepository(mechanism.CARD_DIR, ROOT / "usgs_splib07")
        f004 = SPE.evaluate_feature(sample, features["F004"], repository, measurement_metadata={"acquisition_context": "laboratory"})
        self.assertEqual(f004["evaluation_method"], SBR.PROFILE)
        self.assertEqual(f004["evaluation"]["state"], "slope_break_superposition_observation_available_for_review")
        vector = f004["evaluation"]["representative_vector"]
        self.assertAlmostEqual(vector["left_slope_per_um"], -1.2567068503, places=6)
        self.assertAlmostEqual(vector["right_slope_per_um"], -1.5424758763, places=6)
        self.assertEqual(vector["parent_uid"], "F001")
        f005 = SPE.evaluate_feature(sample, features["F005"], repository, measurement_metadata={"acquisition_context": "laboratory"})
        self.assertEqual(f005["evaluation"]["state"], "slope_break_superposition_observation_available_for_review")
        vector = f005["evaluation"]["representative_vector"]
        self.assertAlmostEqual(vector["left_slope_per_um"], -2.1675088086, places=6)
        self.assertAlmostEqual(vector["right_slope_per_um"], -3.5208625976, places=6)
        self.assertIsNone(vector["parent_uid"])
        record = f005["evaluation"]["records"][0]
        self.assertGreaterEqual(record["qualified_window_count"], 2)
        self.assertTrue(any(row["state"] == "parent_main_contamination" for row in record["flank_windows"]))
        self.assertEqual(len(sample["features"]), len(original["features"]))
        self.assertFalse(f005["evaluation"]["crystallinity_evaluated"])
        self.assertFalse(f005["evaluation"]["absolute_weakening_proven"])
        self.assertEqual(f005["H_state"], "not_independently_evaluated")

    def test_current_r1152_card_uses_slope_break_profile_without_CR_vector_replacement(self):
        library = json.loads((ROOT / "sample_parse_library.json").read_text(encoding="utf-8"))
        # Source content and the new local edit sequence have separate revisions.
        self.assertGreaterEqual(library["version_control"]["source_revision"], 1152)
        sample = next(sample for sample in library["samples"] if sample["entry"] == "Kaol+Musc_intimate CU93-5C")
        self.assertEqual(len(sample["features"]), 5)
        self.assertIn("strong muscovite band is superimposed on a broader kaolinite band", sample["sentences"][0]["text"])
        features = {feature["uid"]: feature for feature in sample["features"]}
        repository = SPE.OfficialRecordRepository(mechanism.CARD_DIR, ROOT / "usgs_splib07")
        for uid, breakpoint in (("F004", 2.17), ("F005", 1.40)):
            feature = features[uid]
            self.assertEqual(feature["geometry_profile"], SBR.PROFILE)
            self.assertEqual(feature["slope_break_relation"]["breakpoint_um"], breakpoint)
            self.assertEqual(feature["slope_break_vector"]["method"], "raw_slope_break")
            self.assertEqual(feature["vector"]["method"], "endpoint_windows")
            self.assertIn("shoulder", feature["modifiers"])
            self.assertIn("slope_break", feature["modifiers"])
            self.assertEqual(feature["sentence_ids"], [])
            result = SPE.evaluate_feature(sample, feature, repository, measurement_metadata={"acquisition_context": "laboratory"})
            self.assertEqual(result["evaluation"]["state"], "slope_break_superposition_observation_available_for_review")
            self.assertEqual(result["evaluation"]["representative_vector"]["breakpoint_um"], breakpoint)
            self.assertEqual(result["H_state"], "not_independently_evaluated")
        self.assertEqual(features["F004"]["slope_break_relation"]["parent_uid"], "F001")
        self.assertIsNone(features["F005"]["slope_break_relation"]["parent_uid"])
        self.assertNotEqual(features["F001"].get("geometry_profile"), SBR.PROFILE)
        unknown = SPE.evaluate_feature(sample, features["F005"], repository)
        self.assertEqual(unknown["evaluation"]["state"], "unresolved_not_testable_acquisition_context_missing_or_unrecognized")
        self.assertEqual(unknown["evaluation"]["pre_availability_state"], "slope_break_superposition_observation_available_for_review")
        self.assertTrue(unknown["evaluation"]["unmasked_or_unverified_records_retained_for_diagnosis"])

    def test_f005_card_grid_is_more_conservative_than_official_full_grid(self):
        library = json.loads((ROOT / "sample_parse_library.json").read_text(encoding="utf-8"))
        sample = next(sample for sample in library["samples"] if sample["entry"] == "Kaol+Musc_intimate CU93-5C")
        feature = next(feature for feature in sample["features"] if feature["uid"] == "F005")
        metadata = {"acquisition_context": "laboratory"}
        card = SPE.evaluate_feature(sample, feature, SPE.CardRepository(mechanism.CARD_DIR), measurement_metadata=metadata)
        self.assertEqual(card["evaluation"]["state"], "slope_break_superposition_unresolved_no_qualified_record")
        self.assertEqual(card["evaluation"]["records"][0]["qualified_window_count"], 1)
        self.assertTrue(any(row["state"] == "insufficient_flank_points" for row in card["evaluation"]["records"][0]["flank_windows"]))
        official = SPE.evaluate_feature(sample, feature, SPE.OfficialRecordRepository(mechanism.CARD_DIR, ROOT / "usgs_splib07"), measurement_metadata=metadata)
        self.assertEqual(official["evaluation"]["state"], "slope_break_superposition_observation_available_for_review")
        self.assertEqual(official["evaluation"]["records"][0]["qualified_window_count"], 2)
        self.assertEqual(official["evaluation"]["representative_vector"], feature["slope_break_vector"])

    def test_curated_mechanism_links_preserve_no_uid_1p4_parent(self):
        library = json.loads((ROOT / "sample_parse_library.json").read_text(encoding="utf-8"))
        sample = next(sample for sample in library["samples"] if sample["entry"] == "Kaol+Musc_intimate CU93-5C")
        graph = FKG.build_sample_graph(sample)
        links = [edge for edge in graph["edges"] if edge.get("type") == "expert_given_mechanism_link"]
        self.assertTrue(any(edge.get("relation_type") == "raw_slope_break_direct_morphology_of_absorption_band_superposition" and edge["to"].endswith(":F004") for edge in links))
        self.assertTrue(any(edge.get("relation_type") == "raw_slope_break_direct_morphology_of_absorption_band_superposition" and edge["to"].endswith(":F005") and "1.413um" in edge["from"] for edge in links))
        self.assertFalse(any(edge["to"].endswith(":F005") and edge["from"].endswith(":F001") for edge in links))
        self.assertTrue(all(edge["independently_verified"] is False for edge in links))


if __name__ == "__main__":
    unittest.main()
