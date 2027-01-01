#!/usr/bin/env python3
"""Regression tests for candidate-only MGM reasoning adapters."""
from pathlib import Path
import hashlib
import sys
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import mgm_reasoning as MR


def contract(**changes):
    value = {
        "id": "synthetic_mgm",
        "entry": "Synthetic",
        "main_uid": "MAIN",
        "H_candidate": "candidate component topology",
        "fit_interval_um": [0.74, 1.30],
        "start_centers_um": [[0.90, 1.10], [0.91, 1.09]],
        "main_reference_position_um": 0.90,
        "main_assignment_tolerance_um": 0.05,
        "secondary_reference_position_um": 1.10,
        "secondary_assignment_tolerance_um": 0.05,
        "secondary_side": "long_wavelength",
        "stability_tolerance_um": 0.02,
    }
    value.update(changes)
    return value


def model(centers=(0.90, 1.10), review="finite_candidate_decomposition"):
    return {
        "gcent": np.asarray(centers) * 1000.0,
        "gfwhm": np.full(len(centers), 150.0),
        "gstr": np.full(len(centers), -0.1),
        "fit_status": {"review_state": review, "success": True},
    }


class FakeMGM:
    centers = (0.90, 1.10)

    @classmethod
    def continuum_removal(cls, x, y):
        return y.copy(), np.ones_like(y)

    @classmethod
    def evaluate_start_sets(cls, starts, data, init_options=None, process_options=None):
        candidates = []
        for index, _ in enumerate(starts):
            candidates.append({"start_index": index, "model": model(cls.centers), "data": {"rms": 0.001}})
        return {"candidates": candidates}


class Repository:
    def __init__(self):
        self.raw = {"sensor": "SYNTHETIC", "x": np.linspace(0.70, 1.35, 100).tolist(),
                    "y": np.linspace(0.8, 0.6, 100).tolist()}

    def curves(self, entry):
        return {"curves": {"record-1": self.raw}}


def sample():
    return {"entry": "Synthetic", "features": [{"uid": "MAIN", "source": {"record": "record-1"}}]}


class MGMContractTests(unittest.TestCase):
    def test_valid_component_geometry_is_candidate_not_confirmation(self):
        result = MR.evaluate_candidate(contract(), model(), {"rms": 0.001}, 0)
        self.assertEqual(result["state"], "satisfied")
        self.assertEqual(result["main_component"]["center_um"], 0.90)
        self.assertEqual(result["secondary_component"]["center_um"], 1.10)
        self.assertFalse(result["component_identifiability_proven"])
        self.assertFalse(result["mineral_attribution_proven"])
        self.assertFalse(result["writeback_eligible"])

    def test_secondary_outside_tolerance_is_violated(self):
        configured = contract(secondary_assignment_tolerance_um=0.04)
        result = MR.evaluate_candidate(configured, model((0.90, 1.20)), {"rms": 0.001}, 0)
        self.assertEqual(result["state"], "violated")
        self.assertIn("secondary_component_outside_assignment_tolerance", result["reason"])

    def test_wrong_secondary_order_is_violated(self):
        configured = contract(secondary_reference_position_um=0.80)
        result = MR.evaluate_candidate(configured, model((0.90, 0.80)), {"rms": 0.001}, 0)
        self.assertEqual(result["state"], "violated")
        self.assertIn("secondary_relative_order", result["reason"])

    def test_main_and_secondary_outside_tolerance_have_symmetric_violation_semantics(self):
        configured = contract(start_centers_um=[[0.90], [0.91]], secondary_reference_position_um=None,
                              secondary_assignment_tolerance_um=None)
        result = MR.evaluate_candidate(configured, model((1.20,)), {"rms": 0.001}, 0)
        self.assertEqual(result["state"], "violated")
        self.assertIn("main_component_outside_assignment_tolerance", result["reason"])

    def test_degenerate_fit_is_not_promoted(self):
        result = MR.evaluate_candidate(contract(), model(review="degenerate_strength_boundary_requires_review"), {"rms": 0.1}, 0)
        self.assertEqual(result["state"], "evidence_missing")
        self.assertIn("qualified_component_fit", result["reason"])
        result = MR.evaluate_candidate(
            contract(), model((0.90, 1.20), review="degenerate_strength_boundary_requires_review"), {"rms": 0.1}, 0,
        )
        self.assertEqual(result["state"], "evidence_missing")
        self.assertIn("qualified_component_fit", result["reason"])

    def test_external_mgm_result_schema_is_validated_explicitly(self):
        broken = model()
        del broken["fit_status"]
        with self.assertRaisesRegex(MR.MGMReasoningError, "required model fields"):
            MR.evaluate_candidate(contract(), broken, {"rms": 0.001}, 0)
        with self.assertRaisesRegex(MR.MGMReasoningError, "rms_target_met"):
            MR.evaluate_candidate(contract(rms_target=0.001), model(), {"rms": 0.001}, 0)

    def test_declared_width_and_separation_ranges_are_enforced(self):
        configured = contract(main_fwhm_range_um=[0.20, 0.30], separation_range_um=[0.01, 0.10])
        result = MR.evaluate_candidate(configured, model(), {"rms": 0.001}, 0)
        self.assertEqual(result["state"], "violated")
        self.assertIn("main_fwhm_range", result["reason"])
        self.assertIn("separation_range", result["reason"])

    def test_explicit_rms_target_is_enforced_only_when_declared(self):
        configured = contract(rms_target=0.001)
        fitted = model()
        fitted["fit_status"]["rms_target_met"] = False
        result = MR.evaluate_candidate(configured, fitted, {"rms": 0.01}, 0)
        self.assertEqual(result["state"], "violated")
        self.assertIn("rms_target", result["reason"])
        self.assertTrue(result["rms_acceptance_declared"])
        self.assertFalse(MR.evaluate_candidate(contract(), model(), {"rms": 0.01}, 0)["rms_acceptance_declared"])

    def test_contract_validation_rejects_malformed_constraints(self):
        cases = [
            {"fit_interval_um": [1.30, 0.74]},
            {"start_centers_um": [[0.90], [0.91, 1.10]]},
            {"main_assignment_tolerance_um": 0.0},
            {"secondary_assignment_tolerance_um": None},
            {"secondary_side": "unknown"},
            {"stability_tolerance_um": -1.0},
        ]
        for changes in cases:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                MR.validate_contract(contract(**changes))

    def test_stability_is_not_a_vote_or_identifiability_proof(self):
        candidates = [
            {"main_component": {"center_um": 0.90}, "secondary_component": {"center_um": 1.10}},
            {"main_component": {"center_um": 0.91}, "secondary_component": {"center_um": 1.11}},
        ]
        result = MR._stability(contract(), candidates)
        self.assertEqual(result["state"], "stable")
        self.assertFalse(result["majority_vote_used"])
        self.assertFalse(result["component_identifiability_proven"])
        unstable = MR._stability(contract(stability_tolerance_um=0.005), candidates)
        self.assertEqual(unstable["state"], "unstable")


