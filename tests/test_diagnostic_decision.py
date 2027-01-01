#!/usr/bin/env python3
"""Regression tests for ordered diagnostic decisions and project replay."""
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import diagnostic_case_replay as DCR
import diagnostic_decision as DD
import expert_rule_registry as ERR
import spectral_proposition_engine as SPE


class DiagnosticDecisionRegression(unittest.TestCase):
    def rule(self):
        return {
            "id": "control", "H_candidate": "candidate", "source": "synthetic",
            "ordered_stages": [
                {"observation": "required", "required": True},
                {"observation": "optional", "required": False},
            ],
            "writeback_eligible": False,
        }

    def test_optional_support_cannot_rescue_required_failure_or_missing(self):
        failed = DD.evaluate_rule(self.rule(), {
            "required": DD.observation("violated"),
            "optional": DD.observation("satisfied"),
        })
        self.assertEqual(failed["state"], "contradicted")
        missing = DD.evaluate_rule(self.rule(), {
            "required": DD.observation("evidence_missing"),
            "optional": DD.observation("satisfied"),
        })
        self.assertEqual(missing["state"], "unresolved_required_evidence_missing")
        self.assertFalse(missing["majority_vote_used"])
        self.assertFalse(missing["score_computed"])

    def test_optional_missing_is_allowed_and_optional_conflict_is_not_hidden(self):
        supported = DD.evaluate_rule(self.rule(), {
            "required": DD.observation("satisfied"),
            "optional": DD.observation("evidence_missing"),
        })
        self.assertEqual(supported["state"], "candidate_supported_not_confirmed")
        conflict = DD.evaluate_rule(self.rule(), {
            "required": DD.observation("satisfied"),
            "optional": DD.observation("violated"),
        })
        self.assertEqual(conflict["state"], "unresolved_competing_evidence")

    def test_observation_detail_cannot_overwrite_declared_stage_fields(self):
        result = DD.evaluate_rule(self.rule(), {
            "required": DD.observation("satisfied", required=False, order=99, source="untrusted measurement metadata"),
            "optional": DD.observation("evidence_missing"),
        })
        row = result["ordered_trace"][0]
        self.assertTrue(row["required"])
        self.assertEqual(row["order"], 1)
        self.assertEqual(row["source"], "synthetic")
        self.assertEqual(result["required_satisfied_count"], 1)

    def test_required_missing_precedes_optional_conflict(self):
        result = DD.evaluate_rule(self.rule(), {
            "required": DD.observation("evidence_missing"),
            "optional": DD.observation("violated"),
        })
        self.assertEqual(result["state"], "unresolved_required_evidence_missing")

    def test_registry_requires_mandatory_observations_and_no_writeback(self):
        broken = self.rule()
        broken["ordered_stages"] = [{"observation": "optional", "required": False}]
        with self.assertRaises(ValueError):
            DD.validate_registry({"schema": DD.SCHEMA, "rules": [broken]})
        broken = self.rule()
        broken["writeback_eligible"] = True
        with self.assertRaises(ValueError):
            DD.validate_registry({"schema": DD.SCHEMA, "rules": [broken]})

    def test_no_assignment_is_explicit_when_no_candidate_is_supported(self):
        registry = {"schema": DD.SCHEMA, "rules": [self.rule()]}
        result = DD.evaluate_registry(registry, {"control": {"required": DD.observation("evidence_missing")}})
        self.assertEqual(result["summary"]["assignment_state"], "no_assignment_supported")
        self.assertEqual(result["summary"]["confirmed_mineral_assignments"], 0)

    def test_project_replay_separates_depth_observation_from_temperature_H(self):
        library = json.loads((ROOT / "sample_parse_library.json").read_text(encoding="utf-8"))
        repository = SPE.OfficialRecordRepository(ROOT / "sample_parse_cards_20261022" / "sample_parse_cards", ROOT / "usgs_splib07")
        result = DCR.evaluate_library(library, repository)
        states = {row["rule_id"]: row["state"] for row in result["evaluations"]}
        self.assertEqual(states["alunite_relative_depth_observation"], "candidate_supported_not_confirmed")
        self.assertEqual(states["alunite_relative_temperature_hypothesis"], "unresolved_required_evidence_missing")
        self.assertEqual(states["goethite_underlayer_phase_hypothesis"], "unresolved_required_evidence_missing")
        self.assertEqual(states["rare_earth_water_attribution_hypothesis"], "unresolved_required_evidence_missing")
        self.assertEqual(result["summary"]["confirmed_mineral_assignments"], 0)
        self.assertTrue(result["summary"]["candidate_rule_ids_for_review"])

    def test_diagnostic_chain_is_registered_as_literature_supported_not_expert_truth(self):
        registry = ERR.load_registry()
        rule = next(rule for rule in registry["rules"] if rule["id"] == "diagnostic_decision_chain")
        self.assertEqual(rule["status"], "literature_supported_system_formalization")
        self.assertIn("NOT_feature_review", rule["required_evidence"])
        self.assertIn("forced_assignment", rule["forbidden_inference"])
        self.assertFalse(rule["writeback_eligible"])

    def test_synthetic_controls_cover_NOT_and_not_applicable(self):
        controls = DCR.synthetic_controls()
        states = {row["case_id"]: row["state"] for row in controls["cases"]}
        self.assertEqual(states["all_required_pass_optional_missing_allowed"], "candidate_supported_not_confirmed")
        self.assertEqual(states["optional_support_cannot_rescue_required_missing"], "unresolved_required_evidence_missing")
        self.assertEqual(states["required_violation_cannot_be_outvoted"], "contradicted")
        self.assertEqual(states["NOT_feature_conflict_remains_unresolved"], "unresolved_competing_evidence")
        self.assertEqual(states["not_applicable_scope_is_explicit"], "not_applicable")

    def test_required_not_applicable_plus_optional_violated_domain_precedence(self):
        # Explicitly justified domain-gate rule: required N/A means the rule's scope
        # does not apply, so it reports not_applicable rather than competing-evidence,
        # while retaining optional_violated and ordered_trace for full visibility.
        result = DD.evaluate_rule(self.rule(), {
            "required": DD.observation("not_applicable", scope_reason="outside_measurement_domain"),
            "optional": DD.observation("violated", conflict_detail="competing_band_seen"),
        })
        self.assertEqual(result["state"], "not_applicable")
        self.assertEqual(result["reason"], "required_diagnostic_observation_not_applicable")
        self.assertEqual(result["required_not_applicable"], ["required"])
        self.assertEqual(result["optional_violated"], ["optional"])
        self.assertEqual(result["required_violated"], [])
        states = [row["state"] for row in result["ordered_trace"]]
        self.assertEqual(states, ["not_applicable", "violated"])
        self.assertEqual(result["ordered_trace"][1]["conflict_detail"], "competing_band_seen")
        self.assertFalse(result["score_computed"])
        self.assertFalse(result["majority_vote_used"])
        self.assertFalse(result["writeback_eligible"])
        self.assertEqual(result["H_state"], "candidate_not_independently_confirmed")

    def test_required_missing_and_violated_still_outrank_not_applicable(self):
        rule = self.rule()
        rule["ordered_stages"].append({"observation": "second_required", "required": True})
        na_plus_conflict = {
            "required": DD.observation("not_applicable"),
            "optional": DD.observation("violated"),
        }
        missing = DD.evaluate_rule(rule, dict(na_plus_conflict, second_required=DD.observation("evidence_missing")))
        self.assertEqual(missing["state"], "unresolved_required_evidence_missing")
        violated = DD.evaluate_rule(rule, dict(na_plus_conflict, second_required=DD.observation("violated")))
        self.assertEqual(violated["state"], "contradicted")

    def test_presence_observation_non_ok_non_detection_is_not_a_hard_veto(self):
        decoupled = DD.presence_observation({"evaluation": {"state": "not_observed_on_decoupled_non_detection"}})
        self.assertEqual(decoupled["state"], "evidence_missing")
        self.assertEqual(decoupled["measured_state"], "not_observed_on_decoupled_non_detection")
        self.assertIn("resolution", decoupled)
        raw_edge = DD.presence_observation({"evaluation": {"state": "presence_unresolved_raw_edge_minimum"}})
        self.assertEqual(raw_edge["state"], "evidence_missing")
        qualified_negative = DD.presence_observation({"evaluation": {"state": "not_observed_on_qualified_record"}})
        self.assertEqual(qualified_negative["state"], "violated")
    def test_typed_shoulder_presence_is_satisfied_without_H_confirmation(self):
        for measured in ("shoulder_observation_available_for_review", "truncated_shoulder_observation_available_for_review"):
            with self.subTest(measured_state=measured):
                result = DD.presence_observation({"evaluation": {"state": measured}, "H_state": "not_independently_evaluated"})
                self.assertEqual(result["state"], "satisfied")
                self.assertEqual(result["measured_state"], measured)
                self.assertEqual(result["H_state"], "not_independently_evaluated")
    def test_non_testable_and_nonbinding_guards_cannot_contradict_H(self):
        result = {
            "clark_context": {"guards": [{
                "rule_id": "observing_condition_diagnostic_availability",
                "status": "violated", "state_binding": False,
                "diagnostic_availability": "not_testable_atmospheric_window",
            }]},
        }
        adapted = DD.guard_observation(result, "observing_condition_diagnostic_availability")
        self.assertEqual(adapted["state"], "evidence_missing")
        self.assertEqual(adapted["diagnostic_availability"], "not_testable_atmospheric_window")
        binding = {
            "clark_context": {"guards": [{
                "rule_id": "ratio_artifact_control", "status": "violated", "state_binding": True,
            }]},
        }
        self.assertEqual(DD.guard_observation(binding, "ratio_artifact_control")["state"], "violated")


if __name__ == "__main__":
    unittest.main()
