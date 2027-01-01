#!/usr/bin/env python3
"""End-to-end contract tests for the repaired Hunt reasoning closure."""
import copy
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import diagnostic_decision as DD
import fingerprint_match as FM
import fingerprint_reasoning as FR
import hunt_rules as HR
import mechanism_audit as mechanism
import spectral_proposition_engine as SPE


def metadata(laboratory=True):
    return {
        "acquisition_context": "laboratory" if laboratory else None,
        "white_standard_correction": {
            "source": "synthetic_white", "standard": "synthetic_standard", "applied_to_record": True,
            "residual_max_abs": 0.0, "residual_tolerance_abs": 0.001,
        },
    }


def packet(wavelength):
    return {"identity": {"entry": "Synthetic", "uid": "F001"}, "source_proposition": {"target": {"wavelength": wavelength}}}


def pair(record="R1"):
    return {
        "record": record, "sensor": "SYNTH", "same_record_coverage": True,
        "components": {
            "1.4": {"status": "ok", "band_pos": 1.4, "depth": 0.1, "position_compatible": True, "geometry_status_before_noise": "ok"},
            "1.9": {"status": "ok", "band_pos": 1.9, "depth": 0.1, "position_compatible": True, "geometry_status_before_noise": "ok"},
        },
        "physical_absence_proven": False,
    }


class HuntClosureRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.registry = HR.load_registry()

    def rule(self, rule_id):
        return next(rule for rule in self.registry["rules"] if rule["id"] == rule_id)

    def water_observations(self, records=("R1",)):
        output = {}
        for rule in self.registry["rules"]:
            if rule["id"] in HR.WATER_RULE_IDS:
                output[rule["id"]] = HR.water_pair_observations(rule, [pair(record) for record in records])
        return output

    def context(self, wavelength, observations, meta=None, **kwargs):
        return HR.evaluate_hunt_context(
            {"entry": "Synthetic"}, {"uid": "F001"}, packet(wavelength), observations,
            registry=self.registry, measurement_metadata=metadata() if meta is None else meta, **kwargs,
        )

    def test_unknown_acquisition_is_not_laboratory_and_remote_is_not_applicable(self):
        unknown = self.context(1.4, self.water_observations(), meta={})
        self.assertTrue(all(row["state"] == "evidence_missing_measurement_preconditions" for row in unknown["candidates"]))
        self.assertFalse(any(row["compatible_records"] for row in unknown["candidates"]))
        laboratory = self.context(1.4, self.water_observations())
        molecular = next(row for row in laboratory["candidates"] if row["rule_id"] == "molecular_water_H2O")
        self.assertEqual(molecular["state"], "candidate_supported_not_confirmed")
        self.assertEqual(laboratory["guard_state"], "satisfied")
        self.assertEqual(laboratory["competition_state"], "competing_hypothesis_contradictions_present")
        remote = self.context(1.4, self.water_observations(), meta={"acquisition_context": "earth_atmosphere_remote"})
        self.assertTrue(all(row["state"] == "not_applicable" for row in remote["candidates"]))

    def test_engine_unknown_context_cannot_match_laboratory_water_candidates(self):
        library = json.loads((ROOT / "sample_parse_library.json").read_text(encoding="utf-8"))
        sample = next(sample for sample in library["samples"] if sample["entry"] == "Alum. 33+ Kaol. 33+ Musc. 33 AMX2")
        feature = next(feature for feature in sample["features"] if feature["uid"] == "F001")
        repository = SPE.CardRepository(mechanism.CARD_DIR)
        unknown = SPE.evaluate_feature(sample, feature, repository)
        self.assertFalse(any(row["state"] in {"candidate_supported_not_confirmed", "weak_candidate_supported_not_confirmed"} for row in unknown["hunt_context"]["candidates"] if row["rule_id"] in HR.WATER_RULE_IDS))
        laboratory = SPE.evaluate_feature(sample, feature, repository, measurement_metadata=metadata())
        molecular = next(row for row in laboratory["hunt_context"]["candidates"] if row["rule_id"] == "molecular_water_H2O")
        self.assertEqual(molecular["state"], "candidate_supported_not_confirmed")
        self.assertEqual(molecular["compatible_records"], [feature["source"]["record"]])
        self.assertEqual(laboratory["hunt_context"]["declared_record"], feature["source"]["record"])

    def test_absent_excluded_and_declared_record_scope_fail_closed(self):
        absent = self.context(1.4, self.water_observations(), polarity="absent")
        self.assertTrue(all(row["state"] == "not_applicable" for row in absent["candidates"]))
        excluded = self.context(1.4, self.water_observations(), feature_status="excluded_sample")
        self.assertTrue(all(row["state"] == "not_applicable" for row in excluded["candidates"]))
        other = self.context(1.4, self.water_observations(records=("R2",)), declared_record="R1")
        self.assertTrue(all(row["state"] == "evidence_missing_measurement_preconditions" for row in other["candidates"]))
        self.assertFalse(any(row["compatible_records"] for row in other["candidates"]))

    def test_explicit_record_filters_otherwise_qualified_sibling(self):
        observations = self.water_observations(("R1", "R2"))
        result = self.context(1.4, observations, declared_record="R1")
        water = next(r for r in result["candidates"] if r["rule_id"] == "molecular_water_H2O")
        self.assertEqual(water["compatible_records"], ["R1"])
        self.assertEqual([r["record"] for r in water["records"]], ["R1"])

    def test_non_testable_cannot_be_diagnostic_or_counterevidence(self):
        for status in ("ok", "noise_level"):
            result = dict(status=status, geometry_status_before_noise="ok", position_compatible=True,
                          diagnostic_availability="not_testable_channel_gap", observation_qualified=True,
                          observed_direction="rising")
            for kind in ("presence", "qualified_non_detection"):
                obs = HR.band_observation(result, kind)
                self.assertEqual(obs["state"], "evidence_missing")
                self.assertFalse(obs["qualified_non_detection"])
            self.assertEqual(HR.edge_observation(result, "rising")["state"], "evidence_missing")

    def test_longwave_white_reference_is_a_blocking_rule_prerequisite(self):
        rule = self.rule("carbonate_CO3_five_band_group")
        observations = {rule["id"]: {"R1": {component["id"]: {"state": "satisfied", "coverage": True} for component in rule["components"]}}}
        missing = self.context(2.35, observations, meta={"acquisition_context": "laboratory"})
        candidate = next(row for row in missing["candidates"] if row["rule_id"] == rule["id"])
        self.assertEqual(candidate["state"], "evidence_missing_measurement_preconditions")
        supplied = self.context(2.35, observations)
        candidate = next(row for row in supplied["candidates"] if row["rule_id"] == rule["id"])
        self.assertEqual(candidate["state"], "candidate_supported_not_confirmed")

    def test_AlOH_MgOH_dual_support_becomes_competing_not_two_winners(self):
        observations = {}
        for rule_id in ("AlOH_combination_pair", "MgOH_combination_pair"):
            rule = self.rule(rule_id)
            observations[rule_id] = {"R1": {component["id"]: {"state": "satisfied", "coverage": True} for component in rule["components"]}}
        result = self.context(2.2, observations)
        for rule_id in ("AlOH_combination_pair", "MgOH_combination_pair"):
            candidate = next(row for row in result["candidates"] if row["rule_id"] == rule_id)
            self.assertEqual(candidate["state"], "unresolved_competing_mechanisms")
            self.assertEqual(candidate["competing_mechanism_records"], ["R1"])
            self.assertEqual(candidate["compatible_records"], [])
            self.assertEqual(candidate["geometry_compatible_records"], ["R1"])
        self.assertEqual(result["hypothesis_state"], "unresolved_competing_mechanisms")
        self.assertEqual(result["competition_state"], "dual_support_requires_review")

    def test_weakness_requires_declared_threshold_and_strong_band_fails(self):
        base = {"status": "ok", "position_compatible": True, "geometry_status_before_noise": "ok", "depth": 0.1}
        self.assertEqual(HR.band_observation(base, weak_depth_max=0.05)["state"], "violated")
        weak = HR.band_observation(dict(base, depth=0.01), weak_depth_max=0.05)
        self.assertEqual(weak["state"], "satisfied")
        rule = self.rule("Fe3_weak_spin_forbidden_band")
        observations = {rule["id"]: {"R1": {rule["components"][0]["id"]: {"state": "satisfied", "coverage": True}}}}
        result = self.context(0.44, observations)
        candidate = next(row for row in result["candidates"] if row["rule_id"] == rule["id"])
        self.assertEqual(candidate["state"], "evidence_missing_weakness_definition")

    def test_DD_adapter_and_explicit_FM_Hunt_relation_close_on_same_record(self):
        hunt = self.context(1.4, self.water_observations())
        satisfied = DD.hunt_record_observation(hunt, "molecular_water_H2O", "R1")
        self.assertEqual(satisfied["state"], "satisfied")
        self.assertEqual(DD.hunt_record_observation(hunt, "molecular_water_H2O", "R2")["state"], "evidence_missing")
        oh = DD.hunt_record_observation(hunt, "hydroxyl_only_without_qualified_water", "R1")
        self.assertEqual(oh["state"], "violated")
        unknown = self.context(1.4, self.water_observations(), meta={})
        self.assertEqual(DD.hunt_record_observation(unknown, "molecular_water_H2O", "R1")["state"], "evidence_missing")
        fm = {
            "schema": FM.SCHEMA,
            "record_groups": [{"record": "R1", "state": "fingerprint_present_on_qualified_record", "accepted": True, "physical_absence_proven": False}],
            "writeback_eligible": False,
        }
        rule = {
            "id": "joint_FM_Hunt", "H_candidate": "joint candidate", "source": "synthetic_test",
            "required_uids": ["F001"],
            "hunt_requirements": [{"uid": "F001", "rule_id": "molecular_water_H2O", "required": True}],
            "writeback_eligible": False,
        }
        joint = FR.evaluate_rule(rule, {"F001": fm}, hunt_results={"F001": hunt})
        self.assertEqual(joint["state"], "candidate_supported_not_confirmed")
        trace = joint["records"][0]["trace_by_id"] if "trace_by_id" in joint["records"][0] else {row["observation"]: row for row in joint["records"][0]["ordered_trace"]}
        self.assertEqual(trace["hunt:F001:molecular_water_H2O"]["state"], "satisfied")
        self.assertEqual(joint["records"][0]["hunt_evaluations"][0]["record"], "R1")
        self.assertEqual(joint["hunt_requirements"], rule["hunt_requirements"])
        missing = FR.evaluate_rule(rule, {"F001": fm}, hunt_results={"F001": unknown})
        self.assertEqual(missing["state"], "unresolved_required_evidence_missing")
        self.assertFalse(joint["majority_vote_used"])
        self.assertEqual(joint["H_state"], "candidate_not_independently_confirmed")

    def test_not_testable_coverage_and_unimplemented_processes_are_explicit(self):
        band = HR.band_observation({"status": "not_testable_channel_gap", "diagnostic_availability": "not_testable_channel_gap"})
        self.assertFalse(band["coverage"])
        edge = HR.edge_observation({"status": "not_testable_no_spectrum_coverage", "diagnostic_availability": "not_testable_no_spectrum_coverage"}, "rising")
        self.assertFalse(edge["coverage"])
        result = self.context(1.4, self.water_observations())
        self.assertTrue(all(row["execution_state"] == "not_implemented" for row in result["candidate_only_processes_requiring_additional_evidence"]))
        self.assertEqual(result["guard_state_semantics"], "B_observation_availability_only_not_H_support_or_competition")
        self.assertTrue(result["unique_record_aggregation_required"])


if __name__ == "__main__":
    unittest.main()
