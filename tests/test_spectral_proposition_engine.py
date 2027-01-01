#!/usr/bin/env python3
"""Regression tests for type-specific proposition evaluators."""
import json
import math
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import diagnostic_decision as DD
import mechanism_audit as mechanism
import spectral_proposition_engine as SPE


class PropositionEngineRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.library = json.loads((ROOT / "sample_parse_library.json").read_text(encoding="utf-8"))
        cls.repository = SPE.CardRepository(mechanism.CARD_DIR)
        cls.samples = {sample["entry"]: sample for sample in cls.library["samples"]}

    def feature(self, entry, uid):
        return next(feature for feature in self.samples[entry]["features"] if feature["uid"] == uid)

    def test_ratio_uses_two_components_on_each_same_record(self):
        result = SPE.evaluate_feature(
            self.samples["Vermiculite+ wt%amph. GDS"], self.feature("Vermiculite+ wt%amph. GDS", "F002"), self.repository,
        )
        evaluation = result["evaluation"]
        self.assertEqual(evaluation["state"], "ratio_unresolved_continuum_overlap_requires_independent_geometry")
        self.assertFalse(evaluation["ratio_range_accepted"])
        self.assertTrue(evaluation["ratio_observations_retained_for_diagnosis"])
        self.assertTrue(evaluation["same_record_required"])
        self.assertEqual(len(evaluation["records"]), 3)
        self.assertTrue(all(record["same_record_pair_usable"] for record in evaluation["records"]))
        self.assertTrue(all(record["depth_a"]["record"] == record["depth_b"]["record"] for record in evaluation["records"]))
        self.assertTrue(all(record["ratio_measured"] > 0 for record in evaluation["records"]))
        self.assertIn("not_directly_interchangeable", evaluation["ratio_geometry_note"])
        self.assertEqual(result["H_state"], "not_independently_evaluated")
        self.assertEqual(result["combined_guard_state"], "violated")
        ratio_expert = next(guard for guard in result["expert_context"]["guards"] if guard["rule_id"] == "same_record_ratio")
        self.assertEqual(ratio_expert["status"], "violated")

    def test_ratio_never_computes_from_failed_component(self):
        result = SPE.evaluate_feature(
            self.samples["Vermiculite+ wt%amph. GDS"], self.feature("Vermiculite+ wt%amph. GDS", "F002"),
            self.repository, center_tolerance=0.0001,
        )
        self.assertEqual(result["evaluation"]["state"], "ratio_unresolved_no_qualified_same_record_pair")
        self.assertTrue(all(record["ratio_measured"] is None for record in result["evaluation"]["records"]))

    def test_absence_distinguishes_detection_non_detection_and_unresolved(self):
        sample = self.samples["Goethite MPCMA2-C M-Crsgrad2"]
        feature = self.feature(sample["entry"], "F004")
        default = SPE.evaluate_feature(sample, feature, self.repository)
        self.assertEqual(default["evaluation"]["state"], "absence_unresolved_raw_edge_minimum")
        self.assertEqual(default["evaluation"]["legacy_unqualified_state"], "absence_unresolved_no_usable_record")
        self.assertTrue(default["evaluation"]["records"][0]["raw_edge_artifact"])
        self.assertEqual(default["evaluation"]["masking_state"], "unresolved")
        self.assertIn("jarosite", default["evaluation"]["target_phase_candidates"])
        self.assertFalse(default["evaluation"]["physical_absence_proven"])
        higher_noise = SPE.evaluate_feature(sample, feature, self.repository, noise_multiplier=4.0)
        self.assertEqual(higher_noise["evaluation"]["state"], "absence_unresolved_raw_edge_minimum")
        tighter_position = SPE.evaluate_feature(sample, feature, self.repository, center_tolerance=0.01)
        self.assertEqual(tighter_position["evaluation"]["state"], "absence_unresolved_raw_edge_minimum")

    def test_pure_band_absence_can_be_contradicted_without_phase_attribution(self):
        sample = self.samples["Goethite MPCMA2-C M-Crsgrad2"]
        packet = {
            "source_proposition": {
                "target": {"wavelength": 1.0},
                "attribution_candidates": [],
                "source_sentences": ["No absorption is present near 1.0 microns."],
                "expert_text_immutable": "No absorption near 1.0 microns.",
            }
        }
        x = [0.8 + index * 0.005 for index in range(81)]
        y = [1.0 - 0.3 * __import__('math').exp(-0.5 * ((value - 1.0) / 0.02) ** 2) for value in x]
        curves = {"R1": {"sensor": "SYNTH", "x": x, "y": y}}
        result = SPE.evaluate_absence(packet, curves)
        self.assertEqual(result["state"], "absence_contradicted_by_detected_band")
        self.assertFalse(result["phase_attribution_required"])

    def test_absence_rejects_raw_minimum_at_interval_edge(self):
        packet = {
            "source_proposition": {
                "target": {"wavelength": 1.0},
                "attribution_candidates": [],
                "source_sentences": ["No jarosite absorption is present near 1.0 microns."],
                "expert_text_immutable": "No jarosite absorption near 1.0 microns.",
            }
        }
        curves = {
            "R1": {
                "sensor": "SYNTH",
                "x": [0.90 + index * 0.005 for index in range(61)],
                "y": [0.20 + index * 0.005 for index in range(61)],
            }
        }
        result = SPE.evaluate_absence(packet, curves)
        self.assertEqual(result["state"], "absence_unresolved_raw_edge_minimum")
        self.assertTrue(result["records"][0]["raw_edge_artifact"])
        self.assertFalse(result["physical_absence_proven"])

    def test_presence_unresolved_is_not_qualified_negative(self):
        sample = self.samples["Alunite RES-9 Summitv (400C)"]
        result = SPE.evaluate_feature(sample, self.feature(sample["entry"], "F001"), self.repository)
        self.assertEqual(result["evaluation"]["state"], "unresolved_no_qualified_record")
        self.assertFalse(result["evaluation"]["evidence"]["qualified_negative"])
        self.assertEqual(result["evaluation"]["evidence"]["ok_count"], 0)

    def test_open_region_uses_statistics_not_discrete_band(self):
        sample = self.samples["Plywood GDS365 Fresh Pine"]
        result = SPE.evaluate_feature(sample, self.feature(sample["entry"], "F001"), self.repository)
        evaluation = result["evaluation"]
        self.assertEqual(evaluation["state"], "region_observation_available_for_review")
        self.assertEqual(evaluation["window_basis"], "open_lower_bound")
        self.assertEqual(evaluation["records"][0]["statistics"]["point_count"], 701)
        self.assertFalse(evaluation["discrete_band_assignment_implied"])
        self.assertEqual(result["evaluation_method"], "region_trend_structure_v2")
        self.assertTrue(evaluation["specialized_shape_evaluated"])
        self.assertFalse(evaluation["mechanism_evaluated"])
        self.assertTrue(evaluation["nonmonotonic_records"])
        self.assertIn("superposition_region_plywood", result["expert_context"]["rule_ids"])

    def test_qualitative_region_remains_unresolved_without_error(self):
        sample = self.samples["Chlorite+Muscovite CU93-65A"]
        result = SPE.evaluate_feature(sample, self.feature(sample["entry"], "F004"), self.repository)
        self.assertEqual(result["evaluation"]["state"], "region_unresolved_qualitative_bounds")
        self.assertFalse(result["writeback_eligible"])

    def test_sensitivity_preserves_all_absence_states_without_voting(self):
        sample = self.samples["Goethite MPCMA2-C M-Crsgrad2"]
        result = SPE.evaluate_feature_sensitivity(sample, self.feature(sample["entry"], "F004"), self.repository)
        self.assertEqual(result["trajectory_count"], 9)
        self.assertTrue(result["stable_within_grid"])
        self.assertEqual(set(result["states"]), {"absence_unresolved_raw_edge_minimum"})
        self.assertFalse(result["majority_vote_is_truth"])
        self.assertTrue(all(item["writeback_eligible"] is False for item in result["trajectories"]))

    def test_official_repository_preserves_full_record_provenance(self):
        repository = SPE.OfficialRecordRepository(mechanism.CARD_DIR, ROOT / "usgs_splib07")
        sample = self.samples["Goethite MPCMA2-C M-Crsgrad2"]
        result = SPE.evaluate_feature(sample, self.feature(sample["entry"], "F004"), repository)
        self.assertEqual(result["source_basis"], "official_full_record_candidate_reanalysis")
        self.assertEqual(result["evaluation"]["state"], "absence_unresolved_raw_edge_minimum")
        self.assertTrue(result["record_provenance"])
        self.assertTrue(all(item["axis_sha256"] and item["record_sha256"] for item in result["record_provenance"].values()))

    def test_filtered_replay_has_no_errors_and_is_deterministic(self):
        entries = {"Vermiculite+ wt%amph. GDS", "Goethite MPCMA2-C M-Crsgrad2", "Plywood GDS365 Fresh Pine", "Alunite RES-9 Summitv (400C)"}
        output = SPE.evaluate_library(self.library, mechanism.CARD_DIR, entries=entries, uids={"F001", "F002", "F004"})
        self.assertEqual(output["summary"]["evaluations"], 11)
        self.assertEqual(output["summary"]["errors"], [])
        repeated = SPE.evaluate_library(self.library, mechanism.CARD_DIR, entries=entries, uids={"F001", "F002", "F004"})
        self.assertEqual(repeated, output)
        self.assertTrue(all(item["writeback_eligible"] is False for item in output["evaluations"]))
    def test_mixed_region_directions_require_review(self):
        packet = {"source_proposition": {"type": "region_observation", "target": {"interval": [1.0, 1.4]}}}
        curves = {
            "R1": {"sensor": "A", "x": [1.0, 1.1, 1.2, 1.3, 1.4], "y": [0.1, 0.2, 0.3, 0.4, 0.5]},
            "R2": {"sensor": "B", "x": [1.0, 1.1, 1.2, 1.3, 1.4], "y": [0.5, 0.4, 0.3, 0.2, 0.1]},
        }
        result = SPE.evaluate_region(packet, curves)
        self.assertEqual(result["state"], "region_mixed_direction_requires_review")
        self.assertEqual(result["cross_record_direction_agreement"], "mixed")
        self.assertFalse(result["specialized_shape_or_mechanism_evaluated"])
    def test_non_band_absence_is_explicitly_unresolved(self):
        sample = self.samples["Gadolinium_Oxide A-5 SPEX"]
        result = SPE.evaluate_feature(sample, self.feature(sample["entry"], "F001"), self.repository)
        self.assertEqual(result["evaluation"]["state"], "absence_unresolved_non_band_typed_evaluator_required")
        self.assertFalse(result["evaluation"]["physical_absence_proven"])
        self.assertEqual(result["evaluation_method"], "absence_scope_passthrough_v1")


