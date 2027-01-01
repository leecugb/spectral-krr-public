#!/usr/bin/env python3
"""Regression tests for card-relation and adjudication-aware reasoning."""
import csv
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import fingerprint_match as FM
import fingerprint_reasoning as FR
import relation_contracts as REL
import review_context as RC
import spectral_semantics as SS
import spectral_proposition_engine as SPE


def synthetic_sample():
    return {
        "entry": "Synthetic",
        "groups": ["phase_a", "phase_b"],
        "sentences": [{"id": "S01", "text": "The two main bands form a doublet."}],
        "features": [
            {
                "uid": "PARENT", "entry": "Synthetic", "feature_type": "feature_region",
                "wavelength": 1.0, "interval": [0.90, 1.10], "value_kind": "range_interval",
                "role": "range", "polarity": "present", "modifiers": ["doublet"],
                "component_uids": ["SHORT", "LONG"], "status": "ok",
                "semantic": "a composite doublet", "computed_semantic": "doublet region",
                "sentence_ids": ["S01"], "source": {"record": "R1"},
            },
            {
                "uid": "SHORT", "entry": "Synthetic", "feature_type": "band",
                "wavelength": 0.95, "role": "position", "polarity": "present",
                "attributions": ["phase_a"], "parent_uid": "PARENT", "status": "ok",
                "semantic": "short member", "computed_semantic": "short member",
                "sentence_ids": ["S01"], "source": {"record": "R1"},
                "vector": {"cr_band_pos": 0.951, "depth": 0.10},
            },
            {
                "uid": "LONG", "entry": "Synthetic", "feature_type": "band",
                "wavelength": 1.05, "role": "position", "polarity": "present",
                "attributions": ["phase_b"], "parent_uid": "PARENT", "status": "ok",
                "semantic": "long member", "computed_semantic": "long member",
                "sentence_ids": ["S01"], "source": {"record": "R1"},
                "vector": {"cr_band_pos": 1.051, "depth": 0.08},
            },
        ],
    }


def review_context():
    return {
        "source_change_id": "Synthetic-r1", "source_export_revision": 1,
        "sample": {"verdict": "corrected", "recorded": True},
        "features": {"PARENT": {
            "verdict": "corrected", "rationale": "reviewed doublet relation", "recorded": True,
            "support_weight": None, "rationale_is_executable_rule": False,
        }},
        "verdict_changes_support": False, "writeback_eligible": False,
    }


