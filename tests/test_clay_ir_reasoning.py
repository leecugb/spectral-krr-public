#!/usr/bin/env python3
"""Regression controls for read-only clay IR semantic reasoning."""
import copy
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import clay_ir_reasoning as CIR


class ClayIRReasoningTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.registry = CIR.load_registry()
        cls.rows = cls.registry["features"]

    def test_registry_is_complete_unique_and_source_bound(self):
        self.assertEqual(len(self.rows), 253)
        self.assertEqual(len({row["feature_id"] for row in self.rows}), 253)
        self.assertEqual(self.registry["feature_count"], 253)
        self.assertEqual(len(self.registry["_source_sha256"]), 64)
        self.assertTrue(all(107 <= row["source_printed_page"] <= 149 for row in self.rows))

    def test_single_overtone_is_not_a_complete_relation(self):
        result = CIR.evaluate_observation(1.3937, ["Pyrophyllite"], "NIR")
        self.assertEqual(result["state"], "source_candidate_context_available")
        self.assertEqual([row["feature_id"] for row in result["candidate_contexts"]], ["PYR-007"])
        self.assertEqual(result["relation_ids"], [])
        self.assertEqual(result["relation_traces"][0]["status"], "incomplete_not_a_relation_detection")
        self.assertFalse(result["target_mineral_identity_assigned"])
        self.assertFalse(result["candidate_ranking_performed"])

    def test_same_record_fundamental_and_overtone_complete_relation(self):
        result = CIR.evaluate_record([
            {"wavelength_um": 10000 / 3674, "regime": "MIR"},
            {"wavelength_um": 1.3937, "regime": "NIR"},
        ], families=["Pyrophyllite"])
        self.assertEqual(result["state"], "source_candidate_context_available")
        self.assertEqual(result["relation_ids"], [0])
        self.assertEqual(result["relation_traces"][0]["status"], "qualified_source_relation_context")
        self.assertEqual(result["relation_traces"][0]["matched_endpoints"], ["PYR-001", "PYR-007"])

    def test_illite_single_overtone_has_incomplete_relation_trace(self):
        result = CIR.evaluate_observation(1.4142, ["Illite/micas"], "NIR")
        self.assertTrue(any(row["feature_id"] == "MIC-007" for row in result["candidate_contexts"]))
        self.assertNotIn(2, result["relation_ids"])
        self.assertTrue(any(row["relation_id"] == 2 and row["status"] == "incomplete_not_a_relation_detection" for row in result["relation_traces"]))

    def test_interval_and_source_sampling_tolerance(self):
        result = CIR.evaluate_observation(8.93, ["Kaolin"], "MIR")
        self.assertTrue(any(row["feature_id"] == "KAO-014" for row in result["candidate_contexts"]))
        match = next(row for row in result["candidate_contexts"] if row["feature_id"] == "KAO-014")
        self.assertEqual(match["distance_to_source_interval_um"], 0.0)
        self.assertGreater(match["protocol_derived_tolerance_um"], 0.0)

    def test_sampling_tolerance_uses_conservative_endpoint(self):
        tolerance = CIR._band_tolerance({"wavenumber_cm_1": "1000-900"}, 0.02, 4.0)
        expected = abs(10000 / (900 - 4) - 10000 / 900)
        self.assertAlmostEqual(tolerance, expected)
        self.assertGreater(tolerance, 0.02)

    def test_regime_mismatch_fails_closed(self):
        result = CIR.evaluate_observation(1.3937, ["Pyrophyllite"], "MIR")
        self.assertEqual(result["state"], "no_source_match_not_physical_absence")
        self.assertFalse(result["candidate_contexts"])

    def test_no_match_is_not_physical_absence(self):
        result = CIR.evaluate_observation(1.234, ["Pyrophyllite"], "NIR")
        self.assertEqual(result["state"], "no_source_match_not_physical_absence")
        self.assertFalse(result["candidate_contexts"])
        self.assertFalse(result["writeback_eligible"])

    def test_unmapped_family_and_out_of_range_are_not_applicable(self):
        self.assertEqual(CIR.family_scope("Goethite MPCMA2-C")["state"], "not_applicable_source_family_not_mapped")
        self.assertEqual(CIR.regime_for_wavelength(0.73), None)
        sample = {"entry": "Goethite MPCMA2-C"}
        context = CIR.feature_context(sample, {"uid": "F001", "feature_type": "band", "wavelength": 0.501, "status": "ok", "vector": {"cr_band_pos": 0.501, "cr_at_endpoint": False}})
        self.assertEqual(context["state"], "not_applicable_outside_chapter_wavelength_range")

    def test_composite_groups_take_precedence_over_entry_abbreviations(self):
        sample = {
            "entry": "alunite.5+Musc0.4+Pyro0.3_AMX1",
            "groups": ["白云母 muscovite", "叶腊石 pyrophyllite", "明矾石 alunite"],
        }
        scope = CIR.family_scope(sample)
        self.assertEqual(scope["families"], ["Illite/micas", "Pyrophyllite"])
        feature = {
            "uid": "F001", "feature_type": "band", "wavelength": 1.3937, "status": "ok",
            "vector": {"cr_band_pos": 1.3937, "cr_at_endpoint": False},
        }
        context = CIR.feature_context(sample, feature)
        self.assertEqual(context["state"], "source_candidate_context_available")
        self.assertEqual(context["source_family_scope"]["basis"], "sample_groups_then_entry")

    def test_debated_assignment_is_retained_without_promotion(self):
        result = CIR.evaluate_observation(10000 / 7126, ["Chlorites"], "NIR")
        self.assertEqual(result["state"], "source_candidate_context_available")
        debated = [row for row in result["candidate_contexts"] if row["assignment_status"] == "debated"]
        self.assertTrue(debated)
        self.assertTrue(all(row["H_state"] == "not_independently_evaluated" for row in debated))

    def test_calculated_not_detected_is_separate_from_observed_candidates(self):
        result = CIR.evaluate_observation(10000 / 7043, ["Illite/micas"], "NIR")
        self.assertFalse(any(row["assignment_status"] == "not_detected" for row in result["candidate_contexts"]))
        self.assertTrue(any(row["assignment_status"] == "not_detected" for row in result["calculated_not_detected_contexts"]))
        filtered = copy.deepcopy(self.registry)
        filtered["features"] = [row for row in filtered["features"] if row["assignment_status"] == "not_detected"]
        filtered["feature_count"] = len(filtered["features"])
        only_not_detected = CIR.evaluate_observation(10000 / 7043, ["Illite/micas"], "NIR", registry=filtered)
        self.assertEqual(only_not_detected["state"], "calculated_not_detected_not_observed")

    def test_feature_uses_measured_cr_position_not_declared_target(self):
        sample = {"entry": "Pyrophyllite JH_PYRM1", "groups": ["叶腊石 pyrophyllite"]}
        feature = {
            "uid": "F001", "feature_type": "band", "wavelength": 1.3937, "status": "ok",
            "vector": {"cr_band_pos": 1.5, "cr_at_endpoint": False},
        }
        context = CIR.feature_context(sample, feature)
        self.assertEqual(context["state"], "no_source_match_not_physical_absence")
        self.assertEqual(context["declared_target_um"], 1.3937)
        self.assertEqual(context["observation_basis"], "measured_cr_band_pos")
        self.assertFalse(context["candidate_contexts"])

    def test_unresolved_geometry_cannot_create_context_match(self):
        sample = {"entry": "Pyrophyllite JH_PYRM1", "groups": ["叶腊石 pyrophyllite"]}
        feature = {"uid": "F001", "feature_type": "band", "wavelength": 1.3937, "status": "geometry_unresolved", "vector": {}}
        context = CIR.feature_context(sample, feature)
        self.assertEqual(context["state"], "not_applicable_geometry_unresolved")
        self.assertFalse(context["candidate_contexts"])
        self.assertFalse(context["relation_traces"])

    def test_feature_context_preserves_B_H_and_source_scope(self):
        sample = {"entry": "Pyrophyllite JH_PYRM1", "groups": ["叶腊石 pyrophyllite"]}
        feature = {
            "uid": "F001", "feature_type": "band", "wavelength": 1.3937, "status": "ok",
            "vector": {"cr_band_pos": 1.3937, "cr_at_endpoint": False, "raw_at_endpoint": True},
        }
        context = CIR.feature_context(sample, feature)
        self.assertEqual(context["state"], "source_candidate_context_available")
        self.assertEqual(context["B_state"], "not_modified_by_context")
        self.assertEqual(context["H_state"], "not_independently_evaluated")
        self.assertTrue(context["raw_endpoint_limited"])
        self.assertFalse(context["target_H_inheritance_allowed"])

    def test_invalid_tolerance_and_families_fail_closed(self):
        with self.assertRaises(ValueError):
            CIR.evaluate_observation(1.3937, ["Pyrophyllite"], "NIR", tolerance_um=-1)
        with self.assertRaises(ValueError):
            CIR.evaluate_observation(1.3937, ["Pyrophyllite"], "NIR", tolerance_um=float("nan"))
        with self.assertRaises(ValueError):
            CIR.evaluate_observation(1.3937, "Pyrophyllite", "NIR")
        with self.assertRaises(ValueError):
            CIR.evaluate_record([], families=["Pyrophyllite"])

    def test_relation_graph_is_source_context_only(self):
        graph = CIR.knowledge_graph()
        self.assertEqual(graph["summary"]["feature_count"], 253)
        self.assertFalse(graph["summary"]["source_network_selects_target_minerals"])
        self.assertFalse(graph["summary"]["source_network_adds_positive_support"])
        ids = {node["id"] for node in graph["nodes"]}
        for edge in graph["edges"]:
            self.assertEqual(edge["support_effect"], "source_context_only")
            self.assertTrue(set(edge["from"] + edge["to"]).issubset(ids))

    def test_invalid_registry_fails_closed(self):
        payload = copy.deepcopy(self.registry)
        payload["features"][1]["feature_id"] = payload["features"][0]["feature_id"]
        with self.assertRaises(ValueError):
            CIR.validate_registry(payload)


if __name__ == "__main__":
    unittest.main()
