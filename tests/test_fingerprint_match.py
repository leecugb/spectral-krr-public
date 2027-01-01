#!/usr/bin/env python3
"""Regression tests for stored spectral-fingerprint interval matching."""
import copy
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
import spectral_proposition_engine as SPE


def gaussian(x, center, depth=0.25, width=0.02):
    return [1.0 - depth * math.exp(-0.5 * ((value - center) / width) ** 2) for value in x]


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class SyntheticRepository:
    def __init__(self, cards_dir, curves):
        self.cards_dir = Path(cards_dir)
        self._curves = curves

    def curves(self, entry):
        return {"card": "synthetic.html", "curves": self._curves,
                "source_basis": "synthetic_test", "record_provenance": {}}


def write_card(directory, left, right, points):
    part = {
        "role": "interval", "source_uid": None, "curve": 0,
        "sensor": "BECK", "endpoint_source": "handle",
        "left": left, "right": right,
        "index_start": 0, "index_end": len(points) - 1,
        "point_count": len(points), "points": points,
    }
    part["sha256"] = hashlib.sha256(canonical(part).encode("utf-8")).hexdigest()
    payload = {
        "status": "recorded", "reason": None,
        "source_card_sha256": "synthetic-card-hash",
        "parts": [part],
    }
    path = Path(directory) / "synthetic.html"
    path.write_text(
        '<html><body data-sample="Synthetic"><table><tr data-fk="F001">'
        '<td>band</td><td><pre class="fingerprint-json" data-uid="F001">'
        + json.dumps(payload) + "</pre></td></tr></table></body></html>",
        encoding="utf-8",
    )
    return path, payload