class _MemoryRepository:
    def __init__(self, curves, card="synthetic_memory_card.html"):
        self._curves = curves
        self._card = card

    def curves(self, entry):
        return {"card": self._card, "curves": self._curves}


class AuditRepairRegression(unittest.TestCase):
    """Coverage for native-reasoning audit findings D1-D8 and edge symmetry."""

    @classmethod
    def setUpClass(cls):
        cls.library = json.loads((ROOT / "sample_parse_library.json").read_text(encoding="utf-8"))
        cls.repository = SPE.CardRepository(mechanism.CARD_DIR)
        cls.samples = {sample["entry"]: sample for sample in cls.library["samples"]}
        cls.goethite = cls.samples["Goethite MPCMA2-C M-Crsgrad2"]
        cls.f004 = next(f for f in cls.goethite["features"] if f["uid"] == "F004")
        cls.x_nd = [0.8 + i * 0.002 for i in range(801)]
        cls.y_nd = [0.5 + 0.0003 * math.sin(i * 1.7) for i in range(801)]
        cls.curves_nd = {
            "R1": {"sensor": "SYNTH", "x": list(cls.x_nd), "y": list(cls.y_nd)},
            "R2": {"sensor": "SYNTH", "x": list(cls.x_nd), "y": list(cls.y_nd)},
        }

    def test_d1_open_bounded_region_missing_wavelength_is_explicitly_unresolved(self):
        x = [0.5 + i * 0.005 for i in range(401)]
        curves = {"R1": {"sensor": "SYNTH", "x": x, "y": [0.5 + 0.1 * v for v in x]}}
        for value_kind in ("range_lower_bounded", "range_upper_bounded"):
            for bad_wavelength in (None, float("nan"), float("inf"), "1.2"):
                packet = {"source_proposition": {
                    "type": "region_observation", "feature_type": "feature_region",
                    "target": {"value_kind": value_kind, "wavelength": bad_wavelength, "interval": None},
                }}
                result = SPE.evaluate_region(packet, curves)
                self.assertEqual(result["state"], "region_unresolved_target_missing")
                self.assertEqual(result["interval_error"], "bound_wavelength_missing")
                self.assertEqual(result["window_basis"], "missing_bound_wavelength")
                self.assertEqual(result["records"], [])
                self.assertFalse(result["specialized_shape_evaluated"])
                self.assertFalse(result["physical_absence_proven"])

        # End-to-end route and sensitivity must not raise or write back.
        feature = dict(
            self.f004, feature_type="feature_region", value_kind="range_lower_bounded",
            wavelength=None, interval=None, polarity="present", status="ok",
        )
        evaluated = SPE.evaluate_feature(self.goethite, feature, self.repository)
        self.assertEqual(evaluated["evaluation"]["state"], "region_unresolved_target_missing")
        self.assertEqual(evaluated["H_state"], "not_independently_evaluated")
        self.assertFalse(evaluated["writeback_eligible"])
        sensitivity = SPE.evaluate_feature_sensitivity(self.goethite, feature, self.repository)
        self.assertTrue(sensitivity["stable_within_grid"])
        self.assertEqual(sensitivity["states"], ["region_unresolved_target_missing"])
        self.assertTrue(sensitivity["writeback_eligible"] is False)

    def test_d5_ratio_interval_direction_validated_at_direct_boundary(self):
        curves = self.repository.curves("Vermiculite+ wt%amph. GDS")["curves"]
        for pair, error in (
            ([1.22, 1.18], "inverted_or_degenerate_bounds"),
            ([1.2, 1.2], "inverted_or_degenerate_bounds"),
            ([1.18, float("inf")], "non_finite_bounds"),
            ([float("nan"), 1.22], "non_finite_bounds"),
            ([1.18, None], "non_numeric_bounds"),
            (["bad", "bounds"], "non_numeric_bounds"),
            ([True, 1.22], "two_numeric_bounds_required"),
            ([1.18], "two_numeric_bounds_required"),
            (None, "two_numeric_bounds_required"),
        ):
            packet = {"source_proposition": {"target": {"interval": pair}}}
            result = SPE.evaluate_ratio(packet, curves)
            self.assertEqual(result["state"], "ratio_unresolved_invalid_interval")
            self.assertEqual(result["interval_error"], error)
            self.assertEqual(result["records"], [])
            self.assertIsNone(result["ratio_range"])

        # Forward interval on the same components still computes ratios directly.
        forward = SPE.evaluate_ratio(
            {"source_proposition": {"target": {"interval": [1.41, 1.42]}}}, curves,
        )
        self.assertEqual(forward["state"], "ratio_observation_available_for_review")
        self.assertEqual(forward["pair"], [1.41, 1.42])

        # Through evaluate_feature: invalid interval stays unresolved without range guard override.
        sample = self.samples["Vermiculite+ wt%amph. GDS"]
        f002 = next(f for f in sample["features"] if f["uid"] == "F002")
        routed = SPE.evaluate_feature(sample, dict(f002, interval=[1.22, 1.18]), self.repository)
        self.assertEqual(routed["evaluation"]["state"], "ratio_unresolved_invalid_interval")
        self.assertFalse(routed["evaluation"]["ratio_range_accepted"])
        self.assertFalse(routed["writeback_eligible"])
        self.assertEqual(DD.presence_observation(routed)["state"], "evidence_missing")

    def test_d6_absence_scope_preserves_multi_word_phase_names(self):
        packet = {
            "source_proposition": {
                "target": {"wavelength": 2.2},
                "attribution_candidates": [],
                "expert_text_immutable": (
                    "The 2.2 micron band is attributable to hydrous iron sulfate absorption, "
                    "and evidence for hydrated magnesium sulfate is lacking; "
                    "Fe-Mg chlorite may also be excluded."
                ),
                "source_sentences": ["Evidence of jarosite is not observed near 2.25 microns."],
            }
        }
        scope = SPE._absence_scope(packet)
        candidates = scope["target_phase_candidates"]
        self.assertIn("hydrous iron sulfate", candidates)
        self.assertIn("hydrated magnesium sulfate", candidates)
        self.assertIn("jarosite", candidates)
        # Truncated first-word fragments are never added as standalone candidates.
        self.assertNotIn("hydrous", candidates)
        self.assertNotIn("hydrated", candidates)
        self.assertTrue(scope["phase_attribution_required"])
        # F004 real corpus phrase ("evidence of jarosite is lacking") still resolves cleanly.
        f004_packet = SPE.SS.build_packet(self.goethite, self.f004)
        self.assertIn("jarosite", SPE._absence_scope(f004_packet)["target_phase_candidates"])

    def test_d7_absent_ratio_passthrough_has_no_ratio_only_fields(self):
        sample = self.samples["Vermiculite+ wt%amph. GDS"]
        f002 = next(f for f in sample["features"] if f["uid"] == "F002")
        result = SPE.evaluate_feature(sample, dict(f002, polarity="absent"), self.repository)
        self.assertEqual(result["evaluation_method"], "absence_scope_passthrough_v1")
        self.assertEqual(result["polarity"], "absent")
        evaluation = result["evaluation"]
        self.assertEqual(evaluation["state"], "absence_unresolved_non_band_typed_evaluator_required")
        self.assertFalse(evaluation["physical_absence_proven"])
        for ratio_key in (
            "ratio_guard_state", "ratio_range_accepted", "continuum_overlap_guard_violated",
            "ratio_observations_retained_for_diagnosis", "ratio_range", "ratio_measured",
        ):
            self.assertNotIn(ratio_key, evaluation)
        self.assertFalse(result["writeback_eligible"])
        self.assertEqual(result["H_state"], "not_independently_evaluated")

    def test_d2_d3_presence_non_detection_models_and_dd_correspondence(self):
        pkt = {"source_proposition": {
            "type": "band_observation", "polarity": "present",
            "target": {"wavelength": 1.4}, "attribution_candidates": [], "source_sentences": [],
        }}
        # Same records: absence and presence evaluated side by side.
        absence = SPE.evaluate_absence(pkt, self.curves_nd)
        self.assertEqual(absence["state"], "absence_not_detected_above_threshold")
        self.assertFalse(absence["physical_absence_proven"])

        legacy = SPE.evaluate_presence(pkt, self.curves_nd)
        self.assertEqual(legacy["state"], "unresolved_no_qualified_record")
        self.assertFalse(legacy["evidence"]["qualified_negative"])
        self.assertEqual(legacy["negative_evidence_model"], "legacy_ok_only_v1")
        self.assertFalse(legacy["decouple_negative"])
        self.assertEqual(DD.presence_observation({"evaluation": legacy})["state"], "evidence_missing")

        decoupled = SPE.evaluate_presence(pkt, self.curves_nd, decouple_negative=True)
        self.assertEqual(decoupled["state"], "not_observed_on_decoupled_non_detection")
        self.assertTrue(decoupled["evidence"]["qualified_negative"])
        self.assertEqual(decoupled["evidence"]["ok_count"], 0)
        self.assertEqual(decoupled["negative_evidence_model"], "decoupled_geometry_and_position_v1")
        self.assertFalse(decoupled["physical_absence_proven"])
        # DD deliberately does NOT map non-ok decoupled non-detection to violated.
        self.assertEqual(DD.presence_observation({"evaluation": decoupled})["state"], "evidence_missing")

        # Geometry and coverage gates are never bypassed by decoupled mode.
        uncovered = {"sensor": "SYNTH", "x": [0.5 + i * 0.01 for i in range(40)], "y": [0.5] * 40}
        mixed_curves = {
            "R1": self.curves_nd["R1"],
            "R2": uncovered,  # no coverage near 1.4 um -> status no_spectrum_coverage
        }
        mixed_presence = SPE.evaluate_presence(pkt, mixed_curves, decouple_negative=True)
        self.assertEqual(mixed_presence["state"], "unresolved_no_qualified_record")
        self.assertFalse(mixed_presence["evidence"]["qualified_negative"])

        # End-to-end model option and explicit rejection of unknown model names.
        feature = dict(self.f004, wavelength=1.4, polarity="present", attributions=[])
        memory_repo = _MemoryRepository(self.curves_nd)
        routed_dec = SPE.evaluate_feature(
            self.goethite, feature, memory_repo,
            presence_negative_model="decoupled_geometry_and_position_v1",
        )
        self.assertEqual(routed_dec["evaluation"]["state"], "not_observed_on_decoupled_non_detection")
        self.assertEqual(routed_dec["presence_negative_model"], "decoupled_geometry_and_position_v1")
        self.assertEqual(DD.presence_observation(routed_dec)["state"], "evidence_missing")
        self.assertEqual(routed_dec["H_state"], "not_independently_evaluated")
        self.assertFalse(routed_dec["writeback_eligible"])
        with self.assertRaises(ValueError):
            SPE.evaluate_feature(self.goethite, feature, memory_repo, presence_negative_model="invented_model")

    def test_d4_raw_edge_symmetry_and_legacy_multirecord_precedence(self):
        curves = self.repository.curves(self.goethite["entry"])["curves"]
        presence_packet = {"source_proposition": {
            "type": "band_observation", "polarity": "present",
            "target": {"wavelength": self.f004["wavelength"]},
            "attribution_candidates": [], "source_sentences": [],
        }}
        # Default R3 policy: presence records the raw-edge caveat explicitly;
        # absence schema-1.1 remains unresolved on raw edge. Neither proves H or physical phase.
        presence_default = SPE.evaluate_presence(presence_packet, curves)
        absence = SPE.evaluate_absence(presence_packet, curves)
        self.assertEqual(presence_default["state"], "weak_support_on_qualified_record")
        self.assertTrue(presence_default["raw_edge_review_required"])
        self.assertEqual(presence_default["raw_at_endpoint_record_count"], 1)
        self.assertFalse(presence_default["physical_absence_proven"])
        self.assertEqual(absence["state"], "absence_unresolved_raw_edge_minimum")
        self.assertFalse(absence["records"][0]["position_compatible"])
        self.assertFalse(absence["physical_absence_proven"])

        # Opt-in symmetric raw-edge policy aligns both polarities to unresolved and DD evidence_missing.
        presence_sym = SPE.evaluate_presence(
            presence_packet, curves, raw_edge_policy="unresolved_symmetric_with_absence",
        )
        self.assertEqual(presence_sym["state"], "presence_unresolved_raw_edge_minimum")
        self.assertTrue(presence_sym["records"][0]["presence_raw_edge_excluded"])
        self.assertEqual(presence_sym["evidence"]["ok_count"], 0)
        self.assertEqual(DD.presence_observation({"evaluation": presence_sym})["state"], "evidence_missing")

        feature_present = dict(self.f004, polarity="present", attributions=[])
        routed_default = SPE.evaluate_feature(self.goethite, feature_present, self.repository)
        routed_sym = SPE.evaluate_feature(
            self.goethite, feature_present, self.repository,
            raw_edge_policy="unresolved_symmetric_with_absence",
        )
        self.assertEqual(routed_default["evaluation"]["state"], "weak_support_on_qualified_record")
        self.assertTrue(routed_default["evaluation"]["raw_edge_review_required"])
        self.assertEqual(DD.presence_observation(routed_default)["state"], "satisfied")
        self.assertEqual(routed_sym["evaluation"]["state"], "presence_unresolved_raw_edge_minimum")
        self.assertEqual(DD.presence_observation(routed_sym)["state"], "evidence_missing")
        for routed in (routed_default, routed_sym):
            self.assertEqual(routed["H_state"], "not_independently_evaluated")
            self.assertFalse(routed["writeback_eligible"])
        with self.assertRaises(ValueError):
            SPE.evaluate_presence(presence_packet, curves, raw_edge_policy="not_a_policy")

        # Multi-record legacy track: unresolved raw-edge minimum must not be outranked
        # by non-detection on another record; single-record legacy F004 value is unchanged.
        x_edge = [0.90 + i * 0.005 for i in range(61)]
        y_edge = [0.20 + i * 0.005 for i in range(61)]
        mixed = {
            "R_edge": {"sensor": "S", "x": x_edge, "y": y_edge},
            "R_flat": {"sensor": "S", "x": list(self.x_nd), "y": list(self.y_nd)},
        }
        absent_1m = {"source_proposition": {"target": {"wavelength": 1.0}}}
        absence_mix = SPE.evaluate_absence(absent_1m, mixed)
        self.assertEqual(absence_mix["state"], "absence_unresolved_raw_edge_minimum")
        self.assertEqual(absence_mix["legacy_unqualified_state"], "absence_unresolved_no_usable_record")
        self.assertEqual(absence["legacy_unqualified_state"], "absence_unresolved_no_usable_record")

        # Real-corpus case: Albite F001 had legacy_non_detection contradicting its own
        # current raw-edge-unresolved state across the same six records.
        albite = self.samples["Albite HS324 Plagioclase"]
        albite_f001 = next(f for f in albite["features"] if f["uid"] == "F001")
        albite_eval = SPE.evaluate_feature(albite, albite_f001, self.repository)["evaluation"]
        self.assertEqual(albite_eval["state"], "absence_unresolved_raw_edge_minimum")
        self.assertEqual(albite_eval["legacy_unqualified_state"], "absence_unresolved_no_usable_record")
        self.assertFalse(albite_eval["physical_absence_proven"])

    def test_d8_engine_input_qa_flags_negative_and_blocks_nonpositive_continuum(self):
        # Negative points outside the target window: geometry runs but input QA flags them.
        y_off_window_neg = [
            (0.6 - 0.2 * math.exp(-0.5 * ((v - 1.4) / 0.03) ** 2)) if v > 1.0 else -0.05
            for v in self.x_nd
        ]
        curves_neg = {"R1": {"sensor": "SYNTH", "x": list(self.x_nd), "y": y_off_window_neg}}
        pkt = {"source_proposition": {"target": {"wavelength": 1.4}}}
        result = SPE.evaluate_presence(pkt, curves_neg)
        self.assertEqual(result["state"], "support_on_qualified_record")
        self.assertGreater(result["input_qa"]["negative_reflectance_point_count"], 0)
        self.assertIn("negative_reflectance_nonphysical", result["input_qa"]["warnings"])
        self.assertEqual(result["input_qa"]["physical_input_state"], "nonphysical_negative_or_nonpositive_reflectance_flagged")
        self.assertTrue(all(math.isfinite(r["depth"]) for r in result["records"]))

        # Non-positive continuum at the band bottom: fail-closed to unresolved geometry.
        curves_zero = {"R1": {"sensor": "SYNTH", "x": list(self.x_nd), "y": [0.0] * len(self.x_nd)}}
        zero_presence = SPE.evaluate_presence(pkt, curves_zero)
        self.assertEqual(zero_presence["state"], "unresolved_no_qualified_record")
        self.assertEqual(zero_presence["records"][0]["status"], "geometry_unresolved_nonpositive_continuum")
        self.assertFalse(zero_presence["records"][0]["position_compatible"])
        self.assertEqual(zero_presence["records"][0]["depth"], 0.0)
        zero_absence = SPE.evaluate_absence(pkt, curves_zero)
        self.assertEqual(zero_absence["state"], "absence_unresolved_no_usable_record")
        self.assertFalse(zero_absence["physical_absence_proven"])


if __name__ == "__main__":
    unittest.main()
