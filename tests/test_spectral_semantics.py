#!/usr/bin/env python3
"""Regression tests for four-layer spectral semantic projection."""
import copy
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import spectral_semantics as SS


class SemanticProjectionRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.library = json.loads((ROOT / "sample_parse_library.json").read_text(encoding="utf-8"))
        cls.output = SS.build_projection(cls.library)
        cls.packets = cls.output["semantic_packets"]
        cls.by_key = {(p["identity"]["entry"], p["identity"]["uid"]): p for p in cls.packets}

    def test_full_corpus_typed_projection(self):
        summary = self.output["summary"]
        features = [
            feature for sample in self.library["samples"] for feature in sample.get("features") or []
        ]
        self.assertEqual(summary["features"], len(features))
        self.assertEqual(summary["proposition_types"]["band_observation"], sum(feature.get("feature_type") == "band" for feature in features))
        self.assertEqual(summary["proposition_types"]["band_depth_ratio"], sum(feature.get("feature_type") == "ratio" for feature in features))
        self.assertEqual(summary["proposition_types"]["region_observation"], sum(feature.get("feature_type") == "feature_region" for feature in features))
        self.assertEqual(summary["polarity"]["absent"], sum(feature.get("polarity") == "absent" for feature in features))
        self.assertEqual(summary["source_anchored_features"], sum(bool(feature.get("sentence_ids")) for feature in features))
        self.assertEqual(summary["semantic_edges"], len(self.output["semantic_edges"]))

    def test_ratio_keeps_components_and_H_boundary(self):
        packet = self.by_key[("Vermiculite+ wt%amph. GDS", "F002")]
        self.assertEqual(packet["source_proposition"]["type"], "band_depth_ratio")
        parts = packet["measured_observation"]["fingerprint_parts"]
        self.assertEqual({part["role"] for part in parts}, {"depth_a", "depth_b"})
        self.assertEqual({part["source_uid"] for part in parts}, {"F001", "F003"})
        self.assertEqual(packet["evidence_relation"]["H_state"], "not_independently_evaluated")
        edges = [edge for edge in SS.build_edges(packet) if edge["type"] == "has_fingerprint_component"]
        self.assertEqual(len(edges), 2)

    def test_proposition_identity_is_stable_but_observation_is_versioned(self):
        sample = next(s for s in self.library["samples"] if s["entry"] == "Alunite RES-9 Summitv (400C)")
        feature = next(f for f in sample["features"] if f["uid"] == "F001")
        first = SS.build_packet(sample, feature)
        changed_feature = copy.deepcopy(feature)
        changed_feature["vector"] = dict(changed_feature.get("vector") or {}, depth=999)
        second = SS.build_packet(sample, changed_feature)
        self.assertEqual(first["identity"]["proposition_id"], second["identity"]["proposition_id"])
        self.assertNotEqual(first["identity"]["observation_id"], second["identity"]["observation_id"])
        self.assertEqual(first["source_proposition"]["expert_text_immutable"], second["source_proposition"]["expert_text_immutable"])

    def test_absence_is_not_converted_to_positive_or_negative_geometry(self):
        absent = [packet for packet in self.packets if packet["source_proposition"]["polarity"] == "absent"]
        self.assertEqual(len(absent), 14)
        self.assertTrue(all(packet["evidence_relation"]["state"] == "absence_claim_not_evaluated_by_current_projection" for packet in absent))
        self.assertTrue(all(packet["evidence_relation"]["unresolved_is_not_negative"] for packet in absent))

    def test_unresolved_geometry_is_not_qualified_negative(self):
        unresolved = [packet for packet in self.packets if packet["measured_observation"]["status"] == "geometry_unresolved" and packet["source_proposition"]["polarity"] != "absent"]
        self.assertTrue(unresolved)
        self.assertTrue(all(packet["evidence_relation"]["state"] == "B_unresolved_geometry" for packet in unresolved))
        self.assertTrue(all(packet["evidence_relation"]["H_state"] == "not_independently_evaluated" for packet in unresolved))

    def test_open_and_qualitative_regions_are_valid(self):
        lower = self.by_key[("Plywood GDS365 Fresh Pine", "F001")]
        self.assertEqual(lower["source_proposition"]["target"]["bounds"]["lower"], 1.1)
        self.assertTrue(lower["source_proposition"]["target"]["bounds"]["open_upper"])
        self.assertFalse(any(issue["code"] == "region_interval_invalid" for issue in lower["validation"]))
        qualitative = self.by_key[("Chlorite+Muscovite CU93-65A", "F004")]
        self.assertTrue(qualitative["source_proposition"]["target"]["bounds"]["qualitative"])
        self.assertFalse(any(issue["code"] == "region_interval_invalid" for issue in qualitative["validation"]))

    def test_review_queue_preserves_manual_features_without_incompleteness_claim(self):
        summary = self.output["summary"]
        expected_unanchored = sum(
            not feature.get("sentence_ids")
            for sample in self.library["samples"] for feature in sample.get("features") or []
        )
        self.assertEqual(summary["review_issue_types"], {
            "source_sentence_anchor_absent": expected_unanchored,
            "fingerprint_incomplete_on_ok_feature": 2,
        })
        incomplete = [item for item in self.output["review_queue"] if item["code"] == "fingerprint_incomplete_on_ok_feature"]
        self.assertEqual({(item["entry"], item["uid"]) for item in incomplete}, {
            ("Chlorite + Epidote + Calcite GDS312 - GDS314, GDS319", "F001"),
            ("Chlorite + Epidote + Calcite GDS312 - GDS314, GDS319", "F002"),
        })
        self.assertNotIn("region_interval_invalid", summary["review_issue_types"])
        self.assertTrue(all(packet["adjudication"]["writeback_eligible"] is False for packet in self.packets))
        self.assertTrue(all(packet["adjudication"]["computed_update_overwrites_source"] is False for packet in self.packets))

    def test_band_wavelength_validation_rejects_bool_and_nonfinite(self):
        sample, source_feature = next(
            (sample, feature)
            for sample in self.library["samples"] for feature in sample.get("features") or []
            if feature.get("feature_type") == "band"
        )
        for bad in (True, False, float("nan"), float("inf"), None, "2.2"):
            with self.subTest(wavelength=bad):
                feature = copy.deepcopy(source_feature)
                feature["wavelength"] = bad
                codes = [issue["code"] for issue in SS.build_packet(sample, feature)["validation"]]
                self.assertIn("band_target_missing", codes)
        for good in (2.2, 1):
            feature = copy.deepcopy(source_feature)
            feature["wavelength"] = good
            codes = [issue["code"] for issue in SS.build_packet(sample, feature)["validation"]]
            self.assertNotIn("band_target_missing", codes)

    def test_parent_shared_composite_member_is_not_unresolved_or_independent(self):
        sample = next(s for s in self.library["samples"] if s["entry"] == "Muscov+Jaros CU93-314 coating")
        source = next(f for f in sample["features"] if f["uid"] == "F001")
        feature = copy.deepcopy(source)
        feature["status"] = "composite_member_resolved"
        feature["parent_uid"] = "F003"
        feature["independent_scalar_approved"] = False
        packet = SS.build_packet(sample, feature)
        self.assertEqual(packet["evidence_relation"]["state"], "B_parent_shared_geometry_available_for_review")
        self.assertEqual(packet["structure_relation"]["parent_uid"], "F003")
        self.assertNotIn("composite_parent_missing", {issue["code"] for issue in packet["validation"]})
        feature["parent_uid"] = None
        invalid = SS.build_packet(sample, feature)
        self.assertEqual(invalid["evidence_relation"]["state"], "B_unresolved_parent_link_missing")
        self.assertIn("composite_parent_missing", {issue["code"] for issue in invalid["validation"]})

    def test_projection_is_deterministic(self):
        repeated = SS.build_projection(self.library)
        self.assertEqual(repeated, self.output)


if __name__ == "__main__":
    unittest.main()
