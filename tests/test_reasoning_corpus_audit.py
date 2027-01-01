#!/usr/bin/env python3
"""Regression controls for complete sentence-level reasoning extraction."""
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import reasoning_corpus_audit as RCA


class ReasoningCorpusAuditRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.library = json.loads((ROOT / "sample_parse_library.json").read_text(encoding="utf-8"))
        cls.result = RCA.audit(cls.library)
        cls.sentences = {(row["entry"], row["sentence_id"]): row for row in cls.result["sentences"]}
        cls.candidates = {}
        for row in cls.result["candidates"]:
            cls.candidates.setdefault((row["entry"], row["sentence_id"]), []).append(row)

    def test_every_sentence_is_enumerated_exactly_once(self):
        expected = [
            (sample["entry"], sentence["id"])
            for sample in self.library["samples"] for sentence in sample.get("sentences") or []
        ]
        self.assertEqual(len(expected), len(self.result["sentences"]))
        self.assertEqual(set(expected), set(self.sentences))
        self.assertEqual(len(self.sentences), self.result["summary"]["sentences"])
        self.assertTrue(all(row["text_sha256"] for row in self.result["sentences"]))

    def test_every_candidate_is_auditable_and_nonwriting(self):
        ids = [row["candidate_id"] for row in self.result["candidates"]]
        self.assertEqual(len(ids), len(set(ids)))
        for row in self.result["candidates"]:
            self.assertTrue(row["required_evidence"])
            self.assertTrue(row["forbidden_inference"])
            self.assertEqual(row["review_status"], "pending_expert_confirmation")
            self.assertFalse(row["independent_expert_validation"])
            self.assertFalse(row["writeback_eligible"])
            if row["existing_rule_links"]:
                self.assertEqual(row["implementation_state"], "linked_existing_rule_current_sentence_not_revalidated")

    def test_alunite_s06_has_composition_and_depth_temperature_but_not_false_relations(self):
        rows = self.candidates[("Alunite0.73K+.27Na CU91-217D", "S06")]
        predicates = {row["predicate"] for row in rows}
        self.assertIn("position_composition_relation", predicates)
        self.assertIn("depth_temperature_relation", predicates)
        self.assertNotIn("position_temperature_relation", predicates)
        self.assertNotIn("depth_abundance_relation", predicates)

    def test_all_alunite_temperature_examples_are_retained(self):
        expected = {
            "Alunite GDS95 Na Syn (150C)", "Alunite GDS96 K  Syn (250C)",
            "Alunite GDS97 K Syn (150C)", "Alunite RES-2 K Syn (450C) RES-2",
            "Alunite RES-3 Na Syn (450C)", "Alunite RES-4 Na Syn (300C)",
            "K-Alunite CU91-217G1 High Temp?", "K-Alunite CU98-5C Intermd. Temp?",
        }
        found = {
            row["entry"] for row in self.result["candidates"]
            if row["predicate"] == "depth_temperature_relation"
        }
        self.assertTrue(expected <= found)

    def test_ordinary_band_list_is_not_a_composition_relation(self):
        predicates = {row["predicate"] for row in self.candidates.get(("Malachite GDS801 synthetic", "S02"), [])}
        self.assertNotIn("position_composition_relation", predicates)

    def test_ambiguous_water_assignment_and_absence_remain_cross_constraints(self):
        predicates = {row["predicate"] for row in self.candidates[("Praseodymium_Oxide GDS35", "S09")]}
        self.assertIn("water_hydroxyl_cross_constraint", predicates)
        quartz = {row["predicate"] for row in self.candidates[("Quartz HS32", "S06")]}
        self.assertIn("water_hydroxyl_cross_constraint", quartz)
        self.assertIn("negative_evidence_scope", quartz)

    def test_instrument_shift_and_opaque_grain_behavior_are_distinct(self):
        jarosite = {row["predicate"] for row in self.candidates[("Jarosite GDS98 K 90C Syn", "S01")]}
        self.assertIn("position_instrument_calibration", jarosite)
        magnetite = {row["predicate"] for row in self.candidates[("Magnetite HS195", "S02")]}
        self.assertIn("reflectance_grain_size_relation", magnetite)

    def test_citations_are_not_rules_and_from_spectrum_is_not_a_citation(self):
        citation = self.sentences[("Stonwll_Ply+grnGrass AMX33-34", "S02")]
        self.assertEqual(citation["role"], "citation_or_bibliography")
        self.assertEqual(citation["candidate_count"], 0)
        spectrum = self.sentences[("Burlap_Fabric GDS430 Brown", "S03")]
        self.assertNotEqual(spectrum["role"], "citation_or_bibliography")
        self.assertGreater(spectrum["candidate_count"], 0)


if __name__ == "__main__":
    unittest.main()