class ReviewContextTests(unittest.TestCase):
    def test_current_ledger_and_history_preserve_review_without_support_weight(self):
        library = {"version_control": {"history": [{
            "source_sample": "Synthetic", "change_id": "Synthetic-r1", "revision": 1,
            "source_export_revision": 1,
            "review": {"verdict": "corrected", "rationale": "sample reviewed", "reviewer": "Reviewer"},
        }]}}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "ledger.csv"
            with path.open("w", encoding="utf-8-sig", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=[
                    "entry", "uid", "verdict", "note", "reviewer", "reviewed_at",
                    "review_confidence", "review_evidence", "source_change_id", "source_export_revision",
                ])
                writer.writeheader()
                writer.writerow({
                    "entry": "Synthetic", "uid": "PARENT", "verdict": "corrected",
                    "note": "relation reviewed", "reviewer": "Reviewer", "reviewed_at": "2026-12-27",
                    "review_confidence": "not_assessed", "review_evidence": "sample:Synthetic",
                    "source_change_id": "srv-1", "source_export_revision": "1",
                })
            context = RC.load_adjudication_context(library, "Synthetic", path)
        feature = context["features"]["PARENT"]
        self.assertEqual(feature["rationale"], "relation reviewed")
        self.assertIsNone(feature["support_weight"])
        self.assertFalse(feature["verdict_is_evidence_weight"])
        self.assertFalse(feature["rationale_is_executable_rule"])
        self.assertEqual(context["source_change_id"], "Synthetic-r1")

    def test_semantic_packet_preserves_structure_and_review_without_changing_B(self):
        sample = synthetic_sample()
        parent = sample["features"][0]
        packet = SS.build_packet(sample, parent, adjudication_context=review_context())
        self.assertEqual(packet["structure_relation"]["component_uids"], ["SHORT", "LONG"])
        self.assertEqual(packet["adjudication"]["feature_review"]["rationale"], "reviewed doublet relation")
        self.assertIsNone(packet["adjudication"]["verdict_support_weight"])
        self.assertFalse(packet["adjudication"]["rationale_is_executable_rule"])
        self.assertEqual(packet["evidence_relation"]["state"], "B_geometry_available_but_fingerprint_incomplete")
        edges = SS.build_edges(packet)
        self.assertTrue(any(edge["type"] == "has_declared_component" and edge["to"].endswith("SHORT") for edge in edges))
        self.assertFalse(packet["adjudication"]["writeback_eligible"])

    def _ledger(self, directory, rows, fieldnames=None):
        path = Path(directory) / "ledger.csv"
        fieldnames = fieldnames or [
            "entry", "uid", "verdict", "note", "source_export_revision",
        ]
        with path.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)
        return path

    def test_nonnumeric_source_export_revision_fails_closed_typed(self):
        library = {"version_control": {"history": []}}
        for bad in ("abc", "1.5", "True"):
            with self.subTest(bad=bad), tempfile.TemporaryDirectory() as directory:
                path = self._ledger(directory, [
                    {"entry": "Synthetic", "uid": "F002", "verdict": "corrected", "source_export_revision": "2"},
                    {"entry": "Synthetic", "uid": "F001", "verdict": "corrected", "source_export_revision": bad},
                ])
                with self.assertRaises(RC.AdjudicationLedgerError) as ctx:
                    RC.load_adjudication_context(library, "Synthetic", path)
                self.assertIsInstance(ctx.exception, ValueError)
                self.assertEqual(ctx.exception.reason, "invalid_source_export_revision")
                self.assertEqual(ctx.exception.row_number, 3)

    def test_malformed_revision_on_other_entry_does_not_poison_this_entry(self):
        library = {"version_control": {"history": []}}
        with tempfile.TemporaryDirectory() as directory:
            path = self._ledger(directory, [
                {"entry": "Other", "uid": "F001", "source_export_revision": "abc"},
                {"entry": "Synthetic", "uid": "PARENT", "source_export_revision": " 7 "},
                {"entry": "Synthetic", "uid": "BLANK", "source_export_revision": ""},
            ])
            context = RC.load_adjudication_context(library, "Synthetic", path)
        self.assertEqual(set(context["features"]), {"PARENT", "BLANK"})
        self.assertEqual(context["features"]["PARENT"]["source_export_revision"], 7)
        self.assertIsNone(context["features"]["BLANK"]["source_export_revision"])

    def test_missing_columns_missing_uid_and_duplicate_rows_fail_closed(self):
        library = {"version_control": {"history": []}}
        with tempfile.TemporaryDirectory() as directory:
            missing_col = self._ledger(directory, [
                {"entry": "Synthetic", "uid": "PARENT"},
            ], fieldnames=["entry", "uid"])
            with self.assertRaises(RC.AdjudicationLedgerError) as ctx:
                RC.load_adjudication_context(library, "Synthetic", missing_col)
            self.assertEqual(ctx.exception.reason, "ledger_missing_required_columns")
            self.assertIn("source_export_revision", ctx.exception.detail)

            blank_uid = self._ledger(directory, [
                {"entry": "Synthetic", "uid": "", "source_export_revision": "1"},
            ])
            with self.assertRaises(RC.AdjudicationLedgerError) as ctx:
                RC.load_adjudication_context(library, "Synthetic", blank_uid)
            self.assertEqual(ctx.exception.reason, "missing_ledger_uid")

            duplicate = self._ledger(directory, [
                {"entry": "Synthetic", "uid": "PARENT", "source_export_revision": "1"},
                {"entry": "Synthetic", "uid": "PARENT", "source_export_revision": "2"},
            ])
            with self.assertRaises(ValueError):
                RC.load_adjudication_context(library, "Synthetic", duplicate)

    def test_invalid_utf8_and_short_rows_raise_typed_ledger_error(self):
        library = {"version_control": {"history": []}}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "ledger.csv"
            path.write_bytes(b"entry,uid,source_export_revision\nSynthetic,F001,1\n\xff\xfe\x80bad")
            with self.assertRaises(RC.AdjudicationLedgerError) as ctx:
                RC.load_adjudication_context(library, "Synthetic", path)
            self.assertEqual(ctx.exception.reason, "ledger_encoding_error")

            path.write_text("entry,uid,source_export_revision\nSynthetic\n", encoding="utf-8")
            with self.assertRaises(RC.AdjudicationLedgerError):
                RC.load_adjudication_context(library, "Synthetic", path)


