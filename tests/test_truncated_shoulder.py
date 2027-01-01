#!/usr/bin/env python3
"""Regression for alunite/dickite truncation-shoulder reasoning."""
import copy
import json
import math
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import fingerprint_knowledge_graph as FKG
import mechanism_audit as mechanism
import spectral_proposition_engine as SPE
import spectral_semantics as SS


class TruncatedShoulderRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.library = json.loads((ROOT / "sample_parse_library.json").read_text(encoding="utf-8"))
        cls.sample = next(sample for sample in cls.library["samples"] if sample["entry"] == "Alunite+Dickite  MV99-6-26b")
        cls.feature = next(feature for feature in cls.sample["features"] if feature["uid"] == "F008")

    def test_f008_uses_validated_truncation_shoulder_protocol(self):
        self.assertEqual(self.feature.get("geometry_profile"), "fingerprint_truncated_CR_shoulder_morphology_v1")
        relation = self.feature["truncation_relation"]
        self.assertEqual(relation["parent_uid"], "F003")
        self.assertEqual(relation["truncated_by_uid"], "F005")
        self.assertEqual(relation["shoulder_uid"], "F008")
        result = SPE.evaluate_feature(self.sample, self.feature, SPE.CardRepository(mechanism.CARD_DIR), measurement_metadata={"acquisition_context": "laboratory"})
        self.assertEqual(result["execution_type"], "fingerprint_truncated_CR_shoulder")
        self.assertEqual(result["evaluation_method"], "fingerprint_truncated_CR_shoulder_morphology_v1")
        self.assertEqual(result["evaluation"]["state"], "truncated_shoulder_observation_available_for_review")
        record = result["evaluation"]["records"][0]
        # The official full-record maximum is 1.427 µm; the card's decimated
        # display grid may move it by no more than one 0.002 µm sampling step.
        self.assertAlmostEqual(record["cr_morphology_max_pos"], 1.427, delta=0.0021)
        self.assertAlmostEqual(self.feature["vector"]["cr_morphology_max_pos"], 1.427)
        self.assertEqual(record["raw_monotonic_fraction"], 1.0)
        self.assertTrue(record["raw_max_at_endpoint"])
        self.assertFalse(record["independent_reflectance_peak_implied"])
        self.assertFalse(record["secondary_absorption_center_implied"])
        self.assertFalse(record["untruncated_member_physical_absence_proven"])
        self.assertTrue(result["evaluation"]["truncation_relation_validated"])
        self.assertTrue(record["local_shoulder_observation_qualified"])
        relation_geometry = record["relation_record_geometry"]
        self.assertTrue(relation_geometry["validated"])
        self.assertFalse(relation_geometry["parent_shoulder_overlap_required"])
        masker = next(row for row in relation_geometry["records"] if row["role"] == "masker")
        self.assertTrue(all(row["shoulder_interval_excluded_from_structure_check"] for row in masker["part_reviews"]))
        self.assertFalse(result["evaluation"]["mechanism_evaluated"])
        self.assertIsNone(self.feature.get("parent_uid"))

    def test_invalid_truncation_relation_fails_closed(self):
        feature = copy.deepcopy(self.feature)
        feature["truncation_relation"]["truncated_by_uid"] = "F999"
        result = SPE.evaluate_feature(self.sample, feature, SPE.CardRepository(mechanism.CARD_DIR))
        self.assertEqual(result["evaluation"]["state"], "truncated_shoulder_unresolved_relation_invalid")
        self.assertFalse(result["evaluation"]["mechanism_evaluated"])

    def test_local_shoulder_without_parent_masker_structure_is_unresolved(self):
        sample = copy.deepcopy(self.sample)
        feature = next(current for current in sample["features"] if current["uid"] == "F008")
        record = feature["source"]["record"]
        x = [1.30 + 0.002 * index for index in range(131)]
        y = [
            0.8 + (0.05 * math.exp(-((value - 1.427) / 0.006) ** 2) if 1.418 <= value <= 1.440 else 0.0)
            for value in x
        ]
        curves = {record: {"sensor": "ASDFR", "x": x, "y": y}}
        result = SPE.evaluate_fingerprint_truncated_shoulder(
            sample, feature, SS.build_packet(sample, feature), curves,
        )
        self.assertEqual(result["state"], "truncated_shoulder_unresolved_relation_record_geometry")
        self.assertFalse(result["truncation_relation_validated"])
        self.assertTrue(result["truncation_relation_schema_validated"])
        row = result["records"][0]
        self.assertTrue(row["local_shoulder_observation_qualified"])
        self.assertFalse(row["observation_qualified"])
        self.assertFalse(row["relation_record_geometry"]["validated"])
        self.assertFalse(row["relation_record_geometry"]["physical_absence_proven"])

    def test_truncation_mechanism_links_do_not_create_component_ownership(self):
        graph = FKG.build_sample_graph(self.sample)
        links = [edge for edge in graph["edges"] if edge.get("type") == "expert_given_mechanism_link"]
        self.assertIn("dickite_long_member_truncates_alunite_short_member", {edge["relation_type"] for edge in links})
        self.assertIn("truncation_produces_local_CR_shoulder_morphology", {edge["relation_type"] for edge in links})
        self.assertTrue(all(edge["independently_verified"] is False for edge in links))
        self.assertIsNone(self.feature.get("parent_uid"))
        self.assertFalse(self.feature.get("component_uids"))


if __name__ == "__main__":
    unittest.main()
