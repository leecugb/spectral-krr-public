#!/usr/bin/env python3
"""Regression tests for absorption-saturation–reflectance-peak reasoning."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import fingerprint_match as FM
import fingerprint_reasoning as FR
import saturation_peak_reasoning as SP


def feature_result(uid, states):
    return {
        "schema": FM.SCHEMA,
        "identity": {"entry": "Synthetic", "uid": uid},
        "record_groups": [
            {
                "record": record,
                "sensor": "SYNTHETIC",
                "state": state,
                "accepted": state == "fingerprint_present_on_qualified_record",
                "reason": "synthetic_control",
                "physical_absence_proven": False,
            }
            for record, state in states.items()
        ],
        "writeback_eligible": False,
    }


def mechanism_rule(**contract_changes):
    contract = {
        "id": "synthetic_saturation_peak",
        "absorption_uid": "ABSORPTION",
        "saturation_uid": "SATURATION",
        "peak_uid": "REFLECTANCE_PEAK",
        "reference_peak_position_um": 0.5675,
        "peak_position_tolerance_um": 0.01,
        "absorption_position_range_um": [0.68, 0.75],
    }
    contract.update(contract_changes)
    return {
        "id": "synthetic_saturation_peak_rule",
        "H_candidate": "absorption saturation may generate a reflectance peak",
        "source": "synthetic execution control",
        "required_uids": ["ABSORPTION"],
        "optional_uids": [],
        "saturation_peak_contracts": [contract],
        "writeback_eligible": False,
    }


def typed_observations():
    return {
        "R1": {
            "ABSORPTION": {
                "state": "satisfied", "feature_type": "band",
                "position_um": 0.72, "geometry": "raw",
            },
            "SATURATION": {
                "state": "satisfied", "saturation_kind": "absorption",
                "direction": "short_wavelength",
            },
            "REFLECTANCE_PEAK": {
                "state": "satisfied", "feature_type": "peak",
                "position_um": 0.5675, "geometry": "raw",
            },
        },
    }


def evaluate(rule=None, typed=None, states=None):
    return FR.evaluate_rule(
        rule or mechanism_rule(),
        {"ABSORPTION": feature_result("ABSORPTION", states or {"R1": "fingerprint_present_on_qualified_record"})},
        typed_observations=typed_observations() if typed is None else typed,
    )


class SaturationPeakReasoningRegression(unittest.TestCase):
    def test_complete_typed_mechanism_supports_candidate_only(self):
        result = evaluate()
        self.assertEqual(result["state"], "candidate_supported_not_confirmed")
        row = result["records"][0]["saturation_peak_evaluations"][0]
        self.assertEqual(row["state"], "satisfied")
        self.assertEqual(row["absorption_position_um"], 0.72)
        self.assertEqual(row["peak_position_um"], 0.5675)
        self.assertEqual(row["H_state"], "candidate_not_independently_confirmed")
        self.assertTrue(row["absorption_saturation_not_detector_saturation"])
        self.assertTrue(row["peak_is_not_absorption_minimum"])
        self.assertFalse(row["mechanism_causality_proven"])
        self.assertFalse(row["mineral_attribution_proven"])
        self.assertFalse(row["writeback_eligible"])

    def test_missing_peak_geometry_remains_unresolved(self):
        typed = typed_observations()
        typed["R1"]["REFLECTANCE_PEAK"] = {
            "state": "evidence_missing", "feature_type": "peak", "reason": "geometry_unresolved",
        }
        result = evaluate(typed=typed)
        self.assertEqual(result["state"], "unresolved_required_evidence_missing")
        row = result["records"][0]["saturation_peak_evaluations"][0]
        self.assertIn("peak_observation", row["reason"])
        self.assertIn("peak_position", row["reason"])

    def test_wrong_peak_type_is_not_accepted_as_reflectance_peak(self):
        typed = typed_observations()
        typed["R1"]["REFLECTANCE_PEAK"]["feature_type"] = "band"
        result = evaluate(typed=typed)
        self.assertEqual(result["state"], "contradicted_on_qualified_record")
        self.assertIn("peak_observation_type", result["records"][0]["saturation_peak_evaluations"][0]["reason"])

    def test_detector_saturation_cannot_substitute_for_absorption_saturation(self):
        typed = typed_observations()
        typed["R1"]["SATURATION"]["saturation_kind"] = "detector"
        result = evaluate(typed=typed)
        self.assertEqual(result["state"], "contradicted_on_qualified_record")
        self.assertIn("saturation_type_or_direction", result["records"][0]["saturation_peak_evaluations"][0]["reason"])

    def test_wrong_saturation_direction_is_violated(self):
        typed = typed_observations()
        typed["R1"]["SATURATION"]["direction"] = "long_wavelength"
        self.assertEqual(evaluate(typed=typed)["state"], "contradicted_on_qualified_record")

    def test_missing_saturation_is_unresolved_not_violated(self):
        typed = typed_observations()
        del typed["R1"]["SATURATION"]
        result = evaluate(typed=typed)
        self.assertEqual(result["state"], "unresolved_required_evidence_missing")
        row = result["records"][0]["saturation_peak_evaluations"][0]
        self.assertNotIn("saturation_type_or_direction", row["reason"])
        self.assertIn("saturation_observation", row["reason"])

    def test_peak_position_tolerance_is_enforced(self):
        typed = typed_observations()
        typed["R1"]["REFLECTANCE_PEAK"]["position_um"] = 0.59
        result = evaluate(typed=typed)
        self.assertEqual(result["state"], "contradicted_on_qualified_record")
        self.assertIn("peak_position_tolerance", result["records"][0]["saturation_peak_evaluations"][0]["reason"])

    def test_absorption_position_range_is_enforced(self):
        typed = typed_observations()
        typed["R1"]["ABSORPTION"]["position_um"] = 0.80
        self.assertEqual(evaluate(typed=typed)["state"], "contradicted_on_qualified_record")

    def test_absorption_position_requires_typed_measurement(self):
        typed = typed_observations()
        del typed["R1"]["ABSORPTION"]
        result = evaluate(typed=typed)
        self.assertEqual(result["state"], "unresolved_required_evidence_missing")
        row = result["records"][0]["saturation_peak_evaluations"][0]
        self.assertIn("absorption_position", row["reason"])
        self.assertEqual(row["absorption_position_source"], "same_record_typed_measurement_not_FM_nominal_position")

    def test_malformed_positions_fail_closed(self):
        for uid in ("ABSORPTION", "REFLECTANCE_PEAK"):
            with self.subTest(uid=uid):
                typed = typed_observations()
                typed["R1"][uid]["position_um"] = "not-a-position"
                self.assertEqual(evaluate(typed=typed)["state"], "unresolved_required_evidence_missing")

    def test_cross_record_completion_is_forbidden(self):
        typed = typed_observations()
        typed["R2"] = {"REFLECTANCE_PEAK": typed["R1"].pop("REFLECTANCE_PEAK")}
        result = evaluate(typed=typed)
        self.assertEqual(result["state"], "unresolved_required_evidence_missing")
        self.assertEqual(result["compatible_records"], [])
        self.assertEqual(len(result["records"]), 1)

    def test_mixed_raw_cr_geometry_is_flagged_without_blocking_candidate(self):
        typed = typed_observations()
        typed["R1"]["ABSORPTION"]["geometry"] = "CR"
        row = evaluate(typed=typed)["records"][0]["saturation_peak_evaluations"][0]
        self.assertTrue(row["mixed_raw_CR_geometry_requires_review"])
        self.assertEqual(row["state"], "satisfied")
        self.assertFalse(row["mechanism_causality_proven"])

    def test_contract_validation_rejects_ambiguous_or_malformed_rules(self):
        cases = [
            {"peak_uid": "ABSORPTION"},
            {"absorption_uid": "NOT_REQUIRED"},
            {"reference_peak_position_um": None},
            {"peak_position_tolerance_um": 0.0},
            {"absorption_position_range_um": [0.75, 0.68]},
        ]
        for changes in cases:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                FR.validate_rule(mechanism_rule(**changes))
        configured = mechanism_rule()
        configured["required_uids"].append("REFLECTANCE_PEAK")
        with self.assertRaises(ValueError):
            FR.validate_rule(configured)
        for malformed in ({}, [None]):
            with self.subTest(malformed=malformed), self.assertRaises(ValueError):
                configured = mechanism_rule()
                configured["saturation_peak_contracts"] = malformed
                FR.validate_rule(configured)

    def test_summary_and_hypothesis_contract_preserve_boundaries(self):
        result = FR.evaluate_rule_set(
            [mechanism_rule()],
            {"ABSORPTION": feature_result("ABSORPTION", {"R1": "fingerprint_present_on_qualified_record"})},
            typed_observations=typed_observations(),
        )
        self.assertEqual(result["summary"]["saturation_peak_contracts_evaluated"], 1)
        self.assertFalse(result["summary"]["saturation_peak_mechanism_causality_proven"])
        self.assertFalse(result["summary"]["absorption_saturation_is_detector_saturation"])
        contract = result["evaluations"][0]["hypothesis_contract"]
        self.assertFalse(contract["saturation_peak_position_compatibility_proves_causality"])
        self.assertIn("saturation_peak:synthetic_saturation_peak", contract["ordered_observations"])

    def test_no_reference_constraint_does_not_invent_position_accuracy_claim(self):
        configured = mechanism_rule(
            reference_peak_position_um=None,
            peak_position_tolerance_um=None,
            absorption_position_range_um=None,
        )
        row = evaluate(rule=configured)["records"][0]["saturation_peak_evaluations"][0]
        self.assertEqual(row["state"], "satisfied")
        self.assertNotIn("peak_position_offset_um", row)
        self.assertFalse(row["mechanism_causality_proven"])


if __name__ == "__main__":
    unittest.main()
