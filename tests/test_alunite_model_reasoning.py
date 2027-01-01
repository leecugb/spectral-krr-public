#!/usr/bin/env python3
"""Regression controls for read-only alunite candidate-model attachments."""
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import alunite_model_reasoning as AMR
import mechanism_audit as mechanism
import spectral_proposition_engine as SPE


class AluniteModelAttachmentRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.library = json.loads((ROOT / "sample_parse_library.json").read_text(encoding="utf-8"))
        cls.repository = SPE.OfficialRecordRepository(mechanism.CARD_DIR, ROOT / "usgs_splib07")

    def evaluate(self, entry):
        sample = next(sample for sample in self.library["samples"] if sample["entry"] == entry)
        feature = next(feature for feature in sample["features"] if feature["feature_type"] == "band")
        return SPE.evaluate_feature(sample, feature, self.repository)

    def test_GDS84_has_measured_text_and_grouped_candidate_models(self):
        context = AMR.candidate_context("Alunite GDS84 Na03")
        self.assertIn("atomic_absorption_measured", context["evidence_types"])
        self.assertIn("textual_measured_Na_K_mole_fraction", context["evidence_types"])
        self.assertTrue(context["candidate_models"])
        self.assertTrue(all(not row["independent_external_validation"] for row in context["candidate_models"]))
        self.assertTrue(all(not row["automatic_composition_inversion_allowed"] for row in context["candidate_models"]))
        self.assertFalse(context["model_attachment_changes_H_state"])

    def test_RES2_keeps_synthetic_labels_and_temperature_separate(self):
        context = AMR.candidate_context("Alunite RES-2 K Syn (450C) RES-2")
        self.assertIn("synthetic_preparation_label", context["evidence_types"])
        self.assertTrue(context["temperature_observations"])
        self.assertTrue(context["candidate_models"])
        self.assertTrue(all(row["independent_temperature_validation"] is False for row in context["temperature_observations"]))

    def test_RES9_multiphase_bulk_scope_is_preserved(self):
        context = AMR.candidate_context("Alunite RES-9 Summitv (400C)")
        self.assertTrue(context["multiphase_review"])
        self.assertEqual(context["scientific_status"], "candidate_not_promoted")

    def test_engine_attaches_without_changing_B_or_H(self):
        result = self.evaluate("Alunite GDS84 Na03")
        self.assertIn("alunite_na_k_position_temperature_depth", result["expert_context"]["rule_ids"])
        guard = next(guard for guard in result["expert_context"]["guards"] if guard["rule_id"] == "alunite_na_k_position_temperature_depth")
        context = guard["candidate_model_context"]
        self.assertEqual(context["entry"], "Alunite GDS84 Na03")
        self.assertTrue(context["candidate_models"])
        self.assertEqual(result["H_state"], "not_independently_evaluated")
        self.assertFalse(result["writeback_eligible"])
        self.assertIn("spectrally_inferred_K_Na_ratio", result["unassessed_dimensions"])
        self.assertIn("absolute_crystallization_temperature", result["unassessed_dimensions"])

    def test_temperature_card_receives_read_only_attachment(self):
        result = self.evaluate("Alunite RES-2 K Syn (450C) RES-2")
        guards = [guard for guard in result["expert_context"]["guards"] if "candidate_model_context" in guard]
        self.assertTrue(any(guard.get("candidate_model_context") for guard in guards))
        self.assertEqual(result["H_state"], "not_independently_evaluated")

    def test_unrelated_entry_fails_closed(self):
        self.assertIsNone(AMR.candidate_context("Illite IMt-1"))
        self.assertIsNone(AMR.candidate_context("K-Alunite CU98-5C Intermd. Temp?"))


if __name__ == "__main__":
    unittest.main()