class MGMEndToEndTests(unittest.TestCase):
    def test_typed_observation_closes_dd_loop(self):
        result = MR.evaluate_case(contract(), sample(), Repository(), FakeMGM)
        self.assertEqual(result["decision"]["state"], "candidate_supported_not_confirmed")
        self.assertEqual(result["observation"]["stability"]["state"], "stable")
        self.assertTrue(result["observation"]["same_record_required"])
        self.assertFalse(result["observation"]["alternative_starts_are_independent_votes"])
        self.assertFalse(result["observation"]["mineral_attribution_proven"])
        self.assertFalse(result["observation"]["writeback_eligible"])
        self.assertFalse(result["main_library_modified"])

    def test_stable_but_semantically_wrong_components_are_contradicted(self):
        FakeMGM.centers = (0.90, 1.20)
        try:
            result = MR.evaluate_case(contract(), sample(), Repository(), FakeMGM)
        finally:
            FakeMGM.centers = (0.90, 1.10)
        self.assertEqual(result["observation"]["stability"]["state"], "stable")
        self.assertEqual(result["decision"]["state"], "contradicted")
        self.assertFalse(result["observation"]["component_identifiability_proven"])

    def test_mixed_start_outcomes_are_unresolved_not_contradicted_by_one_candidate(self):
        class MixedMGM(FakeMGM):
            @classmethod
            def evaluate_start_sets(cls, starts, data, init_options=None, process_options=None):
                centers = [(0.90, 1.10), (0.90, 1.20)]
                return {"candidates": [
                    {"start_index": index, "model": model(centers[index]), "data": {"rms": 0.001}}
                    for index in range(len(starts))
                ]}
        result = MR.evaluate_case(contract(), sample(), Repository(), MixedMGM)
        self.assertEqual(result["decision"]["state"], "unresolved_required_evidence_missing")
        self.assertEqual(result["observation"]["reason"], "competing_start_states_model_identifiability_unresolved")
        self.assertFalse(result["observation"]["component_identifiability_proven"])

    def test_declared_record_cannot_be_replaced_by_another_record(self):
        configured = contract(record="unavailable-record")
        sample_without_source = {"entry": "Synthetic", "features": [{"uid": "MAIN", "source": {}}]}
        with self.assertRaisesRegex(ValueError, "source record unavailable"):
            MR.evaluate_case(configured, sample_without_source, Repository(), FakeMGM)

    def test_contract_record_cannot_conflict_with_main_uid_source(self):
        with self.assertRaisesRegex(ValueError, "conflicts with main-UID"):
            MR.evaluate_case(contract(record="another-record"), sample(), Repository(), FakeMGM)

    def test_external_implementation_hash_is_recorded_and_optionally_enforced(self):
        FakeMGM.__file__ = __file__
        expected = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
        result = MR.evaluate_case(contract(mgm_implementation_sha256=expected), sample(), Repository(), FakeMGM)
        self.assertEqual(result["source"]["mgm_implementation"]["sha256"], expected)
        self.assertTrue(result["source"]["mgm_implementation_hash_pinned"])
        self.assertTrue(result["source"]["external_fit_status_requires_integration_review"])
        with self.assertRaisesRegex(ValueError, "implementation SHA-256 mismatch"):
            MR.evaluate_case(contract(mgm_implementation_sha256="0" * 64), sample(), Repository(), FakeMGM)


if __name__ == "__main__":
    unittest.main()
