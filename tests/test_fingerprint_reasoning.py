#!/usr/bin/env python3
"""Regression tests for same-record fingerprint combination reasoning."""
import hashlib
import json
import math
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import fingerprint_match as FM
import fingerprint_reasoning as FR


def feature_result(uid, states):
    groups = []
    for record, state in states.items():
        groups.append({
            "record": record,
            "sensor": "BECK",
            "state": state,
            "accepted": state == "fingerprint_present_on_qualified_record",
            "reason": "synthetic_control",
            "accepted_part_count": int(state == "fingerprint_present_on_qualified_record"),
            "required_part_count": 1,
            "physical_absence_proven": False,
        })
    return {
        "schema": FM.SCHEMA,
        "identity": {"entry": "Synthetic", "uid": uid},
        "state": next(iter(states.values()), "evidence_missing"),
        "record_groups": groups,
        "writeback_eligible": False,
    }


def rule(**changes):
    value = {
        "id": "synthetic_pair",
        "H_candidate": "synthetic candidate mechanism",
        "source": "synthetic execution control",
        "required_uids": ["F001", "F002"],
        "optional_uids": [],
        "writeback_eligible": False,
    }
    value.update(changes)
    return value


class FingerprintReasoningRegression(unittest.TestCase):
    def test_complete_same_record_group_supports_candidate_not_confirmation(self):
        result = FR.evaluate_rule(rule(), {
            "F001": feature_result("F001", {"R1": "fingerprint_present_on_qualified_record"}),
            "F002": feature_result("F002", {"R1": "fingerprint_present_on_qualified_record"}),
        })
        self.assertEqual(result["state"], "candidate_supported_not_confirmed")
        self.assertEqual(result["compatible_records"], ["R1"])
        self.assertFalse(result["mineral_attribution_proven"])
        self.assertFalse(result["score_computed"])

    def test_missing_required_member_remains_unresolved(self):
        result = FR.evaluate_rule(rule(), {
            "F001": feature_result("F001", {"R1": "fingerprint_present_on_qualified_record"}),
            "F002": feature_result("F002", {"R1": "evidence_missing"}),
        })
        self.assertEqual(result["state"], "unresolved_required_evidence_missing")
        self.assertEqual(result["records"][0]["missing_uids"], ["F002"])

    def test_qualified_conflict_contradicts_required_group(self):
        result = FR.evaluate_rule(rule(), {
            "F001": feature_result("F001", {"R1": "fingerprint_present_on_qualified_record"}),
            "F002": feature_result("F002", {"R1": "not_observed_on_qualified_record"}),
        })
        self.assertEqual(result["state"], "contradicted_on_qualified_record")
        self.assertEqual(result["records"][0]["violated_uids"], ["F002"])

    def test_cross_record_completion_is_forbidden(self):
        result = FR.evaluate_rule(rule(), {
            "F001": feature_result("F001", {"R1": "fingerprint_present_on_qualified_record"}),
            "F002": feature_result("F002", {"R2": "fingerprint_present_on_qualified_record"}),
        })
        self.assertEqual(result["state"], "unresolved_required_evidence_missing")
        self.assertEqual(result["compatible_records"], [])
        self.assertEqual(len(result["records"]), 2)
        self.assertTrue(all(row["missing_uids"] for row in result["records"]))

    def test_optional_conflict_remains_competing_evidence(self):
        result = FR.evaluate_rule(rule(required_uids=["F001"], optional_uids=["F002"]), {
            "F001": feature_result("F001", {"R1": "fingerprint_present_on_qualified_record"}),
            "F002": feature_result("F002", {"R1": "not_observed_on_qualified_record"}),
        })
        self.assertEqual(result["state"], "unresolved_competing_evidence")
        self.assertFalse(result["majority_vote_used"])

    def test_complementary_support_profile_preserves_roles_and_evidence_groups(self):
        configured = rule(
            required_uids=["F001", "F002"],
            optional_uids=["F003"],
            evidence_groups=[
                {"id": "electronic_family", "uids": ["F001", "F003"]},
                {"id": "vibrational_family", "uids": ["F002"]},
            ],
        )
        result = FR.evaluate_rule(configured, {
            uid: feature_result(uid, {"R1": "fingerprint_present_on_qualified_record"})
            for uid in ("F001", "F002", "F003")
        })
        profile = result["records"][0]["support_profile"]
        self.assertEqual(profile["compatible_fingerprint_count"], 3)
        self.assertEqual(profile["required_compatible_count"], 2)
        self.assertEqual(profile["optional_compatible_count"], 1)
        self.assertEqual(profile["compatible_evidence_group_count"], 2)
        self.assertFalse(profile["independent_evidence_established"])
        self.assertFalse(result["posterior_probability_computed"])
        self.assertEqual(result["state"], "candidate_supported_not_confirmed")

    def test_conflict_and_missing_members_are_visible_in_support_profile(self):
        conflict = FR.evaluate_rule(rule(), {
            "F001": feature_result("F001", {"R1": "fingerprint_present_on_qualified_record"}),
            "F002": feature_result("F002", {"R1": "not_observed_on_qualified_record"}),
        })["records"][0]["support_profile"]
        self.assertEqual(conflict["compatible_fingerprint_count"], 1)
        self.assertEqual(conflict["conflicting_fingerprint_count"], 1)
        missing = FR.evaluate_rule(rule(), {
            "F001": feature_result("F001", {"R1": "fingerprint_present_on_qualified_record"}),
            "F002": feature_result("F002", {"R1": "evidence_missing"}),
        })["records"][0]["support_profile"]
        self.assertEqual(missing["missing_fingerprint_count"], 1)
        self.assertFalse(missing["specificity_established"])

    def test_ungrouped_fingerprints_are_not_marked_as_independent_groups(self):
        result = FR.evaluate_rule(rule(), {
            "F001": feature_result("F001", {"R1": "fingerprint_present_on_qualified_record"}),
            "F002": feature_result("F002", {"R1": "fingerprint_present_on_qualified_record"}),
        })
        profile = result["records"][0]["support_profile"]
        self.assertEqual(profile["compatible_evidence_group_count"], 0)
        self.assertEqual(profile["evidence_grouping_status"], "not_declared_independence_unverified")
        self.assertEqual(profile["ungrouped_compatible_uids"], ["F001", "F002"])

    def test_required_external_evidence_cannot_be_replaced_by_fingerprints(self):
        result = FR.evaluate_rule(rule(required_uids=["F001"], required_external_evidence=["independent_phase_evidence"]), {
            "F001": feature_result("F001", {"R1": "fingerprint_present_on_qualified_record"}),
        })
        self.assertEqual(result["state"], "unresolved_required_evidence_missing")
        self.assertEqual(result["records"][0]["state"], "unresolved_required_evidence_missing")
    def test_external_evidence_keys_must_be_unique_and_nonoverlapping(self):
        with self.assertRaises(ValueError):
            FR.evaluate_rule(rule(required_uids=["F001"], required_external_evidence=["x", "x"]), {})
        with self.assertRaises(ValueError):
            FR.evaluate_rule(rule(required_uids=["F001"], required_external_evidence=["x"], optional_external_evidence=["x"]), {})


