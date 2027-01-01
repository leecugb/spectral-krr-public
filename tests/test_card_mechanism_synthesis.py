import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import card_mechanism_synthesis as CMS


class CardMechanismSynthesisTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.library = json.loads((ROOT / "sample_parse_library.json").read_text(encoding="utf-8"))
        cls.cards = CMS.build_library(cls.library)
        cls.by_entry = {card["entry"]: card for card in cls.cards}

    def test_full_corpus_is_lossless_and_not_expert_reapproval(self):
        result = CMS.validate(self.cards, self.library)
        self.assertEqual(result["status"], "PASS", result["errors"])
        self.assertEqual(result["cards"], len(self.library["samples"]))
        self.assertEqual(
            result["sentences_preserved_exactly"],
            sum(len(sample.get("sentences") or []) for sample in self.library["samples"]),
        )
        self.assertEqual(
            result["feature_identities_preserved"],
            sum(len(sample.get("features") or []) for sample in self.library["samples"]),
        )
        self.assertFalse(result["scientific_expert_reanalysis_completed"])
        self.assertTrue(all(not card["writeback_eligible"] for card in self.cards))

    def test_serpentine_is_an_integrated_expert_model_not_five_isolated_bands(self):
        card = self.by_entry["Serpentine HS8"]
        model = card["expert_given_integrated_model"]
        self.assertEqual(model["diagnostic_combination"], ["S01", "S02", "S03", "S04", "S05"])
        self.assertIn("serpentinization_with_possible_carbonation", {
            link["type"] for link in model["mechanism_links"]
        })
        self.assertIn("electronic_band_blue_falloff_apparent_peak_candidate", {
            link["type"] for link in card["cross_sentence_links"]
        })
        self.assertEqual(card["feature_ledger"][-1]["uid"], "F008")
        self.assertEqual(card["feature_ledger"][-1]["feature_type"], "peak")
        self.assertFalse(card["independent_expert_validation"])

    def test_later_expert_models_are_not_lost_when_source_sentences_are_observational(self):
        card = self.by_entry["Illite IMt-1"]
        self.assertEqual(card["synthesis_status"], "expert_given_integrated_model_attached")
        self.assertEqual(card["expert_given_integrated_model"]["model_id"], "illite_imt1_fe_rich_model")
        self.assertIn("illite_imt1_fe_rich_model", card["existing_expert_rule_ids"])
        self.assertIn("F006", card["expert_given_integrated_model"]["diagnostic_combination"])

    def test_citations_and_spectral_purity_are_not_sample_process_or_overall_shape(self):
        chalcedony = self.by_entry["Chalcedony CU91-6A"]
        citation = next(row for row in chalcedony["source_sentences"] if row["sentence_id"] == "S03")
        self.assertTrue(citation["is_citation"])
        self.assertEqual(citation["facets"], [])
        self.assertNotIn("S03", chalcedony["explicit_process_sentence_ids"])
        imt1 = self.by_entry["Illite IMt-1"]
        self.assertNotIn("overall_spectrum", imt1["source_sentences"][0]["facets"])

    def test_unanchored_features_are_not_silently_reassigned(self):
        card = self.by_entry["Serpentine HS8"]
        f002 = next(row for row in card["feature_ledger"] if row["uid"] == "F002")
        self.assertEqual(f002["sentence_ids"], [])
        s03 = next(row for row in card["source_sentences"] if row["sentence_id"] == "S03")
        self.assertNotIn("F002", s03["explicit_feature_uids"])

    def test_prior_review_is_AI_context_only(self):
        card = self.by_entry["Serpentine HS8"]
        s03 = next(row for row in card["source_sentences"] if row["sentence_id"] == "S03")
        self.assertEqual(s03["prior_AI_review"]["second_disposition"], "competing_explanations_unresolved")
        self.assertEqual(s03["prior_AI_review"]["status"], "AI_review_context_only_not_expert_gold")
        self.assertFalse(s03["prior_AI_review"]["independent_expert_validation"])

    def test_source_mismatch_disables_prior_scientific_assessment(self):
        candidate = {"candidate_id": "IRC_2fcdb75252ebe8d8"}
        first = {candidate["candidate_id"]: {"source_text": "old text"}}
        result = CMS.prior_review(candidate, "new text", first, {})
        self.assertEqual(result["status"], "source_mismatch_prior_review_not_attached")
        self.assertNotIn("scientific_assessment", result)

    def test_observation_only_card_does_not_invent_a_process(self):
        sample = {
            "entry": "Synthetic test mineral",
            "groups": ["test"],
            "sentences": [{"id": "S01", "text": "The spectrum displays a band near 2.2 µm."}],
            "features": [{
                "uid": "F001", "feature_type": "band", "wavelength": 2.2, "status": "ok",
                "sentence_ids": ["S01"], "attributions": [], "modifiers": [], "vector": {},
            }],
        }
        card = CMS.build_card(sample, [], {}, {})
        self.assertEqual(card["synthesis_status"], "observation_inventory_only_no_mechanism_inferred")
        self.assertEqual(card["mechanism_candidates"], [])
        self.assertEqual(card["explicit_process_sentence_ids"], [])
        self.assertIsNone(card["expert_given_integrated_model"])


if __name__ == "__main__":
    unittest.main()