class RelationCompilationTests(unittest.TestCase):
    def test_doublet_compiles_with_source_order_and_mineral_ownership(self):
        result = REL.compile_sample(synthetic_sample())
        self.assertEqual(result["summary"]["relations_compiled"], 1)
        contract = result["rules"][0]["composite_contracts"][0]
        self.assertEqual(contract["position_order"], ["SHORT", "LONG"])
        self.assertEqual(contract["doublet_members"], {"short_wavelength_uid": "SHORT", "long_wavelength_uid": "LONG"})
        self.assertEqual(contract["source_minerals"], {"SHORT": "phase_a", "LONG": "phase_b"})
        self.assertTrue(contract["source_positions_um_are_not_target_measurements"])
        self.assertFalse(result["rules"][0]["writeback_eligible"])

    def test_missing_roles_remain_unresolved_not_absent(self):
        sample = synthetic_sample()
        sample["features"][0]["modifiers"] = []
        result = REL.compile_sample(sample)
        self.assertEqual(result["summary"]["relations_compiled"], 0)
        self.assertEqual(result["summary"]["relations_unresolved"], 1)
        self.assertFalse(result["summary"]["missing_relations_are_physical_absence"])

    def test_single_shoulder_with_recorded_parent_uses_parent_carried_main(self):
        sample = synthetic_sample()
        parent = sample["features"][0]
        parent["component_uids"] = ["LONG"]
        parent["component_roles"] = {"LONG": "right_shoulder"}
        parent["modifiers"] = []
        parent["spectral_fingerprint"] = {"status": "recorded", "parts": [{}]}
        result = REL.compile_sample(sample)
        contract = result["rules"][0]["composite_contracts"][0]
        self.assertEqual(contract["parent_role"], "main_component")
        self.assertEqual(contract["position_order"], ["PARENT", "LONG"])
        self.assertEqual(contract["parent_role_basis"], "single_component_plus_recorded_parent_fingerprint")
        self.assertFalse(contract["parent_and_components_independent"] if "parent_and_components_independent" in contract else False)

    def test_single_component_without_parent_fingerprint_remains_unresolved(self):
        sample = synthetic_sample()
        parent = sample["features"][0]
        parent["component_uids"] = ["LONG"]
        parent["component_roles"] = {"LONG": "right_shoulder"}
        parent["modifiers"] = []
        parent["spectral_fingerprint"] = {"status": "unavailable", "parts": []}
        result = REL.compile_sample(sample)
        self.assertEqual(result["summary"]["relations_compiled"], 0)
        self.assertEqual(result["summary"]["relations_unresolved"], 1)
        self.assertEqual(result["issues"][0]["reason"], "single_component_parent_role_and_fingerprint_unresolved")

    def test_measured_inputs_use_vectors_not_nominal_wavelengths(self):
        sample = synthetic_sample()
        positions, strengths = REL.measured_inputs(sample)
        self.assertEqual(positions, {"R1": {"SHORT": 0.951, "LONG": 1.051}})
        self.assertEqual(strengths, {"R1": {"SHORT": 0.10, "LONG": 0.08}})
        sample["features"][1]["vector"] = {}
        positions, _ = REL.measured_inputs(sample)
        self.assertNotIn("SHORT", positions["R1"])
        self.assertNotEqual(positions["R1"].get("SHORT"), sample["features"][1]["wavelength"])

    def test_raw_and_cr_geometry_are_not_silently_mixed(self):
        sample = synthetic_sample()
        sample["features"][1]["vector"]["raw_band_pos"] = 0.949
        positions, _ = REL.measured_inputs(sample, geometry="raw")
        self.assertEqual(positions["R1"]["SHORT"], 0.949)
        with self.assertRaises(ValueError):
            REL.measured_inputs(sample, geometry="unknown")

    def test_contract_validation_error_becomes_issue_and_keeps_siblings(self):
        sample = synthetic_sample()
        # Masker pointing at a component violates CMP.validate_composite_contracts.
        sample["features"][0]["masking"] = {
            "component_uid": "SHORT", "masked_by_uid": "SHORT",
            "mode": "truncated", "masking_side": "right_edge",
        }
        import copy
        sibling = copy.deepcopy(sample["features"][0])
        sibling["uid"] = "PARENT2"
        sibling.pop("masking")
        sample["features"].append(sibling)
        result = REL.compile_sample(sample)
        self.assertEqual(len(result["rules"]), 1)
        self.assertEqual(result["rules"][0]["id"], "Synthetic:PARENT2")
        self.assertEqual(len(result["issues"]), 1)
        issue = result["issues"][0]
        self.assertEqual(issue["parent_uid"], "PARENT")
        self.assertEqual(issue["state"], "evidence_missing")
        self.assertEqual(issue["reason"], "composite_contract_validation_failed")
        self.assertIn("masker must be a separate required rule member", issue["detail"])
        self.assertEqual(result["summary"]["relations_compiled"], 1)
        self.assertEqual(result["summary"]["relations_unresolved"], 1)
        self.assertFalse(result["summary"]["missing_relations_are_physical_absence"])

    def test_other_invalid_contract_fields_and_roles_are_issues(self):
        sample = synthetic_sample()
        sample["features"][0]["masking"] = "not_a_mapping"
        result = REL.compile_sample(sample)
        self.assertEqual(result["rules"], [])
        self.assertEqual(result["issues"][0]["reason"], "composite_contract_validation_failed")
        self.assertIn("masking must be an object", result["issues"][0]["detail"])

        sample2 = synthetic_sample()
        sample2["features"][0]["interval"] = [1.2, 0.9]
        result2 = REL.compile_sample(sample2)
        self.assertEqual(result2["issues"][0]["reason"], "composite_contract_validation_failed")
        self.assertIn("invalid parent interval", result2["issues"][0]["detail"])

        sample3 = synthetic_sample()
        sample3["features"][0]["component_roles"] = "not_a_dict"
        result3 = REL.compile_sample(sample3)
        self.assertEqual(result3["issues"][0]["reason"], "component_roles_invalid")