class FingerprintEndToEndRegression(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.x = [0.4 + index * 0.005 for index in range(241)]
        self.y = [1.0 - 0.25 * math.exp(-0.5 * ((value - 0.954) / 0.02) ** 2) for value in self.x]
        points = [[round(value, 4), round(reflectance, 6)] for value, reflectance in zip(self.x, self.y)]
        part = {
            "role": "interval", "source_uid": None, "curve": 0, "sensor": "BECK",
            "endpoint_source": "handle", "left": 0.90, "right": 1.05,
            "index_start": 0, "index_end": len(points) - 1,
            "point_count": len(points), "points": points,
        }
        canonical = json.dumps(part, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        part["sha256"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        self.features = [
            {"uid": uid, "feature_type": "band", "spectral_fingerprint": {
                "status": "recorded", "reason": None,
                "source_card_sha256": "synthetic-card", "parts": [dict(part)],
            }}
            for uid in ("F001", "F002")
        ]
        self.sample = {"entry": "Synthetic", "features": self.features}
        self.constraints = {uid: {"fit_constraint": 0.8, "depth_constraints": [0.01, None]} for uid in ("F001", "F002")}

    def tearDown(self):
        self.tempdir.cleanup()

    def repository(self):
        x, y = self.x, self.y
        cards_dir = Path(self.tempdir.name)

        class Repository:
            def curves(self, entry):
                return {
                    "card": "synthetic.html",
                    "curves": {"R1": {"sensor": "BECK", "x": x, "y": y}},
                    "source_basis": "synthetic_test",
                    "record_provenance": {},
                }

        repository = Repository()
        repository.cards_dir = cards_dir
        return repository

    def test_engine_to_combination_closes_the_loop(self):
        result = FR.evaluate_sample(self.sample, self.repository(), [rule()], constraints_by_uid=self.constraints)
        self.assertEqual(len(result["evaluations"]), 2)
        self.assertTrue(all(row["execution_type"] == "fingerprint_match" for row in result["evaluations"]))
        self.assertTrue(all(row["proposition_type"] == "band_observation" for row in result["evaluations"]))
        combination = result["fingerprint_reasoning"]["evaluations"][0]
        self.assertEqual(combination["state"], "candidate_supported_not_confirmed")
        self.assertEqual(combination["compatible_records"], ["R1"])
        self.assertEqual(result["summary"]["writeback_eligible_objects"], 0)

    def test_end_to_end_missing_constraints_blocks_candidate(self):
        result = FR.evaluate_sample(self.sample, self.repository(), [rule()])
        combination = result["fingerprint_reasoning"]["evaluations"][0]
        self.assertEqual(combination["state"], "unresolved_required_evidence_missing")
        self.assertEqual(combination["compatible_records"], [])
        self.assertTrue(all(row["evaluation"]["state"] == "evidence_missing" for row in result["evaluations"]))
    def test_absence_feature_becomes_missing_observation_not_run_failure(self):
        features = [dict(self.features[0]), dict(self.features[1], polarity="absent")]
        sample = dict(self.sample, features=features)
        result = FR.evaluate_sample(sample, self.repository(), [rule()], constraints_by_uid=self.constraints)
        combination = result["fingerprint_reasoning"]["evaluations"][0]
        self.assertEqual(combination["state"], "unresolved_required_evidence_missing")
        self.assertEqual(result["summary"]["non_fingerprint_evaluation_uids"], ["F002"])
        self.assertEqual(combination["records"][0]["missing_uids"], ["F002"])

    def test_measurement_metadata_constraints_are_not_overwritten_by_empty_config(self):
        metadata = {uid: {"fingerprint_constraints": self.constraints[uid]} for uid in ("F001", "F002")}
        result = FR.evaluate_sample(
            self.sample, self.repository(), [rule()],
            measurement_metadata_by_uid=metadata,
        )
        combination = result["fingerprint_reasoning"]["evaluations"][0]
        self.assertEqual(combination["state"], "candidate_supported_not_confirmed")

    def test_external_observations_pass_through_end_to_end(self):
        external = {"R1": {"independent_phase_evidence": {"state": "satisfied"}}}
        result = FR.evaluate_sample(
            self.sample, self.repository(),
            [rule(required_uids=["F001"], required_external_evidence=["independent_phase_evidence"])],
            constraints_by_uid=self.constraints,
            external_observations=external,
        )
        combination = result["fingerprint_reasoning"]["evaluations"][0]
        self.assertEqual(combination["state"], "candidate_supported_not_confirmed")
        self.assertTrue(combination["H_state"] == "candidate_not_independently_confirmed")

    def test_composite_contract_closes_engine_to_parent_candidate_loop(self):
        import copy
        features = copy.deepcopy(self.features)
        features.append(copy.deepcopy(features[1]))
        features[-1]["uid"] = "F003"
        sample = dict(self.sample, features=features)
        composite = {
            "id": "synthetic_main_right_shoulder",
            "parent_uid": "F001",
            "component_roles": {"F002": "main_component", "F003": "right_shoulder"},
            "position_order": ["F002", "F003"],
            "nominal_positions_um": {"F002": 0.954, "F003": 0.958},
            "position_tolerances_um": {"F002": 0.01, "F003": 0.01},
            "parent_interval_um": [0.90, 1.05],
            "source_minerals": {"F002": "source_main", "F003": "source_shoulder"},
            "relative_strength": {
                "metric": "shoulder_to_main_depth_ratio",
                "numerator_uid": "F003", "denominator_uid": "F002",
                "acceptance_range": [0.0, 1.0],
            },
        }
        configured = rule(
            required_uids=["F001", "F002", "F003"],
            composite_contracts=[composite],
        )
        constraints = dict(self.constraints, F003=self.constraints["F002"])
        result = FR.evaluate_sample(
            sample, self.repository(), [configured], constraints_by_uid=constraints,
            component_positions={"R1": {"F002": 0.954, "F003": 0.958}},
            component_strengths={"R1": {"F002": 0.2, "F003": 0.05}},
        )
        combination = result["fingerprint_reasoning"]["evaluations"][0]
        self.assertEqual(combination["state"], "candidate_supported_not_confirmed")
        self.assertEqual(result["summary"]["composite_contracts_evaluated"], 1)
        row = combination["records"][0]["composite_evaluations"][0]
        self.assertEqual(row["state"], "satisfied")
        self.assertFalse(row["parent_and_components_independent"])
        self.assertFalse(row["writeback_eligible"])
        self.assertEqual(row["relative_strength"]["value"], 0.25)
        self.assertFalse(row["relative_strength"]["structural_crystallinity_evaluated"])

    def test_saturation_peak_contract_closes_engine_to_typed_mechanism_loop(self):
        configured = rule(
            required_uids=["F001"],
            saturation_peak_contracts=[{
                "id": "synthetic_saturation_peak",
                "absorption_uid": "F001",
                "saturation_uid": "SATURATION",
                "peak_uid": "REFLECTANCE_PEAK",
                "reference_peak_position_um": 0.57,
                "peak_position_tolerance_um": 0.01,
                "absorption_position_range_um": [0.94, 0.97],
            }],
        )
        typed = {"R1": {
            "F001": {"state": "satisfied", "feature_type": "band", "position_um": 0.954, "geometry": "raw"},
            "SATURATION": {"state": "satisfied", "saturation_kind": "absorption", "direction": "short_wavelength"},
            "REFLECTANCE_PEAK": {"state": "satisfied", "feature_type": "peak", "position_um": 0.57, "geometry": "raw"},
        }}
        result = FR.evaluate_sample(
            self.sample, self.repository(), [configured],
            constraints_by_uid=self.constraints, typed_observations=typed,
        )
        combination = result["fingerprint_reasoning"]["evaluations"][0]
        self.assertEqual(combination["state"], "candidate_supported_not_confirmed")
        self.assertEqual(result["summary"]["saturation_peak_contracts_evaluated"], 1)
        self.assertEqual(result["summary"]["typed_observation_records_supplied"], ["R1"])
        row = combination["records"][0]["saturation_peak_evaluations"][0]
        self.assertEqual(row["state"], "satisfied")
        self.assertFalse(row["mechanism_causality_proven"])
        self.assertFalse(row["writeback_eligible"])


if __name__ == "__main__":
    unittest.main()
