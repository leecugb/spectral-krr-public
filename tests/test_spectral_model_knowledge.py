#!/usr/bin/env python3
"""Regression tests for candidate model knowledge in the proposition engine."""
import json
import math
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import mechanism_audit as mechanism
import spectral_semantics as SS
import spectral_proposition_engine as SPE
from spectral_modeling import knowledge as MK


class ModelKnowledgeRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.registry = MK.load_registry()
        cls.models = {m["model_id"]: m for m in cls.registry["models"]}
        cls.library = json.loads((ROOT / "sample_parse_library.json").read_text(encoding="utf-8"))
        cls.samples = {s["entry"]: s for s in cls.library["samples"]}

    def packet(self, entry, uid):
        sample = self.samples[entry]
        feature = next(f for f in sample["features"] if f["uid"] == uid)
        return sample, feature, SS.build_packet(sample, feature)

    def input(self, model, observed=False, anchored=False):
        protocol = model["protocol"]
        if anchored:
            protocol = {**protocol, "method": "anchored_CR_half_depth_v1"}
        values = {name: (lo + hi) / 2 for name, (lo, hi) in model["domain"]["ranges"].items()}
        closure = model["domain"].get("closure")
        if closure:
            if closure.get("derive"):
                other = [name for name in closure["variables"] if name != closure["derive"]]
                values[closure["derive"]] = closure["sum"] - sum(values[name] for name in other)
            else:
                last = closure["variables"][-1]
                other = closure["variables"][:-1]
                values[last] = closure["sum"] - sum(values[name] for name in other)
        value = {
            "values": values, "composition_source": "synthetic regression control",
            "specimen_key": "synthetic-control", "composition_independent": True,
            "scope_reviewed": True, "scope_evidence": "synthetic scope control",
        }
        if observed:
            value.update(observed_position_nm=2200.0, observation_source="synthetic observation",
                         observation_protocol=protocol)
        return value

    def test_registry_is_complete_and_nonwriting(self):
        self.assertEqual(len(self.models), 11)
        self.assertTrue(all(m["scientific_status"] == "candidate_not_promoted" for m in self.models.values()))
        self.assertTrue(all(m["writeback_eligible"] is False for m in self.models.values()))
        self.assertTrue(all(m["evidence"]["audit_summary_sha256"] for m in self.models.values()))
        self.assertNotEqual(self.models["white_mica_Al2O3_raw_fig6"]["protocol"]["continuum"],
                            self.models["white_structure_P3"]["protocol"]["continuum"])

    def test_registry_rejects_a_mismatched_evidence_hash(self):
        value = json.loads((ROOT / "config" / "spectral_model_knowledge.json").read_text(encoding="utf-8"))
        value["models"][0]["evidence"]["audit_summary_sha256"] = "0" * 64
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "registry.json"
            path.write_text(json.dumps(value), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "evidence hash mismatch"):
                MK.load_registry(path)

    def test_white_mica_attaches_models_without_numeric_leap(self):
        sample, feature, packet = self.packet("Medlow Al-muscovite CU91-250A", "F004")
        result = MK.attach_model_knowledge(sample, feature, packet,
                                           evaluation_method="anchored_CR_half_depth_v1")
        ids = {m["model_id"] for m in result["applicable_models"]}
        self.assertIn("white_structure_P3", ids)
        self.assertIn("white_mica_Al2O3_raw_fig6", ids)
        self.assertEqual(result["forward_evaluations"], [])
        self.assertFalse(result["numerical_comparison_allowed"])
        self.assertFalse(result["composition_inversion_performed"])
        self.assertTrue(result["B_state_unchanged"])

    def test_illite_and_trioctahedral_scope_fail_closed(self):
        sample, feature, packet = self.packet("Illite IMt-1", "F006")
        result = MK.attach_model_knowledge(sample, feature, packet)
        self.assertEqual(result["state"], "out_of_scope_or_review_required")
        model = self.models["white_structure_P3"]
        evaluated = MK.forward_evaluate(model, self.input(model), {"state": "out_of_scope_illite"})
        self.assertEqual(evaluated["state"], "out_of_scope_illite")
        self.assertNotIn("predicted_position_nm", evaluated)
        self.assertEqual(MK.sample_scope("Biotite test", "white_mica")["state"],
                         "out_of_scope_trioctahedral_mica")

    def test_chlorite_mixture_requires_scope_review(self):
        sample, feature, packet = self.packet("Chlorite+Muscovite CU93-65A", "F002")
        result = MK.attach_model_knowledge(sample, feature, packet)
        ids = {m["model_id"] for m in result["applicable_models"]}
        self.assertIn("chl13_M1_pos2250", ids)
        self.assertEqual(result["state"], "scope_review_required")
        model = self.models["chl13_M1_pos2250"]
        scope = MK.sample_scope(sample["entry"], "chlorite")
        missing = self.input(model)
        missing["scope_reviewed"] = False
        evaluated = MK.forward_evaluate(model, missing, scope)
        self.assertEqual(evaluated["state"], "evidence_missing_sample_scope_review")

    def test_forward_prediction_and_protocol_matched_residual(self):
        model = self.models["white_structure_P3"]
        supplied = self.input(model, observed=True)
        result = MK.forward_evaluate(model, supplied,
                                     {"state": "candidate_scope_requires_independent_review"})
        expected = model["equation"]["intercept"] + sum(
            c * supplied["values"][name]
            for name, c in zip(model["equation"]["variables"], model["equation"]["coefficients"])
        )
        self.assertAlmostEqual(result["predicted_position_nm"], expected)
        self.assertAlmostEqual(result["residual_nm"], 2200.0 - expected)
        self.assertTrue(result["numerical_comparison_allowed"])
        self.assertFalse(result["composition_inversion_performed"])

    def test_anchored_half_depth_is_not_shared_protocol_observation(self):
        model = self.models["white_structure_P3"]
        result = MK.forward_evaluate(model, self.input(model, observed=True, anchored=True),
                                     {"state": "candidate_scope_requires_independent_review"})
        self.assertEqual(result["state"], "protocol_matched_observation_missing")
        self.assertIsNone(result["residual_nm"])
        self.assertFalse(result["numerical_comparison_allowed"])

    def test_closure_range_and_independence_fail_closed(self):
        model = self.models["white_structure_P3"]
        scope = {"state": "candidate_scope_requires_independent_review"}
        bad_closure = self.input(model)
        bad_closure["values"]["xAl"] -= 0.01
        result = MK.forward_evaluate(model, bad_closure, scope)
        self.assertEqual(result["state"], "out_of_domain_closure_violation")
        out = self.input(model)
        out["values"]["xAl"] = 0.95
        out["values"]["xMg"] = 1.0 - out["values"]["xAl"] - out["values"]["xFe"]
        self.assertEqual(MK.forward_evaluate(model, out, scope)["state"],
                         "out_of_domain_training_or_precision_range")
        no_independence = self.input(model)
        no_independence["composition_independent"] = False
        self.assertEqual(MK.forward_evaluate(model, no_independence, scope)["state"],
                         "evidence_missing_independence_declaration")

    def test_historical_raw_models_are_display_only(self):
        model = self.models["chlorite_FeMg_ratio_raw_n7"]
        result = MK.forward_evaluate(model, self.input(model),
                                     {"state": "candidate_scope_requires_independent_review"})
        self.assertEqual(result["state"], "display_only_historical_comparator")
        self.assertNotIn("predicted_position_nm", result)

    def test_engine_preserves_B_and_H_when_model_knowledge_is_attached(self):
        sample, feature, packet = self.packet("Medlow Al-muscovite CU91-250A", "F004")
        repository = SPE.CardRepository(mechanism.CARD_DIR)
        curves = repository.curves(sample["entry"])["curves"]
        expected = SPE.evaluate_presence(packet, curves)["state"]
        result = SPE.evaluate_feature(sample, feature, repository)
        self.assertEqual(result["evaluation"]["state"], expected)
        self.assertEqual(result["H_state"], "not_independently_evaluated")
        self.assertTrue(result["model_knowledge"]["applicable_models"])
        self.assertFalse(result["model_knowledge"]["composition_inversion_performed"])
        self.assertFalse(result["writeback_eligible"])


if __name__ == "__main__":
    unittest.main()
