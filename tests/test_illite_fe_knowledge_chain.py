#!/usr/bin/env python3
"""Regression controls for the executable IMt-1 Fe-rich knowledge chain."""
import json
import copy
import importlib.util
import re
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import illite_fe_knowledge_chain as IK
import illite_fe_rich as IFR
import mechanism_audit as mechanism
import spectral_proposition_engine as SPE
import diagnostic_decision as DD
from spectral_modeling import knowledge as MK


class IlliteFeKnowledgeChainRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.library = json.loads((ROOT / "sample_parse_library.json").read_text(encoding="utf-8"))
        cls.repository = SPE.OfficialRecordRepository(mechanism.CARD_DIR, ROOT / "usgs_splib07")
        cls.result = IK.evaluate_case(cls.library, cls.repository)
        cls.records = {row["record"]: row for row in cls.result["records"]}
        cls.s4 = cls.records[IK.RECORD_IDS[1]]
        cls.model = next(model for model in MK.load_registry()["models"] if model["model_id"] == IK.MODEL_ID)

    def test_case_scope_preserves_generic_out_of_scope_guard(self):
        scope = self.result["summary"]["scope"]
        self.assertEqual(scope["generic_scope"]["state"], "out_of_scope_illite")
        self.assertEqual(scope["state"], "expert_scoped_candidate_allowed_for_IMt1_only")
        self.assertFalse(scope["generic_guard_modified"])
        self.assertFalse(scope["target_mineral_inheritance_allowed"])
        other = {"entry": "Illite CU00-5B Hi-Al+Quartz"}
        self.assertFalse(IK.case_scope(other)["candidate_execution_allowed"])

    def test_S4_uses_exact_model_protocol_without_target_auto_discovery(self):
        feature = self.s4["main_band_feature"]
        self.assertAlmostEqual(feature["center_nm"], 2209.5711257217145, places=8)
        self.assertAlmostEqual(feature["discrete_nm"], 2210.0)
        self.assertAlmostEqual(feature["correction_nm"], -0.4288742782855003, places=8)
        self.assertAlmostEqual(feature["depth"], 0.13352053288505372)
        self.assertTrue(feature["vertex_used"])
        self.assertFalse(feature["edge_pinned"])
        self.assertTrue(feature["reliable"])
        self.assertFalse(feature["auto_extrema_discovery_used"])
        self.assertEqual(feature["protocol"]["name"], "white2200_cr")

    def test_model_implied_FeCel_is_candidate_not_measurement(self):
        implied = self.s4["model_implied_composition"]
        self.assertAlmostEqual(implied["model_implied_FeCel_percent"], 23.020784881689597)
        self.assertEqual(implied["state"], "model_implied_candidate_in_reviewed_domain")
        self.assertTrue(implied["inverse_mapping_performed"])
        self.assertFalse(implied["composition_measurement"])
        self.assertFalse(implied["Fe_valence_measured"])
        s1 = self.records[IK.RECORD_IDS[0]]["model_implied_composition"]
        self.assertAlmostEqual(s1["model_implied_FeCel_percent"], 22.73002646333991)

    def test_nested_FeOH_shoulder_is_long_side_and_raw_endpoint_limited(self):
        relation = self.s4["observations"]["nested_FeOH"] if "observations" in self.s4 else None
        if relation is None:
            # The ordered trace retains the same observation content without a second map.
            relation = next(row for row in self.s4["ordered_trace"] if row["observation"] == "nested_FeOH")
        self.assertEqual(relation["state"], "satisfied")
        self.assertTrue(relation["nested_inside_parent"])
        self.assertTrue(relation["long_side_of_parent"])
        self.assertTrue(relation["raw_endpoint_limited"])
        self.assertAlmostEqual(relation["shoulder_CR_center_um"], 2.258, places=4)
        self.assertAlmostEqual(relation["shoulder_depth"], 0.018318933546488836)
        self.assertFalse(relation["shoulder_shape_uniquely_proves_FeOH"])

    def test_VNIR_Fe_pair_has_same_record_geometry_without_valence_proof(self):
        relation = next(row for row in self.s4["ordered_trace"] if row["observation"] == "VNIR_Fe_pair")
        self.assertEqual(relation["state"], "satisfied")
        self.assertEqual(relation["record"], self.s4["record"])
        self.assertFalse(relation["Fe_valence_or_site_occupancy_proven"])
        bands = {row["uid"]: row for row in relation["bands"]}
        self.assertAlmostEqual(bands["F001"]["CR_center_um"], 0.73699999, places=8)
        self.assertAlmostEqual(bands["F002"]["CR_center_um"], 1.154, places=8)
        self.assertAlmostEqual(bands["F001"]["depth"], 0.09939820110543995)
        self.assertAlmostEqual(bands["F002"]["depth"], 0.08014540118791391)

    def test_both_records_support_candidate_and_ordinal_coherence_only(self):
        summary = self.result["summary"]
        self.assertEqual(summary["state"], "candidate_supported_not_confirmed")
        self.assertEqual(set(summary["record_states"].values()), {"candidate_supported_not_confirmed"})
        self.assertEqual(set(summary["mechanistic_coherence_states"].values()), {
            "strengthened_by_qualified_declared_relation"
        })
        self.assertFalse(summary["statistical_confidence_computed"])
        self.assertFalse(summary["composition_measurement_performed"])
        self.assertFalse(summary["independent_validation"])
        self.assertFalse(summary["phengite_confirmed"])
        self.assertEqual(summary["confirmed_mineral_assignments"], 0)
        self.assertEqual(summary["writeback_eligible_objects"], 0)
        self.assertFalse(summary["main_library_modified"])

    def test_optional_card_contexts_use_declared_types_and_preserve_boundaries(self):
        peak = next(row for row in self.s4["ordered_trace"] if row["observation"] == "reflectance_peak_context")
        weak = next(row for row in self.s4["ordered_trace"] if row["observation"] == "weak_Fe_band_context")
        self.assertEqual(peak["state"], "satisfied")
        self.assertEqual(peak["feature_type"], "peak")
        self.assertAlmostEqual(peak["CR_peak_um"], 0.565)
        self.assertAlmostEqual(peak["raw_peak_um"], 0.56699997)
        self.assertAlmostEqual(peak["prominence"], 0.32637173259449637)
        self.assertFalse(peak["saturation_proven"])
        self.assertFalse(peak["Fe_valence_or_site_occupancy_proven"])
        self.assertEqual(weak["state"], "satisfied")
        self.assertAlmostEqual(weak["CR_center_um"], 0.93199998)
        self.assertAlmostEqual(weak["depth"], 0.010731915248339385)
        self.assertTrue(weak["raw_endpoint_limited"])
        self.assertFalse(weak["Fe_valence_or_site_occupancy_proven"])

    def test_optional_contexts_never_become_required_or_independent_support(self):
        self.assertEqual(self.s4["required_satisfied_count"], 3)
        self.assertEqual(self.s4["optional_context_uids"], ["F004", "F005"])
        self.assertFalse(self.s4["optional_context_is_required_evidence"])
        self.assertFalse(self.s4["optional_context_is_independent_evidence"])
        self.assertFalse(self.s4["optional_context_positive_support_added"])
        self.assertFalse(self.s4["optional_context_can_confirm_or_contradict_H"])
        self.assertFalse(self.s4["optional_context_changed_current_candidate_state"])
        self.assertEqual(
            self.s4["optional_context_conflict_policy"],
            "qualified_optional_conflict_yields_unresolved_competing_evidence",
        )
        for states in self.result["summary"]["optional_context_states"].values():
            self.assertEqual(states, {"reflectance_peak_context": "satisfied", "weak_Fe_band_context": "satisfied"})
        context_edges = [edge for edge in self.result["summary"]["knowledge_edges"] if edge.get("support_effect") == "context_only"]
        self.assertEqual({edge["from"] for edge in context_edges}, {"IMt-1:F004", "IMt-1:F005"})

    def test_measured_optional_mismatch_is_conflict_not_missing(self):
        sample = copy.deepcopy(next(row for row in self.library["samples"] if row["entry"] == IK.ENTRY))
        record = IK.RECORD_IDS[1]
        raw = self.repository.curves(IK.ENTRY)["curves"][record]
        IFR._feature(sample, IFR.PEAK_UID)["wavelength"] = 0.60
        IFR._feature(sample, "F005")["wavelength"] = 0.90
        peak = IK._peak_context_observation(sample, raw, record, "ASDNG")
        weak = IK._weak_fe_context_observation(sample, raw, record, "ASDNG")
        self.assertEqual(peak["state"], "violated")
        self.assertEqual(weak["state"], "violated")
        self.assertFalse(peak["position_compatible"])
        self.assertFalse(weak["position_compatible"])
        evaluated = IK.evaluate_record(sample, raw, self.model, record)
        self.assertEqual(evaluated["state"], "unresolved_competing_evidence")
        self.assertTrue(evaluated["optional_context_changed_current_candidate_state"])
        original = next(row for row in self.library["samples"] if row["entry"] == IK.ENTRY)
        self.assertEqual(IFR._feature(original, IFR.PEAK_UID)["wavelength"], 0.568)
        self.assertEqual(IFR._feature(original, "F005")["wavelength"], 0.926)

    def test_optional_conflict_is_preserved_by_record_aggregation(self):
        rule = {
            "id": "optional_conflict_control", "H_candidate": "H", "source": "test",
            "ordered_stages": [
                {"observation": "required", "required": True},
                {"observation": "optional", "required": False},
            ], "writeback_eligible": False,
        }
        evaluated = DD.evaluate_rule(rule, {
            "required": DD.observation("satisfied"),
            "optional": DD.observation("violated"),
        })
        self.assertEqual(evaluated["state"], "unresolved_competing_evidence")
        self.assertEqual(evaluated["required_satisfied_count"], 1)
        self.assertEqual(IK.aggregate_record_states([evaluated["state"], evaluated["state"]]), "unresolved_competing_evidence")
        self.assertNotEqual(IK.aggregate_record_states([evaluated["state"]]), "unresolved_required_evidence_missing")

    def test_reliable_out_of_domain_model_is_not_applicable_not_missing(self):
        sample = next(row for row in self.library["samples"] if row["entry"] == IK.ENTRY)
        model = copy.deepcopy(self.model)
        model["domain"]["ranges"]["FeCel_percent"] = [0.0, 0.0]
        record = IK.RECORD_IDS[1]
        raw = self.repository.curves(IK.ENTRY)["curves"][record]
        evaluated = IK.evaluate_record(sample, raw, model, record)
        model_trace = next(row for row in evaluated["ordered_trace"] if row["observation"] == "main_band_model")
        self.assertTrue(model_trace["reliable"])
        self.assertEqual(model_trace["model_implied_state"], "out_of_domain_model_implied_candidate")
        self.assertEqual(model_trace["state"], "not_applicable")
        self.assertEqual(evaluated["state"], "not_applicable")
        self.assertEqual(IK.aggregate_record_states([evaluated["state"]]), "not_applicable")
        self.assertNotEqual(evaluated["state"], "unresolved_required_evidence_missing")

    def test_flat_optional_contexts_fail_closed(self):
        sample = next(row for row in self.library["samples"] if row["entry"] == IK.ENTRY)
        x = [0.35 + 0.001 * index for index in range(451)]
        raw = {"x": x, "y": [1.0] * len(x), "sensor": "SYNTH"}
        peak = IK._peak_context_observation(sample, raw, "synthetic", "SYNTH")
        weak = IK._weak_fe_context_observation(sample, raw, "synthetic", "SYNTH")
        self.assertEqual(peak["state"], "evidence_missing")
        self.assertEqual(weak["state"], "evidence_missing")
        self.assertFalse(peak["saturation_proven"])
        self.assertFalse(weak["Fe_valence_or_site_occupancy_proven"])

    def test_protocol_implementation_matches_reference_on_identical_card_input(self):
        card = ROOT / "sample_parse_cards_20261022" / "sample_parse_cards" / "026_Illite_IMt-1.html"
        text = card.read_text(encoding="utf-8")
        raw = json.loads(re.search(r"var SPECTRA = (\[.*?\]);\s*var ", text, re.S).group(1))[3]
        reference_path = ROOT / ".claude" / "skills" / "usgs-splib" / "package" / "usgs_splib" / "features.py"
        spec = importlib.util.spec_from_file_location("reference_usgs_features", reference_path)
        reference = importlib.util.module_from_spec(spec)
        sys.modules["reference_usgs_features"] = reference
        spec.loader.exec_module(reference)
        ours = IK.model_absorption_feature(raw, self.model)
        theirs = reference.absorption_feature(
            raw["x"], raw["y"], lo=2.10, hi=2.30, valid=(2.19, 2.23), continuum=True,
        )
        self.assertAlmostEqual(ours["center_nm"], theirs.center * 1000, places=12)
        self.assertAlmostEqual(ours["depth"], theirs.depth, places=12)
        self.assertEqual(ours["reliable"], theirs.reliable)
        self.assertEqual(ours["edge_pinned"], theirs.edge_pinned)

    def test_flat_spectrum_fails_closed_without_creating_band(self):
        x = [2.1 + 0.002 * index for index in range(101)]
        raw = {"x": x, "y": [1.0] * len(x), "sensor": "SYNTH"}
        feature = IK.model_absorption_feature(raw, self.model)
        self.assertFalse(feature["reliable"])
        self.assertEqual(feature["state"], "evidence_missing")
        self.assertFalse(feature["auto_extrema_discovery_used"])

    def test_out_of_domain_back_projection_and_missing_external_evidence_remain_bounded(self):
        candidate = IK.model_implied_fe_cel(self.model, 2240.0, IK.ENTRY)
        self.assertEqual(candidate["state"], "out_of_domain_model_implied_candidate")
        external = next(row for row in self.s4["ordered_trace"] if row["observation"] == "external:independent_Fe_structure")
        self.assertEqual(external["state"], "evidence_missing")
        self.assertEqual(self.s4["H_state"], "candidate_not_independently_confirmed")

    def test_back_projection_requires_the_declared_sample_and_model(self):
        with self.assertRaisesRegex(ValueError, "restricted to the declared IMt-1"):
            IK.model_implied_fe_cel(self.model, 2240.0, "another sample")
        with self.assertRaisesRegex(ValueError, "restricted to the declared IMt-1"):
            IK.model_implied_fe_cel(dict(self.model, model_id="another_model"), 2240.0, IK.ENTRY)


if __name__ == "__main__":
    unittest.main()
