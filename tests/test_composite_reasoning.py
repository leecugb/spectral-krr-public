#!/usr/bin/env python3
"""Regression tests for executable composite main–shoulder reasoning."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import composite_reasoning as CMP
import fingerprint_match as FM
import fingerprint_reasoning as FR


def contract(**changes):
    value = {
        "id": "F001_composite",
        "parent_uid": "F001",
        "component_roles": {"F006": "main_component", "F005": "right_shoulder"},
        "position_order": ["F006", "F005"],
        "nominal_positions_um": {"F006": 1.39, "F005": 1.41},
        "position_tolerances_um": {"F006": 0.01, "F005": 0.01},
        "parent_interval_um": [1.30, 1.53],
        "source_minerals": {"F006": "pyrophyllite", "F005": "muscovite"},
    }
    value.update(changes)
    return value


def composite_rule(**changes):
    value = {
        "id": "pyrophyllite_muscovite_main_shoulder",
        "H_candidate": "ordered main–shoulder candidate",
        "source": "synthetic expert-model control",
        "required_uids": ["F001", "F006", "F005"],
        "optional_uids": [],
        "writeback_eligible": False,
        "composite_contracts": [contract()],
    }
    value.update(changes)
    return value


def feature_result(uid, states):
    groups = [{
        "record": record, "sensor": "ASDFR", "state": state,
        "accepted": state == "fingerprint_present_on_qualified_record",
        "reason": "synthetic_control", "accepted_part_count": 1,
        "required_part_count": 1, "physical_absence_proven": False,
    } for record, state in states.items()]
    return {
        "schema": FM.SCHEMA, "identity": {"entry": "Synthetic", "uid": uid},
        "state": next(iter(states.values()), "evidence_missing"),
        "record_groups": groups, "writeback_eligible": False,
    }


def results(states=None):
    states = states or {}
    return {
        uid: feature_result(uid, {"R1": states.get(uid, "fingerprint_present_on_qualified_record")})
        for uid in ("F001", "F006", "F005")
    }


def positions(main=1.395, shoulder=1.413):
    return {"R1": {"F006": main, "F005": shoulder}}


class CompositeContractValidation(unittest.TestCase):
    def test_valid_contract_and_component_roles(self):
        result = FR.evaluate_rule(composite_rule(), results(), component_positions=positions())
        self.assertEqual(result["state"], "candidate_supported_not_confirmed")
        row = result["records"][0]["composite_evaluations"][0]
        self.assertEqual(row["state"], "satisfied")
        self.assertEqual([c["role"] for c in row["components"]], ["main_component", "right_shoulder"])
        self.assertFalse(row["parent_and_components_independent"])
        self.assertFalse(result["mineral_attribution_proven"])
        self.assertFalse(result["nominal_positions_used_as_measurements"])

    def test_parent_must_be_required(self):
        with self.assertRaises(ValueError):
            FR.validate_rule(composite_rule(required_uids=["F006", "F005"]))

    def test_order_must_cover_all_components_once(self):
        with self.assertRaises(ValueError):
            FR.validate_rule(composite_rule(composite_contracts=[contract(position_order=["F006"])]))

    def test_nominal_and_tolerance_must_be_paired(self):
        with self.assertRaises(ValueError):
            FR.validate_rule(composite_rule(composite_contracts=[contract(position_tolerances_um={})]))

    def test_duplicate_composite_ids_fail_closed(self):
        with self.assertRaises(ValueError):
            FR.validate_rule(composite_rule(composite_contracts=[contract(), contract()]))


class CompositeExecution(unittest.TestCase):
    def test_missing_main_component_cannot_be_rescued_by_shoulder(self):
        result = FR.evaluate_rule(
            composite_rule(), results({"F006": "evidence_missing"}),
            component_positions=positions(),
        )
        self.assertEqual(result["state"], "unresolved_required_evidence_missing")
        row = result["records"][0]["composite_evaluations"][0]
        self.assertEqual(row["state"], "evidence_missing")

    def test_missing_shoulder_cannot_be_rescued_by_main_component(self):
        result = FR.evaluate_rule(
            composite_rule(), results({"F005": "evidence_missing"}),
            component_positions=positions(),
        )
        self.assertEqual(result["state"], "unresolved_required_evidence_missing")

    def test_missing_target_position_does_not_use_nominal_position(self):
        result = FR.evaluate_rule(composite_rule(), results(), component_positions={"R1": {"F006": 1.395}})
        self.assertEqual(result["state"], "unresolved_required_evidence_missing")
        row = result["records"][0]["composite_evaluations"][0]
        shoulder = row["components"][1]
        self.assertIsNone(shoulder["measured_position_um"])
        self.assertEqual(shoulder["nominal_position_um"], 1.41)

    def test_malformed_target_position_fails_closed(self):
        result = FR.evaluate_rule(
            composite_rule(), results(),
            component_positions={"R1": {"F006": 1.395, "F005": "not-a-number"}},
        )
        self.assertEqual(result["state"], "unresolved_required_evidence_missing")

    def test_malformed_position_mapping_fails_closed(self):
        result = FR.evaluate_rule(composite_rule(), results(), component_positions=["not-a-mapping"])
        self.assertEqual(result["state"], "unresolved_required_evidence_missing")

    def test_wrong_main_shoulder_order_contradicts_candidate(self):
        configured = contract(nominal_positions_um={}, position_tolerances_um={})
        result = FR.evaluate_rule(
            composite_rule(composite_contracts=[configured]), results(),
            component_positions=positions(main=1.43, shoulder=1.413),
        )
        self.assertEqual(result["state"], "contradicted_on_qualified_record")
        self.assertIn("component_position_order", result["records"][0]["composite_evaluations"][0]["reason"])

    def test_center_tolerance_excess_contradicts_candidate(self):
        result = FR.evaluate_rule(
            composite_rule(), results(), component_positions=positions(shoulder=1.44),
        )
        self.assertEqual(result["state"], "contradicted_on_qualified_record")

    def test_component_outside_parent_interval_contradicts_candidate(self):
        configured = contract(nominal_positions_um={}, position_tolerances_um={})
        result = FR.evaluate_rule(
            composite_rule(composite_contracts=[configured]), results(),
            component_positions=positions(main=1.20, shoulder=1.413),
        )
        self.assertEqual(result["state"], "contradicted_on_qualified_record")
        self.assertIn("component_outside_parent_interval", result["records"][0]["composite_evaluations"][0]["reason"])

    def test_cross_record_components_cannot_complete_composite(self):
        supplied = {
            "F001": feature_result("F001", {"R1": "fingerprint_present_on_qualified_record", "R2": "fingerprint_present_on_qualified_record"}),
            "F006": feature_result("F006", {"R1": "fingerprint_present_on_qualified_record"}),
            "F005": feature_result("F005", {"R2": "fingerprint_present_on_qualified_record"}),
        }
        all_positions = {"R1": {"F006": 1.395}, "R2": {"F005": 1.413}}
        result = FR.evaluate_rule(composite_rule(), supplied, component_positions=all_positions)
        self.assertEqual(result["state"], "unresolved_required_evidence_missing")
        self.assertEqual(result["compatible_records"], [])

    def test_source_minerals_are_provenance_only(self):
        result = FR.evaluate_rule(composite_rule(), results(), component_positions=positions())
        row = result["records"][0]["composite_evaluations"][0]
        self.assertTrue(all(c["source_mineral_is_provenance_not_target_identity"] for c in row["components"]))
        self.assertFalse(row["mineral_attribution_proven"])
        self.assertFalse(row["independent_evidence_established"])


def parent_main_contract(**changes):
    value = {
        "id": "F002_parent_main_left_shoulder",
        "parent_uid": "F002",
        "parent_role": "main_component",
        "component_roles": {"F004": "left_shoulder"},
        "position_order": ["F004", "F002"],
        "parent_interval_um": [1.376, 1.546],
        "source_minerals": {"F002": "alunite", "F004": "kaolinite"},
    }
    value.update(changes)
    return value


def parent_main_rule(**changes):
    value = {
        "id": "alunite_parent_main_kaolinite_left_shoulder",
        "H_candidate": "parent-carried alunite main with kaolinite left shoulder",
        "source": "synthetic execution control for the declared F002/F004 model",
        "required_uids": ["F002", "F004"],
        "optional_uids": [],
        "writeback_eligible": False,
        "composite_contracts": [parent_main_contract()],
    }
    value.update(changes)
    return value


def parent_main_results(parent_state="fingerprint_present_on_qualified_record"):
    return {
        "F002": feature_result("F002", {"R1": parent_state}),
        "F004": feature_result("F004", {"R1": "fingerprint_present_on_qualified_record"}),
    }


class ParentCarriedMainComposite(unittest.TestCase):
    def test_parent_main_plus_one_left_shoulder_is_valid_without_extra_main_uid(self):
        result = FR.evaluate_rule(
            parent_main_rule(), parent_main_results(),
            component_positions={"R1": {"F004": 1.394, "F002": 1.4}},
        )
        self.assertEqual(result["state"], "candidate_supported_not_confirmed")
        row = result["records"][0]["composite_evaluations"][0]
        self.assertTrue(row["parent_carries_main"])
        self.assertEqual([c["role"] for c in row["components"]], ["left_shoulder", "main_component"])
        self.assertEqual(result["required_uids"], ["F002", "F004"])
        self.assertFalse(row["parent_and_components_independent"])

    def test_parent_main_must_be_in_position_order(self):
        with self.assertRaises(ValueError):
            FR.validate_rule(parent_main_rule(composite_contracts=[parent_main_contract(position_order=["F004"])]))

    def test_container_parent_cannot_be_inserted_as_main_component(self):
        with self.assertRaises(ValueError):
            FR.validate_rule(parent_main_rule(composite_contracts=[parent_main_contract(parent_role="composite_parent")]))

    def test_reversed_left_shoulder_order_contradicts_candidate(self):
        result = FR.evaluate_rule(
            parent_main_rule(), parent_main_results(),
            component_positions={"R1": {"F004": 1.394, "F002": 1.39}},
        )
        self.assertEqual(result["state"], "contradicted_on_qualified_record")
        self.assertIn("component_position_order", result["records"][0]["composite_evaluations"][0]["reason"])

    def test_missing_parent_main_observation_remains_unresolved(self):
        result = FR.evaluate_rule(
            parent_main_rule(), parent_main_results(parent_state="evidence_missing"),
            component_positions={"R1": {"F004": 1.394, "F002": 1.4}},
        )
        self.assertEqual(result["state"], "unresolved_required_evidence_missing")

    def test_parent_nominal_position_cannot_replace_missing_measurement(self):
        configured = parent_main_contract(
            nominal_positions_um={"F002": 1.4},
            position_tolerances_um={"F002": 0.01},
        )
        result = FR.evaluate_rule(
            parent_main_rule(composite_contracts=[configured]), parent_main_results(),
            component_positions={"R1": {"F004": 1.394}},
        )
        self.assertEqual(result["state"], "unresolved_required_evidence_missing")
        parent = result["records"][0]["composite_evaluations"][0]["components"][1]
        self.assertIsNone(parent["measured_position_um"])
        self.assertEqual(parent["nominal_position_um"], 1.4)


def strength_contract(**changes):
    value = {
        "metric": "shoulder_to_main_depth_ratio",
        "numerator_uid": "F004",
        "denominator_uid": "F002",
    }
    value.update(changes)
    return value


def strength_rule(contract_changes=None):
    configured = parent_main_contract(relative_strength=strength_contract(**(contract_changes or {})))
    return parent_main_rule(composite_contracts=[configured])


def strength_inputs(shoulder=0.039870402096366275, main=0.17455218526660887):
    return {"R1": {"F004": shoulder, "F002": main}}


class RelativeStrengthEvaluation(unittest.TestCase):
    def test_declared_shoulder_main_depth_ratio_is_computed_without_crystallinity_classification(self):
        result = FR.evaluate_rule(
            strength_rule(), parent_main_results(),
            component_positions={"R1": {"F004": 1.394, "F002": 1.4}},
            component_strengths=strength_inputs(),
        )
        self.assertEqual(result["state"], "candidate_supported_not_confirmed")
        metric = result["records"][0]["composite_evaluations"][0]["relative_strength"]
        self.assertAlmostEqual(metric["value"], 0.039870402096366275 / 0.17455218526660887)
        self.assertEqual(metric["state"], "satisfied")
        self.assertFalse(metric["crystallinity_classification_performed"])
        self.assertFalse(metric["structural_crystallinity_evaluated"])
        self.assertFalse(metric["mixture_causality_proven"])

    def test_missing_shoulder_strength_remains_unresolved(self):
        result = FR.evaluate_rule(
            strength_rule(), parent_main_results(),
            component_positions={"R1": {"F004": 1.394, "F002": 1.4}},
            component_strengths={"R1": {"F002": 0.17455}},
        )
        self.assertEqual(result["state"], "unresolved_required_evidence_missing")
        self.assertIn("required_relative_strength_missing", result["records"][0]["composite_evaluations"][0]["reason"])

    def test_missing_main_strength_remains_unresolved(self):
        result = FR.evaluate_rule(
            strength_rule(), parent_main_results(),
            component_positions={"R1": {"F004": 1.394, "F002": 1.4}},
            component_strengths={"R1": {"F004": 0.03987}},
        )
        self.assertEqual(result["state"], "unresolved_required_evidence_missing")

    def test_zero_main_depth_fails_closed_without_infinity(self):
        result = FR.evaluate_rule(
            strength_rule(), parent_main_results(),
            component_positions={"R1": {"F004": 1.394, "F002": 1.4}},
            component_strengths=strength_inputs(main=0),
        )
        self.assertEqual(result["state"], "unresolved_required_evidence_missing")
        self.assertIsNone(result["records"][0]["composite_evaluations"][0]["relative_strength"]["value"])

    def test_negative_shoulder_depth_is_invalid_geometry(self):
        result = FR.evaluate_rule(
            strength_rule(), parent_main_results(),
            component_positions={"R1": {"F004": 1.394, "F002": 1.4}},
            component_strengths=strength_inputs(shoulder=-0.01),
        )
        self.assertEqual(result["state"], "unresolved_required_evidence_missing")

    def test_relative_strength_outside_declared_range_contradicts_candidate(self):
        configured = strength_rule({"acceptance_range": [0.3, 1.0]})
        result = FR.evaluate_rule(
            configured, parent_main_results(),
            component_positions={"R1": {"F004": 1.394, "F002": 1.4}},
            component_strengths=strength_inputs(),
        )
        self.assertEqual(result["state"], "contradicted_on_qualified_record")
        self.assertIn("relative_strength_constraint", result["records"][0]["composite_evaluations"][0]["reason"])

    def test_malformed_strength_fails_closed(self):
        result = FR.evaluate_rule(
            strength_rule(), parent_main_results(),
            component_positions={"R1": {"F004": 1.394, "F002": 1.4}},
            component_strengths={"R1": {"F004": "bad", "F002": 0.17455}},
        )
        self.assertEqual(result["state"], "unresolved_required_evidence_missing")

    def test_strength_metric_must_be_supported(self):
        with self.assertRaises(ValueError):
            FR.validate_rule(strength_rule({"metric": "invented_crystallinity_score"}))

    def test_strength_endpoints_must_be_ordered_components(self):
        with self.assertRaises(ValueError):
            FR.validate_rule(strength_rule({"numerator_uid": "F999"}))

    def test_strength_endpoints_must_differ(self):
        with self.assertRaises(ValueError):
            FR.validate_rule(strength_rule({"numerator_uid": "F002"}))

    def test_strength_acceptance_range_must_be_valid(self):
        with self.assertRaises(ValueError):
            FR.validate_rule(strength_rule({"acceptance_range": [0.8, 0.2]}))

    def test_cross_record_strength_cannot_complete_composite(self):
        supplied = {
            "F002": feature_result("F002", {"R1": "fingerprint_present_on_qualified_record"}),
            "F004": feature_result("F004", {"R2": "fingerprint_present_on_qualified_record"}),
        }
        result = FR.evaluate_rule(
            strength_rule(), supplied,
            component_positions={"R1": {"F002": 1.4}, "R2": {"F004": 1.394}},
            component_strengths={"R1": {"F002": 0.17455}, "R2": {"F004": 0.03987}},
        )
        self.assertEqual(result["state"], "unresolved_required_evidence_missing")
        self.assertEqual(result["compatible_records"], [])

    def test_relative_strength_also_works_with_container_parent_mode(self):
        configured = contract(relative_strength={
            "metric": "shoulder_to_main_depth_ratio",
            "numerator_uid": "F005", "denominator_uid": "F006",
        })
        result = FR.evaluate_rule(
            composite_rule(composite_contracts=[configured]), results(),
            component_positions=positions(),
            component_strengths={"R1": {"F005": 0.04, "F006": 0.17}},
        )
        self.assertEqual(result["state"], "candidate_supported_not_confirmed")
        self.assertAlmostEqual(
            result["records"][0]["composite_evaluations"][0]["relative_strength"]["value"],
            0.04 / 0.17,
        )


def masked_contract(**changes):
    value = {
        "id": "F003_alunite_truncated_by_F005",
        "parent_uid": "F003",
        "parent_role": "main_component",
        "component_roles": {"F008": "short_wavelength_member"},
        "position_order": ["F008", "F003"],
        "parent_interval_um": [1.462, 1.519],
        "source_minerals": {"F003": "alunite", "F008": "alunite"},
        "masking": {
            "component_uid": "F008",
            "masked_by_uid": "F005",
            "mode": "truncated",
            "masking_side": "right_edge",
            "allow_outside_parent_interval": True,
            "masker_interval_um": [1.364, 1.432],
            "component_role_in_masker": "right_shoulder",
            "masker_source_mineral": "dickite",
        },
    }
    value.update(changes)
    return value


def masked_rule(**changes):
    value = {
        "id": "alunite_short_member_dickite_right_shoulder",
        "H_candidate": "truncated alunite short member forming the Dickite right shoulder",
        "source": "synthetic masking execution control",
        "required_uids": ["F003", "F008", "F005"],
        "optional_uids": [],
        "writeback_eligible": False,
        "composite_contracts": [masked_contract()],
    }
    value.update(changes)
    return value


def masked_results(states=None):
    states = states or {}
    return {
        uid: feature_result(uid, {"R1": states.get(uid, "fingerprint_present_on_qualified_record")})
        for uid in ("F003", "F008", "F005")
    }


def masked_positions(component=1.42, parent=1.495, masker=1.415):
    return {"R1": {"F008": component, "F003": parent, "F005": masker}}


class MaskingAndTruncationExecution(unittest.TestCase):
    def test_truncated_short_member_can_also_be_masker_right_shoulder(self):
        result = FR.evaluate_rule(masked_rule(), masked_results(), component_positions=masked_positions())
        self.assertEqual(result["state"], "candidate_supported_not_confirmed")
        row = result["records"][0]["composite_evaluations"][0]
        masking = row["masking"]
        self.assertEqual(masking["state"], "satisfied")
        self.assertEqual(masking["component_role_in_masker"], "right_shoulder")
        self.assertEqual(masking["masker_source_mineral"], "dickite")
        self.assertTrue(masking["containment_exception_applied"])
        self.assertEqual(masking["containment_exception_uids"], ["F008"])
        self.assertFalse(masking["physical_absence_proven"])
        self.assertFalse(masking["masking_causality_proven"])
        self.assertFalse(row["parent_and_components_independent"])

    def test_masked_component_outside_parent_interval_requires_explicit_exception(self):
        configured = masked_contract()
        configured["masking"]["allow_outside_parent_interval"] = False
        result = FR.evaluate_rule(
            masked_rule(composite_contracts=[configured]), masked_results(),
            component_positions=masked_positions(),
        )
        self.assertEqual(result["state"], "contradicted_on_qualified_record")
        self.assertIn("component_outside_parent_interval", result["records"][0]["composite_evaluations"][0]["reason"])

    def test_wrong_masking_edge_direction_contradicts_candidate(self):
        result = FR.evaluate_rule(
            masked_rule(), masked_results(), component_positions=masked_positions(component=1.40),
        )
        self.assertEqual(result["state"], "contradicted_on_qualified_record")
        self.assertIn("masking_geometry_constraint", result["records"][0]["composite_evaluations"][0]["reason"])

    def test_missing_masker_position_remains_unresolved(self):
        positions = masked_positions()
        del positions["R1"]["F005"]
        result = FR.evaluate_rule(masked_rule(), masked_results(), component_positions=positions)
        self.assertEqual(result["state"], "unresolved_required_evidence_missing")
        self.assertIn("required_masking_geometry_missing", result["records"][0]["composite_evaluations"][0]["reason"])

    def test_missing_masker_observation_remains_unresolved(self):
        result = FR.evaluate_rule(
            masked_rule(), masked_results({"F005": "evidence_missing"}),
            component_positions=masked_positions(),
        )
        self.assertEqual(result["state"], "unresolved_required_evidence_missing")

    def test_missing_masked_component_remains_unresolved_not_absent(self):
        result = FR.evaluate_rule(
            masked_rule(), masked_results({"F008": "evidence_missing"}),
            component_positions=masked_positions(),
        )
        self.assertEqual(result["state"], "unresolved_required_evidence_missing")
        self.assertFalse(result["records"][0]["composite_evaluations"][0]["masking"]["physical_absence_proven"])

    def test_submerged_component_without_independent_position_is_unresolved(self):
        configured = masked_contract()
        configured["masking"]["mode"] = "submerged"
        result = FR.evaluate_rule(
            masked_rule(composite_contracts=[configured]), masked_results(),
            component_positions={"R1": {"F003": 1.495, "F005": 1.415}},
        )
        self.assertEqual(result["state"], "unresolved_required_evidence_missing")
        self.assertFalse(result["records"][0]["composite_evaluations"][0]["physical_absence_proven"])

    def test_masker_must_be_a_separate_required_rule_member(self):
        configured = masked_contract()
        configured["masking"]["masked_by_uid"] = "F999"
        with self.assertRaises(ValueError):
            FR.validate_rule(masked_rule(composite_contracts=[configured]))

    def test_masking_mode_and_side_are_controlled_vocabularies(self):
        for field, value in [("mode", "invented"), ("masking_side", "unknown_side")]:
            configured = masked_contract()
            configured["masking"][field] = value
            with self.assertRaises(ValueError):
                FR.validate_rule(masked_rule(composite_contracts=[configured]))

    def test_masking_interval_violation_contradicts_candidate(self):
        result = FR.evaluate_rule(
            masked_rule(), masked_results(), component_positions=masked_positions(component=1.45),
        )
        self.assertEqual(result["state"], "contradicted_on_qualified_record")
        self.assertIn("masking_geometry_constraint", result["records"][0]["composite_evaluations"][0]["reason"])


def doublet_contract(**changes):
    value = {
        "id": "synthetic_complete_doublet",
        "parent_uid": "LONG_MEMBER",
        "parent_role": "main_component",
        "component_roles": {"SHORT_MEMBER": "short_wavelength_member"},
        "position_order": ["SHORT_MEMBER", "LONG_MEMBER"],
        "parent_interval_um": [1.30, 1.55],
        "source_minerals": {"SHORT_MEMBER": "source_phase", "LONG_MEMBER": "source_phase"},
        "doublet_members": {
            "short_wavelength_uid": "SHORT_MEMBER",
            "long_wavelength_uid": "LONG_MEMBER",
            "separation_range_um": [0.02, 0.10],
        },
        "relative_strength": {
            "metric": "short_to_long_depth_ratio",
            "numerator_uid": "SHORT_MEMBER",
            "denominator_uid": "LONG_MEMBER",
        },
    }
    value.update(changes)
    return value


def doublet_rule(**changes):
    value = {
        "id": "generic_short_long_main_band_membership",
        "H_candidate": "generic doublet with two preserved main-band members",
        "source": "synthetic doublet execution control",
        "required_uids": ["SHORT_MEMBER", "LONG_MEMBER"],
        "optional_uids": [],
        "writeback_eligible": False,
        "composite_contracts": [doublet_contract()],
    }
    value.update(changes)
    return value


def doublet_results(states=None):
    states = states or {}
    return {
        uid: feature_result(uid, {"R1": states.get(uid, "fingerprint_present_on_qualified_record")})
        for uid in ("SHORT_MEMBER", "LONG_MEMBER")
    }


def doublet_positions(short=1.40, long=1.45):
    return {"R1": {"SHORT_MEMBER": short, "LONG_MEMBER": long}}


class DoubletMembershipExecution(unittest.TestCase):
    def test_two_preserved_main_band_members_form_doublet_candidate(self):
        result = FR.evaluate_rule(
            doublet_rule(), doublet_results(), component_positions=doublet_positions(),
            component_strengths={"R1": {"SHORT_MEMBER": 0.02, "LONG_MEMBER": 0.05}},
        )
        self.assertEqual(result["state"], "candidate_supported_not_confirmed")
        row = result["records"][0]["composite_evaluations"][0]
        relation = row["doublet"]
        self.assertEqual(relation["state"], "satisfied")
        self.assertAlmostEqual(relation["separation_um"], 0.05)
        self.assertFalse(relation["member_relation_is_shoulder_inference"])
        self.assertFalse(relation["phase_identity_proven"])
        self.assertFalse(relation["crystallinity_evaluated"])
        ratio = row["relative_strength"]
        self.assertEqual(ratio["formula"], "short_wavelength_depth / long_wavelength_depth")
        self.assertAlmostEqual(ratio["value"], 0.4)
        self.assertFalse(ratio["crystallinity_classification_performed"])

    def test_wrong_short_long_order_contradicts_candidate(self):
        result = FR.evaluate_rule(
            doublet_rule(), doublet_results(),
            component_positions=doublet_positions(short=1.50, long=1.45),
        )
        self.assertEqual(result["state"], "contradicted_on_qualified_record")
        self.assertIn("doublet_membership_constraint", result["records"][0]["composite_evaluations"][0]["reason"])

    def test_doublet_separation_outside_declared_range_contradicts_candidate(self):
        configured = doublet_contract()
        configured["doublet_members"]["separation_range_um"] = [0.06, 0.10]
        result = FR.evaluate_rule(
            doublet_rule(composite_contracts=[configured]), doublet_results(),
            component_positions=doublet_positions(),
        )
        self.assertEqual(result["state"], "contradicted_on_qualified_record")
        self.assertIn("doublet_membership_constraint", result["records"][0]["composite_evaluations"][0]["reason"])

    def test_missing_doublet_member_position_remains_unresolved(self):
        result = FR.evaluate_rule(
            doublet_rule(), doublet_results(),
            component_positions={"R1": {"LONG_MEMBER": 1.45}},
            component_strengths={"R1": {"SHORT_MEMBER": 0.02, "LONG_MEMBER": 0.05}},
        )
        self.assertEqual(result["state"], "unresolved_required_evidence_missing")

    def test_missing_long_band_observation_remains_unresolved(self):
        result = FR.evaluate_rule(
            doublet_rule(), doublet_results({"LONG_MEMBER": "evidence_missing"}),
            component_positions=doublet_positions(),
            component_strengths={"R1": {"SHORT_MEMBER": 0.02, "LONG_MEMBER": 0.05}},
        )
        self.assertEqual(result["state"], "unresolved_required_evidence_missing")

    def test_doublet_validation_rejects_inverted_declared_order(self):
        with self.assertRaises(ValueError):
            FR.validate_rule(doublet_rule(composite_contracts=[doublet_contract(position_order=["LONG_MEMBER", "SHORT_MEMBER"])]))

    def test_doublet_separation_range_must_be_valid(self):
        configured = doublet_contract()
        configured["doublet_members"]["separation_range_um"] = [0.1, 0.02]
        with self.assertRaises(ValueError):
            FR.validate_rule(doublet_rule(composite_contracts=[configured]))

    def test_doublet_members_must_be_distinct_ordered_uids(self):
        configured = doublet_contract()
        configured["doublet_members"]["long_wavelength_uid"] = "UNDECLARED_MEMBER"
        with self.assertRaises(ValueError):
            FR.validate_rule(doublet_rule(composite_contracts=[configured]))

    def test_doublet_also_supports_container_parent_with_two_component_uids(self):
        configured = doublet_contract(
            parent_uid="PARENT",
            parent_role="composite_parent",
            component_roles={
                "SHORT_MEMBER": "short_wavelength_member",
                "LONG_MEMBER": "long_wavelength_member",
            },
            position_order=["SHORT_MEMBER", "LONG_MEMBER"],
            source_minerals={},
            relative_strength=None,
        )
        configured.pop("relative_strength", None)
        configured_rule = doublet_rule(required_uids=["PARENT", "SHORT_MEMBER", "LONG_MEMBER"], composite_contracts=[configured])
        supplied = {
            uid: feature_result(uid, {"R1": "fingerprint_present_on_qualified_record"})
            for uid in ("PARENT", "SHORT_MEMBER", "LONG_MEMBER")
        }
        result = FR.evaluate_rule(configured_rule, supplied, component_positions=doublet_positions())
        self.assertEqual(result["state"], "candidate_supported_not_confirmed")
        relation = result["records"][0]["composite_evaluations"][0]["doublet"]
        self.assertEqual(relation["relation"], "same_doublet_main_band_membership")
        self.assertFalse(relation["member_relation_is_shoulder_inference"])


if __name__ == "__main__":
    unittest.main()