class RelationReasoningLoopTests(unittest.TestCase):
    def test_card_relation_and_adjudication_close_fingerprint_dd_loop(self):
        def feature_result(uid):
            return {
                "schema": FM.SCHEMA,
                "identity": {"entry": "Synthetic", "uid": uid},
                "record_groups": [{
                    "record": "R1", "sensor": "SYNTHETIC", "state": "fingerprint_present_on_qualified_record",
                    "accepted": True, "physical_absence_proven": False,
                }],
                "writeback_eligible": False,
            }

        def evaluate(sample, feature, repository, **kwargs):
            return {
                "evaluation": feature_result(feature["uid"]),
                "source_basis": "synthetic_test",
                "execution_type": FM.EXECUTION_TYPE,
                "proposition_type": "band_observation",
                "adjudication_context_seen": kwargs.get("adjudication_context"),
            }

        with mock.patch("spectral_proposition_engine.evaluate_feature", side_effect=evaluate) as evaluator:
            current = synthetic_sample()
            current["features"].append({
                "uid": "OTHER", "feature_type": "band", "status": "ok",
                "source": {"record": "R2"}, "vector": {"cr_band_pos": 1.20},
            })
            result = FR.evaluate_sample(
                current, repository=object(), rules=None,
                adjudication_context=review_context(), use_card_relations=True,
            )
        self.assertEqual(evaluator.call_count, 3)
        combination = result["fingerprint_reasoning"]["evaluations"][0]
        self.assertEqual(combination["state"], "candidate_supported_not_confirmed")
        row = combination["records"][0]["composite_evaluations"][0]
        self.assertEqual(row["state"], "satisfied")
        self.assertEqual(row["doublet"]["state"], "satisfied")
        self.assertFalse(row["parent_and_components_independent"])
        self.assertEqual(result["summary"]["relation_contracts_compiled"], 1)
        self.assertTrue(result["summary"]["adjudication_context_supplied"])
        self.assertFalse(result["summary"]["verdicts_change_support"])
        self.assertEqual(result["summary"]["component_position_overrides"], [])
        self.assertEqual(result["summary"]["component_position_records_supplied"], ["R1"])
        self.assertEqual(result["summary"]["writeback_eligible_objects"], 0)

    def test_native_evaluator_exposes_structure_and_review_context(self):
        current = synthetic_sample()
        parent = current["features"][0]
        class Repository:
            def curves(self, entry):
                return {"card": "synthetic.html", "curves": {"R1": {
                    "sensor": "SYNTHETIC",
                    "x": [0.85 + 0.005 * index for index in range(60)],
                    "y": [0.8 + 0.001 * index for index in range(60)],
                }}}
        result = SPE.evaluate_feature(
            current, parent, Repository(), adjudication_context=review_context(),
        )
        self.assertEqual(result["structure_relation"]["component_uids"], ["SHORT", "LONG"])
        self.assertEqual(result["adjudication"]["feature_review"]["rationale"], "reviewed doublet relation")
        self.assertIsNone(result["adjudication"]["verdict_support_weight"])
        self.assertFalse(result["writeback_eligible"])

    def test_explicit_and_compiled_duplicate_rules_fail_closed(self):
        rules = REL.compile_sample(synthetic_sample())["rules"]
        with self.assertRaisesRegex(ValueError, "must not overlap"):
            FR.evaluate_sample(synthetic_sample(), object(), rules, use_card_relations=True)

    def test_invalid_card_relation_does_not_crash_evaluate_sample(self):
        sample = synthetic_sample()
        sample["features"][0]["masking"] = {
            "component_uid": "SHORT", "masked_by_uid": "LONG",
            "mode": "truncated", "masking_side": "right_edge",
        }
        result = FR.evaluate_sample(sample, object(), rules=None, use_card_relations=True)
        self.assertEqual(result["relation_compilation"]["rules"], [])
        self.assertEqual(result["summary"]["relation_contracts_compiled"], 0)
        self.assertEqual(result["summary"]["relation_contracts_unresolved"], 1)
        self.assertEqual(
            result["summary"]["relation_compilation_issues"][0]["reason"],
            "composite_contract_validation_failed",
        )
        self.assertEqual(result["summary"]["writeback_eligible_objects"], 0)

    def test_duplicate_explicit_rule_ids_rejected_before_evaluation(self):
        base = {
            "id": "dup", "H_candidate": "candidate", "source": "test",
            "required_uids": ["F001"], "writeback_eligible": False,
        }
        second = dict(base, H_candidate="different candidate with same id")
        with self.assertRaisesRegex(ValueError, "duplicate rule IDs"):
            FR.evaluate_rule_set([base, second], {})
        with mock.patch("spectral_proposition_engine.evaluate_feature") as evaluator:
            with self.assertRaisesRegex(ValueError, "explicit rule IDs must be unique"):
                FR.evaluate_sample(
                    {"entry": "Synthetic", "features": []}, object(), [base, second],
                    use_card_relations=False,
                )
            evaluator.assert_not_called()
        with self.assertRaises(ValueError):
            FR.validate_rule(dict(base, id=""))

    def test_per_feature_error_granularity_matches_native_library_errors(self):
        library = {
            "version_control": {"revision": 1, "history": []},
            "samples": [{
                "entry": "Synthetic", "sentences": [],
                "features": [
                    {"uid": "F001", "feature_type": "band", "status": "ok"},
                    {"uid": "F002", "feature_type": "band", "status": "ok"},
                ],
            }],
        }
        fm_evaluation = {
            "schema": FM.SCHEMA,
            "identity": {"entry": "Synthetic", "uid": "F001"},
            "state": "fingerprint_present_on_qualified_record",
            "record_groups": [{
                "record": "R1", "sensor": "BECK",
                "state": "fingerprint_present_on_qualified_record",
                "accepted": True, "physical_absence_proven": False,
            }],
            "writeback_eligible": False,
        }

        def fake_evaluate(sample, feature, repository, *args, **kwargs):
            if feature["uid"] == "F002":
                raise ValueError("bad record geometry")
            return {
                "evaluation": fm_evaluation, "source_basis": "test",
                "model_knowledge": {"applicable_models": [], "forward_evaluations": [], "composition_inversion_performed": 0},
                "hunt_context": {"candidates": []}, "hunt_guard_state": "not_applicable",
            }

        explicit_rule = {
            "id": "pair", "H_candidate": "pair candidate", "source": "test",
            "required_uids": ["F001", "F002"], "writeback_eligible": False,
        }
        with mock.patch("spectral_proposition_engine.evaluate_feature", side_effect=fake_evaluate):
            native = SPE.evaluate_library(library, ".")
            result = FR.evaluate_sample(
                library["samples"][0], object(), [explicit_rule], use_card_relations=False,
            )
        # Native path: one error entry for F002, one evaluation for F001.
        self.assertEqual(len(native["summary"]["errors"]), 1)
        self.assertEqual(native["summary"]["errors"][0]["uid"], "F002")
        # Relation path: same per-feature granularity, never per-sample abort.
        summary = result["summary"]
        self.assertEqual(summary["features_with_errors"], 1)
        self.assertEqual(summary["feature_errors"][0]["uid"], "F002")
        self.assertEqual(summary["features_evaluated"], 1)
        self.assertTrue(summary["referenced_uids_accounted_for"])
        self.assertEqual(summary["non_fingerprint_evaluation_uids"], [])
        combination = result["fingerprint_reasoning"]["evaluations"][0]
        self.assertEqual(combination["state"], "unresolved_required_evidence_missing")
        self.assertEqual(combination["compatible_records"], [])
        self.assertEqual(combination["H_state"], "candidate_not_independently_confirmed")
        self.assertEqual(summary["writeback_eligible_objects"], 0)


if __name__ == "__main__":
    unittest.main()