class FingerprintMatchRegression(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.x = [0.4 + index * 0.005 for index in range(241)]
        self.y = gaussian(self.x, 0.954)
        self.points = [[round(value, 4), round(reflectance, 6)] for value, reflectance in zip(self.x, self.y)]
        _, payload = write_card(self.tempdir.name, 0.90, 1.05, self.points)
        self.feature = {"uid": "F001", "feature_type": "fingerprint_match", "spectral_fingerprint": payload}
        self.sample = {"entry": "Synthetic", "features": [self.feature]}
        self.constraints = {"fit_constraint": 0.8, "depth_constraints": [0.01, None]}

    def tearDown(self):
        self.tempdir.cleanup()

    def repository(self, curves=None):
        curves = curves or {"R1": {"sensor": "BECK", "x": self.x, "y": self.y}}
        return SyntheticRepository(self.tempdir.name, curves)

    def evaluate(self, constraints=None, feature=None, repository=None):
        return FM.evaluate_feature(
            self.sample, feature or self.feature, repository or self.repository(),
            constraints=self.constraints if constraints is None else constraints,
        )

    def test_stored_fingerprint_is_present_on_same_spectrum(self):
        result = self.evaluate()
        self.assertEqual(result["state"], "fingerprint_present_on_qualified_record")
        self.assertEqual(result["accepted_record_count"], 1)
        self.assertEqual(result["accepted_fingerprint_record_pair_count"], 1)
        self.assertEqual(result["accepted_part_record_pair_count"], 1)
        self.assertEqual(result["identity"], {"entry": "Synthetic", "uid": "F001"})
        self.assertEqual(result["records"][0]["records"][0]["resampling_mode"], "linear_interp")
        self.assertTrue(result["record_groups"][0]["accepted"])
        self.assertEqual(result["records"][0]["records"][0]["raw_slope_guard_status"], "not_applicable")
        self.assertFalse(result["writeback_eligible"])

    def test_missing_constraints_fail_closed(self):
        result = self.evaluate(constraints={})
        self.assertEqual(result["state"], "evidence_missing")
        self.assertEqual(result["accepted_record_count"], 0)
        record = result["records"][0]["records"][0]
        self.assertEqual(record["reason"], "constraints_not_declared")
        self.assertEqual(record["constraint_state"], "evidence_missing_constraints")
        self.assertFalse(result["constraints_declared"])

    def test_direction_only_declaration_is_underconstrained(self):
        part = {"left": 0.90, "right": 1.05, "x": self.x, "y": self.y}
        raw = {"sensor": "BECK", "x": self.x, "y": self.y}
        result = FM.evaluate_fingerprint_part(
            part, "R1", raw,
            constraints={"raw_slope_constraints": {"expected_direction": "match_reference"}},
        )
        self.assertEqual(result["state"], "evidence_missing")
        self.assertEqual(result["reason"], "constraints_not_declared")

    def test_flat_reference_cannot_bypass_slope_guard(self):
        count = len(self.x)
        part = {"left": 0.90, "right": 1.05, "x": self.x, "y": [1.0] * count}
        target_y = [1.0 + 0.2 * index / (count - 1) for index in range(count)]
        raw = {"sensor": "BECK", "measurement": "AREF", "x": self.x, "y": target_y}
        result = FM.evaluate_fingerprint_part(
            part, "R1", raw,
            constraints={
                "raw_slope_constraints": {"expected_direction": "match_reference", "tolerance_per_um": 0.001},
                "fit_constraint": 0.8,
            },
        )
        self.assertEqual(result["state"], "not_observed_on_qualified_record")
        self.assertEqual(result["reason"], "raw_slope_constraint")

    def test_weak_broad_absorption_is_not_accepted_without_constraints(self):
        weak = gaussian(self.x, 0.954, depth=0.001, width=0.04)
        unconstrained = FM.evaluate_feature(
            self.sample, self.feature,
            self.repository({"R1": {"sensor": "BECK", "x": self.x, "y": weak}}),
        )
        self.assertEqual(unconstrained["state"], "evidence_missing")
        constrained = FM.evaluate_feature(
            self.sample, self.feature,
            self.repository({"R1": {"sensor": "BECK", "x": self.x, "y": weak}}),
            constraints=self.constraints,
        )
        self.assertEqual(constrained["state"], "not_observed_on_qualified_record")

    def test_flat_spectrum_is_not_observed_not_physical_absence(self):
        flat = [1.0 for _ in self.x]
        result = self.evaluate(repository=self.repository({"R1": {"sensor": "BECK", "x": self.x, "y": flat}}))
        self.assertEqual(result["state"], "not_observed_on_qualified_record")
        self.assertFalse(result["physical_absence_proven"])

    def test_resampling_and_constraint_failure(self):
        coarse_x = self.x[::2]
        coarse_y = gaussian(coarse_x, 0.954)
        result = self.evaluate(
            constraints={"depth_constraints": [0.5, None]},
            repository=self.repository({"R1": {"sensor": "BECK", "x": coarse_x, "y": coarse_y}}),
        )
        record = result["records"][0]["records"][0]
        self.assertEqual(record["state"], "not_observed_on_qualified_record")
        self.assertEqual(record["reason"], "fit_or_depth_constraints")
        observation = FM.presence_observation(record)
        self.assertEqual(observation["state"], "violated")

    def test_raw_rising_edge_is_rejected_before_cr_fitting(self):
        count = len(self.x)
        reference_y = [1.0 - 0.2 * index / (count - 1) for index in range(count)]
        target_y = [0.8 + 0.2 * index / (count - 1) for index in range(count)]
        part = {"left": 0.90, "right": 1.05, "x": self.x, "y": reference_y}
        raw = {"sensor": "BECK", "measurement": "AREF", "x": self.x, "y": target_y}
        result = FM.evaluate_fingerprint_part(
            part, "R1", raw,
            constraints={
                "raw_slope_constraints": {"expected_direction": "falling"},
                "fit_constraint": 0.8,
            },
        )
        self.assertEqual(result["state"], "not_observed_on_qualified_record")
        self.assertEqual(result["reason"], "raw_slope_constraint")
        self.assertEqual(result["raw_slope_guard_status"], "violated")
        self.assertLess(result["reference_raw_continuum_slope_per_um"], 0)
        self.assertGreater(result["raw_continuum_slope_per_um"], 0)
        self.assertNotIn("r2", result)

    def test_reference_slope_matching_allows_identical_record(self):
        result = self.evaluate(constraints={
            "raw_slope_constraints": {"expected_direction": "match_reference"},
            "fit_constraint": 0.8,
            "depth_constraints": [0.01, None],
        })
        self.assertEqual(result["state"], "fingerprint_present_on_qualified_record")
        record = result["records"][0]["records"][0]
        self.assertEqual(record["raw_slope_guard_status"], "satisfied")

    def test_gaussian_fwhm_mode_is_explicit(self):
        result = FM.evaluate_feature(self.sample, self.feature, self.repository(), fwhm_um=0.01, constraints=self.constraints)
        record = result["records"][0]["records"][0]
        self.assertEqual(record["resampling_mode"], "gaussian_fwhm")
        self.assertFalse(record["instrument_kernel_validated"])

    def test_four_point_fingerprint_is_evaluable(self):
        small = []
        for target in (0.90, 0.93, 0.97, 1.02):
            small.append(min(self.points, key=lambda point: abs(point[0] - target)))
        small.sort(key=lambda point: point[0])
        with tempfile.TemporaryDirectory() as directory:
            _, payload = write_card(directory, 0.90, 1.05, small)
            feature = dict(self.feature, spectral_fingerprint=payload)
            repo = SyntheticRepository(directory, {"R1": {"sensor": "BECK", "x": self.x, "y": self.y}})
            result = FM.evaluate_feature(
                self.sample, feature, repo,
                constraints={"depth_constraints": [0.001, None]},
            )
        self.assertEqual(result["state"], "fingerprint_present_on_qualified_record")

    def test_multiple_parts_require_same_record_and_unique_record_count(self):
        feature = copy.deepcopy(self.feature)
        second = copy.deepcopy(feature["spectral_fingerprint"]["parts"][0])
        second["role"] = "second_component"
        second.pop("sha256")
        second["sha256"] = hashlib.sha256(canonical(second).encode("utf-8")).hexdigest()
        feature["spectral_fingerprint"]["parts"].append(second)
        result = self.evaluate(feature=feature)
        self.assertEqual(result["accepted_record_count"], 1)
        self.assertEqual(result["accepted_fingerprint_record_pair_count"], 2)
        self.assertEqual(result["accepted_part_record_pair_count"], 2)
        self.assertEqual(result["record_groups"][0]["required_part_count"], 2)
        self.assertEqual(result["record_groups"][0]["accepted_part_count"], 2)

    def test_part_hash_mismatch_fails_closed(self):
        feature = copy.deepcopy(self.feature)
        feature["spectral_fingerprint"]["parts"][0]["points"][0][1] += 0.01
        result = self.evaluate(feature=feature)
        self.assertEqual(result["state"], "evidence_missing")
        self.assertEqual(result["records"][0]["reason"], "fingerprint_part_sha256_mismatch")

    def test_official_axis_rounding_at_fingerprint_endpoints(self):
        rounded_axis = list(self.x)
        left_index = min(range(len(rounded_axis)), key=lambda index: abs(rounded_axis[index] - 0.90))
        right_index = min(range(len(rounded_axis)), key=lambda index: abs(rounded_axis[index] - 1.05))
        rounded_axis[left_index] = 0.90 - 1e-7
        rounded_axis[right_index] = 1.05 + 1e-7
        result = self.evaluate(repository=self.repository({
            "R1": {"sensor": "BECK", "x": rounded_axis, "y": self.y},
        }))
        self.assertEqual(result["state"], "fingerprint_present_on_qualified_record")
        record = result["records"][0]["records"][0]
        self.assertGreater(record["endpoint_axis_tolerance_um"], 1e-7)

    def test_multipart_missing_coverage_cannot_become_qualified_negative(self):
        feature = copy.deepcopy(self.feature)
        second = copy.deepcopy(feature["spectral_fingerprint"]["parts"][0])
        second["role"] = "other_sensor_component"
        second["sensor"] = "ASDNG"
        second.pop("sha256")
        second["sha256"] = hashlib.sha256(canonical(second).encode("utf-8")).hexdigest()
        feature["spectral_fingerprint"]["parts"].append(second)
        flat = [1.0 for _ in self.x]
        result = self.evaluate(
            feature=feature,
            repository=self.repository({"R1": {"sensor": "BECK", "x": self.x, "y": flat}}),
        )
        self.assertEqual(result["state"], "evidence_missing")
        self.assertEqual(result["record_groups"][0]["state"], "evidence_missing")
        observation = FM.observations_by_record(result)["R1"]
        self.assertEqual(observation["state"], "evidence_missing")

    def test_missing_part_hash_fails_closed(self):
        feature = copy.deepcopy(self.feature)
        feature["spectral_fingerprint"]["parts"][0].pop("sha256")
        result = self.evaluate(feature=feature)
        self.assertEqual(result["state"], "evidence_missing")
        self.assertEqual(result["records"][0]["reason"], "fingerprint_part_sha256_missing")

    def test_descending_fingerprint_axis_fails_closed(self):
        feature = copy.deepcopy(self.feature)
        part = feature["spectral_fingerprint"]["parts"][0]
        part["points"] = list(reversed(part["points"]))
        part.pop("sha256")
        part["sha256"] = hashlib.sha256(canonical(part).encode("utf-8")).hexdigest()
        result = self.evaluate(feature=feature)
        self.assertEqual(result["state"], "evidence_missing")
        self.assertEqual(result["records"][0]["reason"], "fingerprint_axis_not_strictly_increasing")

    def test_engine_routes_single_uid_fingerprint_match(self):
        result = SPE.evaluate_feature(
            self.sample, self.feature, self.repository(),
            measurement_metadata={"fingerprint_constraints": self.constraints},
        )
        self.assertEqual(result["execution_type"], "fingerprint_match")
        self.assertEqual(result["evaluation_method"], "stored_fingerprint_CR_resampled_fit_v1")
        self.assertEqual(result["proposition_type"], "fingerprint_observation")
        self.assertEqual(result["evaluation"]["identity"]["uid"], "F001")
        self.assertEqual(result["evaluation"]["fingerprint_part_count"], 1)
        self.assertEqual(result["H_state"], "not_independently_evaluated")
        self.assertFalse(result["writeback_eligible"])

    def test_engine_override_routes_existing_band_without_type_mutation(self):
        feature = dict(self.feature, feature_type="band")
        result = SPE.evaluate_feature(
            self.sample, feature, self.repository(),
            measurement_metadata={"fingerprint_constraints": self.constraints},
            execution_override=FM.EXECUTION_TYPE,
        )
        self.assertEqual(result["execution_type"], "fingerprint_match")
        self.assertEqual(result["proposition_type"], "band_observation")
        self.assertEqual(feature["feature_type"], "band")
    def test_residual_constraint_is_forwarded_to_cramm(self):
        result = self.evaluate(constraints=dict(self.constraints, residual_max_abs=0.0))
        record = result["records"][0]["records"][0]
        self.assertEqual(record["state"], "not_observed_on_qualified_record")
        self.assertEqual(record["reason"], "residual_structure_constraint")
        self.assertEqual(record["residual_max_abs_constraint"], 0.0)
        self.assertIsNotNone(record["residual_rms"])
        self.assertIn("low_dof_review_required", record)

    def test_malformed_constraints_fail_closed_before_fitting(self):
        cases = (
            ({"fit_constraint": 0.8, "depth_constraints": 0.01}, "invalid_depth_constraints"),
            ({"fit_constraint": 0.8, "depth_constraints": [0.2, 0.1]}, "invalid_depth_constraint_order"),
            ({"fit_constraint": True}, "invalid_fit_constraint"),
            ({"fit_constraint": 0.8, "raw_slope_constraints": {"expected_direction": "unknown"}},
             "invalid_raw_slope_direction"),
            ({"fit_constraint": 0.8, "residual_max_abs": -0.1}, "invalid_residual_max_abs"),
        )
        for constraints, reason in cases:
            with self.subTest(reason=reason):
                record = self.evaluate(constraints=constraints)["records"][0]["records"][0]
                self.assertEqual(record["state"], "evidence_missing")
                self.assertEqual(record["reason"], reason)
                self.assertEqual(record["constraint_state"], "invalid_constraints")
                self.assertNotIn("r2", record)

    def test_exact_duplicate_part_hash_cannot_add_support(self):
        feature = copy.deepcopy(self.feature)
        duplicate = copy.deepcopy(feature["spectral_fingerprint"]["parts"][0])
        feature["spectral_fingerprint"]["parts"].append(duplicate)
        result = self.evaluate(feature=feature)
        self.assertEqual(result["state"], "evidence_missing")
        self.assertEqual(result["accepted_record_count"], 0)
        self.assertEqual(result["records"][1]["reason"], "duplicate_fingerprint_part_sha256")

    def test_sensor_spelling_is_normalised_but_mismatch_is_explicit(self):
        accepted = self.evaluate(repository=self.repository({
            "R1": {"sensor": " beck ", "x": self.x, "y": self.y},
        }))
        self.assertEqual(accepted["state"], "fingerprint_present_on_qualified_record")
        mismatch = self.evaluate(repository=self.repository({
            "R1": {"sensor": "ASDNG", "x": self.x, "y": self.y},
        }))
        record = mismatch["records"][0]["records"][0]
        self.assertEqual(mismatch["state"], "evidence_missing")
        self.assertEqual(record["state"], "evidence_missing_sensor_mismatch")
        self.assertEqual(record["reason"], "no_target_record_with_matching_sensor")
        self.assertEqual(record["available_target_sensors"], ["ASDNG"])

    def test_absence_proposition_is_not_relabelled_as_fingerprint_presence(self):
        feature = dict(self.feature, feature_type="band", polarity="absent")
        result = SPE.evaluate_feature(
            self.sample, feature, self.repository(),
            measurement_metadata={"fingerprint_constraints": self.constraints},
            execution_override=FM.EXECUTION_TYPE,
        )
        self.assertEqual(result["evaluation_method"], "absence_scope_passthrough_v1")
        self.assertNotEqual(result["evaluation"].get("schema"), FM.SCHEMA)
        self.assertEqual(result["evaluation"]["state"], "absence_unresolved_non_band_typed_evaluator_required")

    def test_exact_endpoints_replace_half_interval_means(self):
        x = [1.0, 1.25, 1.5, 1.75, 2.0]
        y = [0.0, 100.0, 100.0, 10.0, 0.0]
        geometry = FM._raw_endpoint_geometry(x, y, 1.0, 2.0)
        self.assertEqual(geometry["continuum_left_reflectance"], 0.0)
        self.assertEqual(geometry["continuum_right_reflectance"], 0.0)
        self.assertEqual(geometry["raw_continuum_slope_per_um"], 0.0)
        self.assertEqual(geometry["raw_endpoint_method"], "linear_interpolated_exact_endpoints_v1")

    def test_cross_gap_fingerprint_cannot_be_accepted_by_high_r2(self):
        target_y = list(self.y)
        for index, value in enumerate(self.x):
            if 0.93 <= value <= 0.98:
                target_y[index] = -1.23e34
        part = {"uid": "F001", "left": 0.90, "right": 1.05, "x": self.x, "y": self.y}
        raw = {"sensor": "BECK", "measurement": "AREF", "x": self.x, "y": target_y}
        result = FM.evaluate_fingerprint_part(part, "R1", raw, constraints=self.constraints)
        self.assertEqual(result["state"], "evidence_missing_coverage")
        self.assertEqual(result["reason"], "not_testable_channel_gap")
        self.assertEqual(result["diagnostic_availability"], "not_testable_channel_gap")
        self.assertFalse(result["accepted"])
        self.assertNotIn("r2", result)
        self.assertEqual(FM.presence_observation(result)["state"], "evidence_missing")
        self.assertEqual(self.y, gaussian(self.x, 0.954))

    def test_raw_numeric_constraints_require_comparable_measurement_scale(self):
        part = {"uid": "F001", "left": 0.90, "right": 1.05, "x": self.x, "y": self.y}
        raw = {"sensor": "BECK", "measurement": "RREF", "x": self.x, "y": self.y}
        continuum = FM.evaluate_fingerprint_part(part, "R1", raw, constraints={
            "fit_constraint": 0.8, "continuum_constraints": {"left_min": 0.1},
        })
        self.assertEqual(continuum["state"], "evidence_missing")
        self.assertEqual(continuum["reason"], "raw_continuum_scale_not_comparable")
        slope = FM.evaluate_fingerprint_part(part, "R1", raw, constraints={
            "fit_constraint": 0.8,
            "raw_slope_constraints": {"expected_direction": "match_reference", "tolerance_per_um": 0.01},
        })
        self.assertEqual(slope["state"], "evidence_missing")
        self.assertEqual(slope["raw_slope_error"], "raw_slope_scale_not_comparable")
        direction_only = FM.evaluate_fingerprint_part(part, "R1", raw, constraints={
            "fit_constraint": 0.8,
            "raw_slope_constraints": {"expected_direction": "match_reference"},
        })
        self.assertEqual(direction_only["state"], "fingerprint_present_on_qualified_record")
        explicitly_comparable = FM.evaluate_fingerprint_part(part, "R1", raw, constraints={
            "fit_constraint": 0.8, "continuum_constraints": {"left_min": 0.1},
            "raw_level_scale_comparable": True,
        })
        self.assertNotEqual(explicitly_comparable.get("reason"), "raw_continuum_scale_not_comparable")

    def test_malformed_target_records_fail_closed_per_record_without_raising(self):
        part = {"uid": "F001", "left": 0.90, "right": 1.05, "x": self.x, "y": self.y}
        bad_inputs = [
            {"sensor": "BECK", "x": [1.0, 1.1], "y": [0.9, 0.8, 0.7]},  # length mismatch
            {"sensor": "BECK", "y": self.y},  # missing x
            {"sensor": "BECK", "x": "not_an_axis", "y": [1, 2, 3]},  # string axis
            {"sensor": "BECK", "x": self.x, "y": ["bad"] * len(self.x)},  # nonnumeric
            None,  # non-mapping record
        ]
        for raw in bad_inputs:
            with self.subTest(raw_type=type(raw).__name__):
                row = FM.evaluate_fingerprint_part(part, "R_BAD", raw, constraints=self.constraints)
                self.assertEqual(row["state"], "evidence_missing")
                self.assertEqual(row["reason"], "invalid_target_record")
                self.assertFalse(row["target_record_valid"])
                self.assertFalse(row["accepted"])
                self.assertFalse(row["physical_absence_proven"])
                self.assertEqual(FM.presence_observation(row)["state"], "evidence_missing")

    def test_bad_record_does_not_abort_sibling_record_or_other_uids(self):
        curves = {
            "R1": {"sensor": "BECK", "x": self.x, "y": self.y},
            "R2": {"sensor": "BECK", "x": self.x[:20], "y": self.y},  # malformed length
        }
        result = self.evaluate(repository=self.repository(curves))
        self.assertEqual(result["state"], "fingerprint_present_on_qualified_record")
        self.assertEqual(result["accepted_records"], ["R1"])
        groups = {group["record"]: group for group in result["record_groups"]}
        self.assertTrue(groups["R1"]["accepted"])
        self.assertEqual(groups["R2"]["state"], "evidence_missing")
        self.assertFalse(groups["R2"]["accepted"])
        self.assertEqual(FM.observations_by_record(result)["R2"]["state"], "evidence_missing")
        self.assertEqual(result["target_record_error_count"], 1)
        self.assertEqual(result["target_record_errors"][0]["record"], "R2")

        # Relation path across two UIDs on the same repository stays per-feature/per-record.
        import fingerprint_reasoning as FR
        feature2 = copy.deepcopy(self.feature)
        feature2["uid"] = "F002"
        sample = {"entry": "Synthetic", "features": [self.feature, feature2]}
        repo = self.repository(curves)
        repo._curves = curves
        explicit = {
            "id": "pair", "H_candidate": "pair", "source": "test",
            "required_uids": ["F001", "F002"], "writeback_eligible": False,
        }
        run = FR.evaluate_sample(
            sample, repo, [explicit], constraints_by_uid={"F001": self.constraints, "F002": self.constraints},
            use_card_relations=False,
        )
        self.assertEqual(run["summary"]["features_with_errors"], 0)
        self.assertEqual(run["summary"]["target_record_error_count"], 2)
        combination = run["fingerprint_reasoning"]["evaluations"][0]
        self.assertEqual(combination["state"], "candidate_supported_not_confirmed")
        self.assertEqual(combination["compatible_records"], ["R1"])

    def test_duplicate_part_fields_separate_hash_validation_from_eligibility(self):
        duplicate_feature = copy.deepcopy(self.feature)
        duplicate_feature["spectral_fingerprint"]["parts"].append(
            copy.deepcopy(duplicate_feature["spectral_fingerprint"]["parts"][0])
        )
        normalised = FM.feature_fingerprints(duplicate_feature)
        self.assertEqual(normalised[0]["part_hash_validated"], True)
        self.assertTrue(normalised[0]["part_hash_unique"])
        self.assertTrue(normalised[0]["part_integrity_accepted"])
        dup = normalised[1]
        self.assertEqual(dup["status"], "integrity_error")
        self.assertEqual(dup["reason"], "duplicate_fingerprint_part_sha256")
        self.assertIs(dup["part_hash_validated"], True)
        self.assertIs(dup["part_hash_unique"], False)
        self.assertIs(dup["part_integrity_accepted"], False)
        self.assertEqual(dup["duplicate_of_part_index"], 0)

        result = self.evaluate(feature=duplicate_feature)
        row = result["records"][1]
        self.assertIs(row["part_hash_validated"], True)
        self.assertIs(row["part_hash_unique"], False)
        self.assertIs(row["part_integrity_accepted"], False)
        self.assertEqual(row["part_integrity_accepted"], False)

    def test_residual_only_and_boundary_declaration_semantics_locked(self):
        self.assertFalse(FM.constraints_declared({"residual_max_abs": 0.05}))
        self.assertFalse(FM.constraints_declared({"depth_constraints": [0, None]}))
        self.assertFalse(FM.constraints_declared({"depth_constraints": [None, 0]}))
        self.assertTrue(FM.constraints_declared({"depth_constraints": [0.01, None]}))
        self.assertFalse(FM.constraints_declared({"raw_slope_constraints": {"min_slope_per_um": 0.1}}))
        zero_continuum = {key: 0 for key in (
            "left_min", "left_max", "mean_min", "mean_max",
            "right_min", "right_max", "ratio_min", "ratio_max",
        )}
        self.assertFalse(FM.constraints_declared({"continuum_constraints": zero_continuum}))
        self.assertTrue(FM.constraints_declared({
            "continuum_constraints": dict(zero_continuum, mean_min=0.5, mean_max=0.9),
        }))
        # Residual acts as a veto only once quantitative acceptance is declared.
        combined = self.evaluate(constraints=dict(self.constraints, residual_max_abs=0.0))
        self.assertTrue(combined["constraints_declared"])
        record = combined["records"][0]["records"][0]
        self.assertEqual(record["constraint_state"], "declared")
        self.assertEqual(record["reason"], "residual_structure_constraint")
        # Malformed residual bound fails closed with validation error, not NaN skip.
        invalid = self.evaluate(constraints={"fit_constraint": 0.8, "residual_max_abs": float("nan")})
        self.assertEqual(invalid["records"][0]["records"][0]["reason"], "invalid_residual_max_abs")

    def test_raw_slope_guard_direct_validation_never_raises_on_bad_rules(self):
        part = {"x": self.x, "y": self.y}
        cases = [
            ({"raw_slope_constraints": {"expected_direction": "sideways"}}, "invalid_raw_slope_direction"),
            ({"raw_slope_constraints": {"expected_direction": "rising", "tolerance_per_um": -1}}, "invalid_raw_slope_tolerance"),
            ({"raw_slope_constraints": {"min_slope_per_um": 0.5, "max_slope_per_um": 0.1}}, "invalid_raw_slope_bound_order"),
            ({"raw_slope_constraints": ["bad"]}, "invalid_raw_slope_constraints"),
        ]
        for constraints, expected_code in cases:
            with self.subTest(code=expected_code):
                guard = FM._raw_slope_guard(part, self.x, self.y, 0.90, 1.05, constraints)
                self.assertEqual(guard["raw_slope_guard_status"], "invalid_constraints")
                self.assertIs(guard["raw_slope_compatible"], False)
                self.assertEqual(guard["raw_slope_error"], expected_code)
        valid = FM._raw_slope_guard(
            part, self.x, self.y, 0.90, 1.05,
            {"raw_slope_constraints": {"expected_direction": "falling"}},
        )
        self.assertIn(valid["raw_slope_guard_status"], {"satisfied", "violated"})


if __name__ == "__main__":
    unittest.main()
