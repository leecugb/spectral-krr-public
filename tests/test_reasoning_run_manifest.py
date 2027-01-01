#!/usr/bin/env python3
"""Unit tests for deterministic run provenance and failure taxonomy."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import reasoning_run_manifest as RRM


class ReasoningManifestTests(unittest.TestCase):
    def test_taxonomy_is_closed_and_remediation_is_typed(self):
        taxonomy = RRM.load_taxonomy()
        self.assertEqual(taxonomy["schema"], "spectral-failure-taxonomy/1.0")
        codes = {mode["code"] for mode in taxonomy["failure_modes"]}
        self.assertIn("trajectory_disagreement", codes)
        self.assertIn("external_validation_missing", codes)
        event = RRM.failure_event(
            "trajectory_disagreement", "candidate-1", "two states remain",
            taxonomy=taxonomy,
        )
        self.assertTrue(event["required_evidence"])
        self.assertIn("not independent evidence", event["forbidden_inference"])
        self.assertFalse(event["writeback_eligible"])

    def test_sensitivity_cannot_claim_independence(self):
        with self.assertRaises(ValueError):
            RRM.trajectory(
                "candidate-1", "parameter_sensitivity", "support_on_qualified_record",
                {"noise_multiplier": 3.0}, "result/0", independence_claim="orthogonal",
            )
        with self.assertRaises(ValueError):
            RRM.trajectory(
                "candidate-1", "stochastic_agent_replicate", "support_on_qualified_record",
                {"seed": 1}, "result/0", independence_claim="external",
            )

    def test_orthogonal_and_external_roles_remain_explicit(self):
        orthogonal = RRM.trajectory(
            "candidate-1", "orthogonal_implementation", "support_on_qualified_record",
            {"implementation": "independent-hull-replay"}, "result/0",
            independence_claim="orthogonal",
        )
        self.assertEqual(orthogonal["independence_claim"], "orthogonal")
        external = RRM.trajectory(
            "candidate-1", "external_holdout", "unresolved",
            {"holdout": "sample-level"}, "result/1", independence_claim="external",
        )
        self.assertEqual(external["independence_claim"], "external")
        self.assertFalse(external["majority_vote_used"])

    def test_manifest_rejects_unknown_actors(self):
        with self.assertRaises(ValueError):
            RRM.build_manifest(
                "run-1", [], [{"name": "review", "actor": "unspecified", "status": "completed"}],
                [], [], [], {}, {},
            )

    def test_manifest_has_no_automatic_validation_or_writeback(self):
        manifest = RRM.build_manifest(
            "run-1", [], [{"name": "typed_evaluation", "actor": "deterministic", "status": "completed"}],
            [], [], [], {"full_workflow_cost_established": False}, {"resume_requires_same_snapshot": True},
        )
        self.assertFalse(manifest["external_validation"])
        self.assertFalse(manifest["automatic_writeback"])
        self.assertFalse(manifest["majority_vote_used"])
        self.assertFalse(manifest["posterior_probability_computed"])


if __name__ == "__main__":
    unittest.main()
