#!/usr/bin/env python3
"""Regression controls for implicit-relation and counterfactual candidate coverage."""
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import chalcedony_opal as CO
import expert_rule_registry as ERR
import implicit_reasoning as IMF
import mechanism_audit as mechanism
import spectral_proposition_engine as SPE


class ImplicitReasoningRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.library = json.loads((ROOT / "sample_parse_library.json").read_text(encoding="utf-8"))
        cls.result = IMF.audit(cls.library)
        cls.candidates = {(row["entry"], row["sentence_id"]): row for row in cls.result["candidates"]}

    def test_every_sentence_is_covered_and_every_candidate_is_nonwriting(self):
        expected = sum(len(sample.get("sentences") or []) for sample in self.library["samples"])
        self.assertEqual(self.result["summary"]["sentences"], expected)
        self.assertEqual(len(self.result["coverage"]), expected)
        ids = [row["candidate_id"] for row in self.result["candidates"]]
        self.assertEqual(len(ids), len(set(ids)))
        for row in self.result["candidates"]:
            self.assertEqual(row["review_status"], "pending_expert_confirmation")
            self.assertFalse(row["independent_expert_validation"])
            self.assertFalse(row["writeback_eligible"])
            self.assertFalse(row["band_order_inferred_from_controls"])
            self.assertFalse(row["coexistence_model_inferred_from_controls"])

    def test_chalcedony_generates_parent_order_overlap_and_detection_questions(self):
        row = self.candidates[(CO.ENTRY, "S02")]
        self.assertEqual(row["observation_kind"], "shoulder")
        self.assertEqual(row["hypothesis_type"], "low_content_or_below_reliable_detection_candidate")
        self.assertIn("opal", row["phase_candidates"])
        self.assertIn(CO.PARENT_UID, {parent["uid"] for parent in row["parent_candidates"]})
        self.assertIn(CO.RULE_ID, row["existing_rule_links"])
        self.assertNotIn("coexistence_overlap_model", row["missing_links"])
        self.assertIn("detection_limit_calibration", row["missing_links"])
        self.assertIn("independent_phase_evidence", row["missing_links"])
        obligation_ids = {item["id"] for item in row["counterfactual_obligations"]}
        self.assertTrue({"parent_and_band_order", "coexistence_geometry", "detection_meaning", "competing_explanations", "reference_controls"} <= obligation_ids)

    def test_chalcedony_finds_positive_references_without_calling_them_gold(self):
        row = self.candidates[(CO.ENTRY, "S02")]
        entries = {control["entry"] for control in row["reference_controls"]}
        self.assertIn("Opalized Tuff CU00-15E", entries)
        self.assertIn("Hydrated Volcanic Glass CU01-4A", entries)
        self.assertTrue(all(control["control_type"] == "positive_reference_candidate_not_gold" for control in row["reference_controls"]))
        opalized = next(control for control in row["reference_controls"] if control["entry"] == "Opalized Tuff CU00-15E")
        self.assertEqual(opalized["phase_match_basis"], "same_sample_context_phase_candidate")

    def test_per_feature_output_exposes_counterfactual_coverage(self):
        sample = next(sample for sample in self.library["samples"] if sample["entry"] == CO.ENTRY)
        feature = next(feature for feature in sample["features"] if feature["uid"] == CO.FEATURE_UID)
        result = SPE.evaluate_feature(sample, feature, SPE.CardRepository(mechanism.CARD_DIR))
        implicit = result["implicit_reasoning"]
        self.assertEqual(implicit["status"], "counterfactual_candidates_detected")
        self.assertEqual(implicit["candidates"][0]["candidate_id"], self.candidates[(CO.ENTRY, "S02")]["candidate_id"])
        self.assertTrue(implicit["candidates"][0]["reference_controls"])
        self.assertFalse(implicit["automatic_rule_writeback"])
        self.assertFalse(result["writeback_eligible"])

    def test_citation_and_plain_band_list_do_not_create_implicit_H(self):
        self.assertNotIn((CO.ENTRY, "S03"), self.candidates)
        self.assertNotIn(("Malachite GDS801 synthetic", "S02"), self.candidates)

    def test_nonphase_stopwords_and_cross_region_controls_are_removed(self):
        forbidden = {"with", "white", "oil", "wtc", "red", "hydrated", "black", "coated", "cedar", "plastic", "concrete", "oxide"}
        for row in self.result["candidates"]:
            self.assertFalse(forbidden & set(row["phase_candidates"]))
            for control in row["reference_controls"]:
                self.assertNotEqual(control.get("spectral_region_match"), False)
                if control.get("minimum_wavelength_offset_um") is not None:
                    self.assertLessEqual(control["minimum_wavelength_offset_um"], 0.05)

    def test_ratio_parents_are_components_not_ratio_self(self):
        ratio_rows = [row for row in self.result["candidates"] if row["observation_kind"] == "ratio"]
        self.assertTrue(ratio_rows)
        for row in ratio_rows:
            self.assertTrue(all(parent["feature_type"] != "ratio" for parent in row["parent_candidates"]))
        component_bases = {
            parent["match_basis"] for row in ratio_rows for parent in row["parent_candidates"]
        }
        self.assertIn("ratio_component_parent_candidate_not_ratio_self", component_bases)

    def test_lot_number_is_not_negative_and_goethite_edge_is_not_band_parent(self):
        lot = self.candidates[("Praseodymium_Oxide GDS35", "S06")]
        self.assertNotEqual(lot["observation_state"], "not_detected_or_below_detection")
        goethite = self.candidates[("Goethite MPCMA2-C M-Crsgrad2", "S03")]
        self.assertNotIn("F005", {parent["uid"] for parent in goethite["parent_candidates"]})

    def test_contention_is_not_content_and_dropoff_is_an_edge(self):
        monazite = self.candidates[("Monazite HS255", "S05")]
        self.assertNotEqual(monazite["hypothesis_type"], "low_content_or_below_reliable_detection_candidate")
        praseodymium = self.candidates[("Praseodymium_Oxide GDS35", "S01")]
        self.assertEqual(praseodymium["observation_kind"], "edge")

    def test_protocol_is_registered_as_system_formalization_not_expert_rule(self):
        registry = ERR.load_registry()
        rule = next(rule for rule in registry["rules"] if rule["id"] == "implicit_relation_counterfactual_protocol")
        self.assertEqual(rule["status"], "system_formalization")
        self.assertIn("system method D", rule["source"])
        self.assertIn("counterfactual", rule["implementation"])
        self.assertFalse(rule["writeback_eligible"])


if __name__ == "__main__":
    unittest.main()
