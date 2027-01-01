#!/usr/bin/env python3
"""Regression tests for Hunt 1977 physical-origin candidate evaluation."""
import copy
import json
import math
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import hunt_rules as HR
import spectral_proposition_engine as SPE


def packet(wavelength):
    return {
        "identity": {"entry": "Synthetic", "uid": "F001"},
        "source_proposition": {"target": {"wavelength": wavelength}},
    }


def pair_record(water_status="ok", water_geometry="ok", qualified_non_detection=False, oh_status="ok"):
    components = {
        "1.4": {
            "status": oh_status,
            "band_pos": 1.4,
            "depth": 0.1 if oh_status == "ok" else 0.0,
            "position_compatible": True,
            "geometry_status_before_noise": "ok",
        },
    }
    if water_status is not None:
        components["1.9"] = {
            "status": water_status,
            "band_pos": 1.9,
            "depth": 0.1 if water_status == "ok" else 0.0,
            "position_compatible": True,
            "geometry_status_before_noise": water_geometry,
            "qualified_non_detection": qualified_non_detection,
        }
    return {
        "record": "R1",
        "sensor": "SYNTH",
        "same_record_coverage": water_status is not None,
        "components": components,
        "qualified_absorption_pair": oh_status == "ok" and water_status == "ok",
        "physical_absence_proven": False,
    }


def qualified_metadata():
    return {
        "acquisition_context": "laboratory",
        "white_standard_correction": {
            "source": "synthetic_white_reference", "standard": "synthetic_standard",
            "applied_to_record": True, "residual_max_abs": 0.0, "residual_tolerance_abs": 0.001,
        },
    }


class HuntRulesRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.registry = HR.load_registry()

    def context(self, wavelength, observations):
        return HR.evaluate_hunt_context(
            {"entry": "Synthetic"}, {"uid": "F001"}, packet(wavelength), observations,
            registry=self.registry, measurement_metadata=qualified_metadata(),
        )

    def water_context(self, pair):
        observations = {}
        for rule in self.registry["rules"]:
            if rule["id"] in HR.WATER_RULE_IDS:
                observations[rule["id"]] = HR.water_pair_observations(rule, [pair])
        return self.context(1.4, observations)

    def test_registry_is_complete_and_candidate_only(self):
        self.assertEqual(len(self.registry["rules"]), 14)
        self.assertEqual(len(self.registry["process_classes"]), 5)
        self.assertEqual(len(self.registry["global_guards"]), 4)
        self.assertTrue(all(rule["writeback_eligible"] is False for rule in self.registry["rules"]))
        self.assertFalse(self.registry["evaluation_contract"]["writeback_eligible"])

    def test_invalid_registries_fail_closed(self):
        for kind in ("duplicate", "writeback"):
            with self.subTest(kind=kind):
                registry = copy.deepcopy(self.registry)
                registry.pop("_registry_sha256", None)
                if kind == "duplicate":
                    registry["rules"][1]["id"] = registry["rules"][0]["id"]
                else:
                    registry["rules"][0]["writeback_eligible"] = True
                with tempfile.TemporaryDirectory() as directory:
                    path = Path(directory) / "rules.json"
                    path.write_text(json.dumps(registry), encoding="utf-8")
                    with self.assertRaises(ValueError):
                        HR.load_registry(path)

    def test_target_scoping_not_mineral_name(self):
        rules = HR.triggered_rules(packet(1.4), self.registry)
        self.assertEqual({rule["id"] for rule in rules}, HR.WATER_RULE_IDS)
        rules = HR.triggered_rules(packet(2.35), self.registry)
        self.assertIn("carbonate_CO3_five_band_group", {rule["id"] for rule in rules})
        self.assertNotIn("molecular_water_H2O", {rule["id"] for rule in rules})

    def test_complete_water_pair_is_only_candidate_support(self):
        result = self.water_context(pair_record())
        states = {row["rule_id"]: row["state"] for row in result["candidates"]}
        self.assertEqual(states["molecular_water_H2O"], "candidate_supported_not_confirmed")
        self.assertEqual(states["hydroxyl_only_without_qualified_water"], "contradicted_on_qualified_record")
        self.assertEqual(result["guard_state"], "satisfied")
        self.assertEqual(result["hypothesis_state"], "candidate_supported_not_confirmed")
        self.assertEqual(result["competition_state"], "competing_hypothesis_contradictions_present")
        self.assertEqual(result["H_state"], "not_independently_evaluated")
        self.assertFalse(result["writeback_eligible"])

    def test_qualified_non_detection_supports_OH_only_not_absence(self):
        pair = pair_record(
            water_status="noise_level", water_geometry="ok", qualified_non_detection=True,
        )
        result = self.water_context(pair)
        states = {row["rule_id"]: row["state"] for row in result["candidates"]}
        self.assertEqual(states["hydroxyl_only_without_qualified_water"], "candidate_supported_not_confirmed")
        self.assertEqual(states["molecular_water_H2O"], "contradicted_on_qualified_record")
        self.assertFalse(result["physical_absence_proven"])

    def test_missing_coverage_is_not_a_negative(self):
        pair = pair_record(water_status=None)
        result = self.water_context(pair)
        states = {row["rule_id"]: row["state"] for row in result["candidates"]}
        self.assertEqual(states["molecular_water_H2O"], "partial_support_coverage_incomplete")
        self.assertEqual(result["guard_state"], "evidence_missing")
        self.assertFalse(result["physical_absence_proven"])

    def test_carbonate_group_cannot_complete_across_records(self):
        observations = {"R1": {}, "R2": {}}
        rule = next(rule for rule in self.registry["rules"] if rule["id"] == "carbonate_CO3_five_band_group")
        for index, component in enumerate(rule["components"]):
            observations["R1"][component["id"]] = {"state": "satisfied" if index < 4 else "evidence_missing", "coverage": True}
            observations["R2"][component["id"]] = {"state": "satisfied" if index == 4 else "evidence_missing", "coverage": True}
        result = self.context(2.35, {rule["id"]: observations})
        candidate = next(row for row in result["candidates"] if row["rule_id"] == rule["id"])
        self.assertEqual(candidate["state"], "partial_support_group_incomplete")
        self.assertEqual(candidate["compatible_records"], [])

        observations["R3"] = {
            component["id"]: {"state": "satisfied", "coverage": True}
            for component in rule["components"]
        }
        result = self.context(2.35, {rule["id"]: observations})
        candidate = next(row for row in result["candidates"] if row["rule_id"] == rule["id"])
        self.assertEqual(candidate["state"], "candidate_supported_not_confirmed")
        self.assertEqual(candidate["compatible_records"], ["R3"])

    def test_manual_shape_or_site_evidence_is_not_invented(self):
        rule = next(rule for rule in self.registry["rules"] if rule["id"] == "Fe2_olivine_two_site_shape_model")
        observations = {rule["id"]: {"R1": {rule["components"][0]["id"]: {"state": "satisfied", "coverage": True}}}}
        result = self.context(1.0, observations)
        candidate = next(row for row in result["candidates"] if row["rule_id"] == rule["id"])
        self.assertEqual(candidate["state"], "evidence_missing_manual_shape_or_site")
        self.assertIn("at_least_three_component_shape_decomposition", candidate["manual_evidence_required"])
        self.assertEqual(candidate["H_state"], "candidate_not_independently_confirmed")

    def test_required_violation_cannot_be_rescued_by_another_record(self):
        rule = next(rule for rule in self.registry["rules"] if rule["id"] == "hydroxyl_only_without_qualified_water")
        good = pair_record(water_status="noise_level", water_geometry="ok", qualified_non_detection=True)
        bad = dict(pair_record(), record="R2")
        observations = {rule["id"]: HR.water_pair_observations(rule, [good, bad])}
        result = self.context(1.4, observations)
        candidate = next(row for row in result["candidates"] if row["rule_id"] == rule["id"])
        self.assertEqual(candidate["state"], "unresolved_competing_record_states")
        self.assertEqual(candidate["guard_state"], "satisfied")
        self.assertEqual(candidate["compatible_records"], [])
        self.assertEqual(candidate["geometry_compatible_records"], ["R1"])
        self.assertEqual(candidate["contradicted_records"], ["R2"])

    def test_band_and_edge_observation_mappings(self):
        base = {"status": "ok", "position_compatible": True, "geometry_status_before_noise": "ok"}
        self.assertEqual(HR.band_observation(base)["state"], "satisfied")
        self.assertEqual(HR.band_observation(base, "qualified_non_detection")["state"], "violated")
        noise = dict(base, status="noise_level")
        self.assertEqual(HR.band_observation(noise)["state"], "violated")
        self.assertEqual(HR.band_observation(noise, "qualified_non_detection")["state"], "satisfied")
        missing = dict(base, status="no_spectrum_coverage")
        self.assertEqual(HR.band_observation(missing)["state"], "evidence_missing")
        edge = {"status": "ok", "observation_qualified": True, "observed_direction": "rising"}
        self.assertEqual(HR.edge_observation(edge, "rising")["state"], "satisfied")
        self.assertEqual(HR.edge_observation(edge, "falling")["state"], "violated")
        self.assertEqual(HR.edge_observation(dict(edge, observation_qualified=False), "rising")["state"], "evidence_missing")

    def test_water_pair_preserves_position_compatibility(self):
        pair = pair_record()
        pair["components"]["1.9"]["position_compatible"] = False
        molecular = next(rule for rule in self.registry["rules"] if rule["id"] == "molecular_water_H2O")
        observations = HR.water_pair_observations(molecular, [pair])
        self.assertEqual(observations["R1"]["water_combination_1p9"]["state"], "evidence_missing")

        oh_only = next(rule for rule in self.registry["rules"] if rule["id"] == "hydroxyl_only_without_qualified_water")
        observations = HR.water_pair_observations(oh_only, [pair])
        self.assertEqual(observations["R1"]["water_1p9_qualified_non_detection"]["state"], "evidence_missing")
        pair = pair_record(water_status="noise_level", water_geometry="ok", qualified_non_detection=True)
        pair["components"]["1.9"]["position_compatible"] = False
        observations = HR.water_pair_observations(oh_only, [pair])
        self.assertEqual(observations["R1"]["water_1p9_qualified_non_detection"]["state"], "evidence_missing")

    def test_empty_band_result_does_not_claim_coverage(self):
        self.assertFalse(HR.band_observation({})["coverage"])
        self.assertEqual(HR.band_observation({})["state"], "evidence_missing")

    def test_weak_only_without_declared_depth_definition_fails_closed(self):
        rule = next(rule for rule in self.registry["rules"] if rule["id"] == "Fe3_weak_spin_forbidden_band")
        component = rule["components"][0]
        observations = {rule["id"]: {"R1": {component["id"]: {"state": "satisfied", "coverage": True}}}}
        result = self.context(0.44, observations)
        candidate = next(row for row in result["candidates"] if row["rule_id"] == rule["id"])
        self.assertEqual(candidate["state"], "evidence_missing_weakness_definition")
        self.assertEqual(candidate["weakness_definition_state"], "missing")
        self.assertEqual(candidate["compatible_records"], [])
        self.assertEqual(candidate["geometry_compatible_records"], ["R1"])

    def test_synthetic_water_curve_uses_existing_geometry(self):
        x = [1.0 + 0.005 * index for index in range(401)]
        y = [
            1.0
            - 0.20 * math.exp(-0.5 * ((value - 1.4) / 0.02) ** 2)
            - 0.25 * math.exp(-0.5 * ((value - 1.9) / 0.025) ** 2)
            for value in x
        ]
        curves = {"R1": {"sensor": "SYNTH", "x": x, "y": y}}
        observations = SPE._hunt_observations(packet(1.4), curves, {"guards": []}, self.registry, 3.0, 0.02)
        result = self.context(1.4, observations)
        states = {row["rule_id"]: row["state"] for row in result["candidates"]}
        self.assertEqual(states["molecular_water_H2O"], "candidate_supported_not_confirmed")

    def test_engine_attachment_preserves_legacy_guards(self):
        library = json.loads((ROOT / "sample_parse_library.json").read_text(encoding="utf-8"))
        sample = next(sample for sample in library["samples"] if sample["entry"] == "Serpentine HS8")
        feature = next(feature for feature in sample["features"] if feature["uid"] == "F001")
        sentinel = {"guard_state": "not_applicable", "candidates": []}
        with mock.patch.object(SPE.HR, "evaluate_hunt_context", return_value=sentinel) as evaluate:
            result = SPE.evaluate_feature(sample, feature, SPE.CardRepository(ROOT / "sample_parse_cards_20261022" / "sample_parse_cards"))
        evaluate.assert_called_once()
        self.assertIs(result["hunt_context"], sentinel)
        self.assertEqual(result["hunt_guard_state"], "not_applicable")
        self.assertEqual(result["combined_with_hunt_guard_state"], result["combined_guard_state"])
        self.assertEqual(result["H_state"], "not_independently_evaluated")
        self.assertFalse(result["writeback_eligible"])

    def test_invalid_registries_fail_closed(self):
        for kind in ("duplicate", "writeback"):
            with self.subTest(kind=kind):
                registry = copy.deepcopy(self.registry)
                registry.pop("_registry_sha256", None)
                if kind == "duplicate":
                    registry["rules"][1]["id"] = registry["rules"][0]["id"]
                else:
                    registry["rules"][0]["writeback_eligible"] = True
                with tempfile.TemporaryDirectory() as directory:
                    path = Path(directory) / "rules.json"
                    path.write_text(json.dumps(registry), encoding="utf-8")
                    with self.assertRaises(ValueError):
                        HR.load_registry(path)

    def test_invalid_component_fields_fail_at_load(self):
        variants = []
        missing_center = copy.deepcopy(self.registry)
        del missing_center["rules"][0]["components"][0]["center_um"]
        variants.append(missing_center)
        missing_direction = copy.deepcopy(self.registry)
        del missing_direction["rules"][-1]["components"][0]["expected_direction"]
        variants.append(missing_direction)
        empty_trigger = copy.deepcopy(self.registry)
        empty_trigger["rules"][0]["trigger"]["wavelengths"] = []
        variants.append(empty_trigger)
        zero_tolerance = copy.deepcopy(self.registry)
        zero_tolerance["rules"][0]["trigger"]["tolerance_um"] = 0
        variants.append(zero_tolerance)
        empty_alternatives = copy.deepcopy(self.registry)
        empty_alternatives["rules"][2]["components"][1]["alternatives"] = []
        variants.append(empty_alternatives)
        for index, registry in enumerate(variants):
            with self.subTest(variant=index):
                registry.pop("_registry_sha256", None)
                with tempfile.TemporaryDirectory() as directory:
                    path = Path(directory) / "rules.json"
                    path.write_text(json.dumps(registry), encoding="utf-8")
                    with self.assertRaises(ValueError):
                        HR.load_registry(path)

    def test_registry_cache_is_content_aware(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "rules.json"
            registry = copy.deepcopy(self.registry)
            registry.pop("_registry_sha256", None)
            path.write_text(json.dumps(registry), encoding="utf-8")
            first = HR.load_registry(path)
            second = HR.load_registry(path)
            self.assertIs(first, second)
            registry["rules"][0]["id"] = "changed_rule_id"
            path.write_text(json.dumps(registry, indent=2), encoding="utf-8")
            third = HR.load_registry(path)
            self.assertNotEqual(first["_registry_sha256"], third["_registry_sha256"])

    def test_water_guard_not_applicable_cannot_be_bypassed(self):
        clark = {"guards": [{
            "rule_id": "water_hydroxyl_pair",
            "status": "not_applicable",
            "state": "water_OH_pair_not_evaluable_earth_atmosphere_use_alternative_diagnostic",
            "missing_evidence": ["atmospheric_correction", "atmospheric_transmittance_mask"],
        }]}
        not_applicable = HR.water_guard_not_applicable(clark)
        observations = {}
        for rule in self.registry["rules"]:
            if rule["id"] in HR.WATER_RULE_IDS:
                observations[rule["id"]] = HR.water_pair_observations(rule, [pair_record()])
        result = HR.evaluate_hunt_context(
            {"entry": "Synthetic"}, {"uid": "F001"}, packet(1.4), observations,
            registry=self.registry, measurement_metadata=qualified_metadata(), not_applicable_rules=not_applicable,
        )
        self.assertEqual(result["guard_state"], "not_applicable")
        self.assertTrue(all(row["state"] == "not_applicable" for row in result["candidates"]))
        self.assertFalse(any(row["compatible_records"] for row in result["candidates"]))

    def test_duplicate_geometry_is_memoized(self):
        x = [2.0 + 0.005 * index for index in range(161)]
        y = [1.0 - 0.1 * math.exp(-0.5 * ((value - 2.2) / 0.02) ** 2) for value in x]
        curves = {"R1": {"sensor": "SYNTH", "x": x, "y": y}}
        with mock.patch.object(SPE, "_anchored", wraps=SPE._anchored) as anchored:
            SPE._hunt_observations(packet(2.2), curves, {"guards": []}, self.registry, 3.0, 0.02)
        calls = [call for call in anchored.call_args_list if call.args[2] == 2.2]
        self.assertEqual(len(calls), 1)

    def test_sulfur_edge_is_evaluable_inside_asd_range(self):
        rule = next(rule for rule in self.registry["rules"] if rule["id"] == "sulfur_conduction_edge")
        component = rule["components"][0]
        self.assertGreaterEqual(component["interval_um"][0], 0.35)
        x = [0.2 + 0.005 * index for index in range(141)]
        y = [0.2 + 0.6 / (1.0 + math.exp(-(value - 0.45) / 0.01)) for value in x]
        packet_edge = {"source_proposition": {"target": {"wavelength": 0.45, "interval": component["interval_um"]}}}
        result = SPE.evaluate_edge(packet_edge, {"R1": {"sensor": "ASDFR", "x": x, "y": y}})
        self.assertTrue(result["records"][0]["observation_qualified"])

    def test_measurement_metadata_is_forwarded(self):
        library = json.loads((ROOT / "sample_parse_library.json").read_text(encoding="utf-8"))
        sample = next(sample for sample in library["samples"] if sample["entry"] == "Serpentine HS8")
        feature = next(feature for feature in sample["features"] if feature["uid"] == "F001")
        metadata = {"fwhm_um": 0.01, "spectral_sampling_um": 0.001, "snr": 100.0, "source": "synthetic-test"}
        with mock.patch.object(SPE, "evaluate_feature", wraps=SPE.evaluate_feature) as evaluate:
            SPE.evaluate_feature_sensitivity(sample, feature, mock.Mock(), measurement_metadata=metadata)
        self.assertEqual(evaluate.call_count, 9)
        self.assertTrue(all(call.kwargs["measurement_metadata"] is metadata for call in evaluate.call_args_list))
        with mock.patch.object(SPE, "evaluate_feature", wraps=SPE.evaluate_feature) as evaluate:
            SPE.evaluate_library(library, ROOT / "sample_parse_cards_20261022" / "sample_parse_cards", entries={"Serpentine HS8"}, uids={"F001"}, measurement_metadata=metadata)
        self.assertTrue(all(call.kwargs["measurement_metadata"] is metadata for call in evaluate.call_args_list))

    def test_custom_precedence_cannot_mask_B_availability(self):
        custom = copy.deepcopy(self.registry)
        custom["evaluation_contract"]["guard_precedence"] = ["satisfied", "evidence_missing", "violated", "not_applicable"]
        observations = {}
        for rule in custom["rules"]:
            if rule["id"] in HR.WATER_RULE_IDS:
                observations[rule["id"]] = HR.water_pair_observations(rule, [pair_record(water_status=None)])
        result = HR.evaluate_hunt_context(
            {"entry": "Synthetic"}, {"uid": "F001"}, packet(1.4), observations,
            registry=custom, measurement_metadata=qualified_metadata(),
        )
        self.assertEqual(result["guard_state"], "evidence_missing")
        self.assertEqual(result["guard_state_semantics"], "B_observation_availability_only_not_H_support_or_competition")

    def test_repeated_combination_is_deterministic(self):
        observations = {"molecular_water_H2O": HR.water_pair_observations(
            next(rule for rule in self.registry["rules"] if rule["id"] == "molecular_water_H2O"), [pair_record()],
        )}
        first = self.context(1.4, observations)
        second = self.context(1.4, observations)
        self.assertEqual(first, second)


if __name__ == "__main__":
    unittest.main()
