#!/usr/bin/env python3
"""Regression tests for literature-grounded physical measurement guards."""
import math
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import clark_rules as CR
import physical_guards as PG
import spectral_semantics as SS


class PhysicalGuardRegression(unittest.TestCase):
    def test_atmospheric_non_testability_is_not_physical_absence(self):
        remote = PG.observing_condition(1.9, {"acquisition_context": "earth_atmosphere_remote"})
        self.assertEqual(remote["status"], "evidence_missing")
        self.assertEqual(remote["diagnostic_availability"], "not_testable_atmospheric_window")
        self.assertFalse(remote["physical_absence_proven"])
        self.assertIn("alternative_diagnostic", remote)
        corrected = PG.observing_condition(1.9, {
            "acquisition_context": "earth_atmosphere_remote",
            "atmospheric_correction": {"method": "synthetic", "source": "synthetic_correction", "applied_to_record": True},
            "atmospheric_transmittance_mask": {
                "source": "synthetic_mask", "wavelength_um": [1.8, 2.0],
                "transmittance": [1.0, 1.0], "minimum_transmittance": 0.1,
            },
        })
        self.assertEqual(corrected["status"], "satisfied")
        self.assertTrue(corrected["residual_atmospheric_review_required"])
        laboratory = PG.observing_condition(1.9, {"acquisition_context": "laboratory"})
        self.assertEqual(laboratory["status"], "satisfied")
        unknown = PG.observing_condition(1.9, {"acquisition_context": "misspelled_context"})
        self.assertEqual(unknown["status"], "evidence_missing")

    def test_white_standard_residual_budget_is_numeric_and_separate_from_axis_calibration(self):
        missing = PG.reference_standard(2.2, {})
        self.assertEqual(missing["status"], "evidence_missing")
        self.assertIn("structured_white_standard_correction", missing["missing_evidence"])
        supplied = PG.reference_standard(2.2, {
            "white_standard_correction": {
                "source": "synthetic_residual_correction", "standard": "Spectralon_test_standard",
                "applied_to_record": True, "residual_max_abs": 0.001, "residual_tolerance_abs": 0.002,
            },
        })
        self.assertEqual(supplied["status"], "satisfied")
        self.assertEqual(supplied["residual_to_tolerance_ratio"], 0.5)
        exceeded = PG.reference_standard(2.2, {
            "white_standard_correction": {
                "source": "synthetic_residual_correction", "standard": "Spectralon_test_standard",
                "applied_to_record": True, "residual_max_abs": 0.003, "residual_tolerance_abs": 0.002,
            },
        })
        self.assertEqual(exceeded["status"], "violated")
        self.assertFalse(exceeded["white_standard_residual_is_mineral_absorption"])
        self.assertEqual(PG.reference_standard(1.9, {})["status"], "not_applicable")

    def test_wavelength_axis_uses_independent_standard_residuals_and_valid_range(self):
        calibration = {
            "source": "synthetic_independent_standard_scans", "method": "reference_peak_centroid",
            "independent_standard_scan": True, "valid_range_um": [0.4, 2.5],
            "standards": [
                {"standard_record": "VISIBLE_STANDARD_SCAN", "independent_of_target": True,
                 "reference_um": 0.5, "measured_um": 0.5001, "uncertainty_um": 0.0001},
                {"standard_record": "KAOLINITE_STANDARD_SCAN", "independent_of_target": True,
                 "reference_um": 2.2086, "measured_um": 2.2087, "uncertainty_um": 0.0002},
            ],
        }
        for target in (0.9, 2.2):
            passed = PG.wavelength_axis(target, {"wavelength_calibration": calibration}, position_tolerance_um=0.001)
            self.assertEqual(passed["status"], "satisfied")
            self.assertAlmostEqual(passed["max_residual_with_uncertainty_um"], 0.0003)
            self.assertFalse(passed["circular_target_self_calibration_allowed"])
            self.assertFalse(passed["composition_shift_inferred"])
        failed = PG.wavelength_axis(2.2, {"wavelength_calibration": calibration}, position_tolerance_um=0.0001)
        self.assertEqual(failed["status"], "violated")
        self.assertEqual(failed["diagnostic_availability"], "not_testable_axis_calibration_residual")
        outside = PG.wavelength_axis(3.0, {"wavelength_calibration": calibration}, position_tolerance_um=0.001)
        self.assertEqual(outside["status"], "evidence_missing")
        self.assertIn("wavelength_calibration_target_coverage", outside["missing_evidence"])
        circular = dict(calibration, independent_standard_scan=False)
        unresolved = PG.wavelength_axis(2.2, {"wavelength_calibration": circular}, position_tolerance_um=0.001)
        self.assertEqual(unresolved["status"], "evidence_missing")
        self.assertIn("independent_standard_scan_declaration", unresolved["missing_evidence"])
        string_input = PG.wavelength_axis(2.2, {"wavelength_calibration": "synthetic_kaolinite_reference"})
        self.assertEqual(string_input["status"], "evidence_missing")

    def test_bandwidth_sampling_preserves_non_testability_without_universal_half_fwhm_veto(self):
        feature = {"feature_type": "band", "modifiers": ["shoulder"]}
        good = PG.bandwidth_sampling(feature, {"fwhm_um": 0.01, "spectral_sampling_um": 0.005, "snr": 100})
        self.assertEqual(good["status"], "satisfied")
        coarse = PG.bandwidth_sampling(feature, {"fwhm_um": 0.03, "spectral_sampling_um": 0.01, "snr": 100})
        self.assertEqual(coarse["status"], "evidence_missing")
        self.assertEqual(coarse["diagnostic_availability"], "not_testable_resolution_or_sampling")
        self.assertIn("Clark_25nm_subtle_detail_loss_regime_requires_target_specific_review", coarse["resolution_review_flags"])
        aviris_like = PG.bandwidth_sampling(feature, {"fwhm_um": 0.01, "spectral_sampling_um": 0.01, "snr": 100})
        self.assertEqual(aviris_like["status"], "satisfied")
        self.assertEqual(aviris_like["sampling_to_fwhm_ratio"], 1.0)
        self.assertFalse(aviris_like["half_fwhm_universal_veto_applied"])
        invalid = PG.bandwidth_sampling(feature, {"fwhm_um": -0.01, "spectral_sampling_um": 0.005, "snr": 100})
        self.assertEqual(invalid["status"], "evidence_missing")
        self.assertIn("positive_finite_fwhm_um", invalid["missing_evidence"])

    def test_2p3_and_restrahlen_guards_preserve_competing_mechanisms(self):
        cross = PG.cross_family_2p3(2.32, {})
        self.assertEqual(cross["status"], "evidence_missing")
        self.assertIn("organic_C_H", cross["competing_explanations"])
        self.assertFalse(cross["single_2.3um_band_proves_family"])
        peak = PG.restrahlen_scope(7.1, "peak", {})
        self.assertEqual(peak["status"], "evidence_missing")
        self.assertFalse(peak["absorption_trough_depth_applied"])
        self.assertEqual(PG.restrahlen_scope(7.1, "band", {})["status"], "evidence_missing")
        self.assertEqual(PG.restrahlen_scope(7.1, "feature_region", {})["diagnostic_availability"], "not_testable_MIR_optical_context")

    def test_raw_albedo_and_slope_veto_cannot_be_overridden_by_CR(self):
        record = {
            "record": "R1", "measurement": "AREF", "continuum_left_reflectance": 0.2,
            "continuum_right_reflectance": 0.3, "raw_continuum_slope_per_um": 0.5,
        }
        passed = PG.raw_continuum([record], {"min_reflectance": 0.1, "slope": "rising"})
        self.assertEqual(passed["status"], "satisfied")
        vetoed = PG.raw_continuum([record], {"min_reflectance": 0.1, "slope": "falling"})
        self.assertEqual(vetoed["status"], "violated")
        self.assertFalse(vetoed["CR_match_can_override_raw_veto"])
        rref = dict(record, measurement="RREF")
        unresolved = PG.raw_continuum([rref], {"min_reflectance": 0.1, "slope": "rising"})
        self.assertEqual(unresolved["status"], "evidence_missing")
        self.assertEqual(unresolved["records"][0]["diagnostic_availability"], "not_testable_raw_reflectance_scale")
        self.assertIn("AREF_or_declared_raw_level_scale_calibration", unresolved["missing_evidence"])
        calibrated = PG.raw_continuum([dict(rref, raw_level_scale_comparable=True)], {"min_reflectance": 0.1, "slope": "rising"})
        self.assertEqual(calibrated["status"], "satisfied")

    def water_context(self, curves, metadata=None):
        if metadata is None:
            metadata = {"acquisition_context": "laboratory"}
        feature = {
            "uid": "F001", "wavelength": 1.4, "feature_type": "band",
            "polarity": "present", "sentence_ids": ["S01"],
            "semantic": "1.4 and 1.9 micron water and hydroxyl bands",
        }
        sample = {
            "entry": "synthetic_water_direction",
            "sentences": [{"id": "S01", "text": "The 1.4 and 1.9 micron bands test water and hydroxyl."}],
            "features": [feature],
        }
        return CR.evaluate_clark_context(sample, feature, SS.build_packet(sample, feature), curves=curves, measurement_metadata=metadata)

    def test_qualified_1p4_with_1p9_non_detection_is_OH_only_not_missing_pair(self):
        x = [1.3 + index * 0.005 for index in range(141)]
        y = [1.0 - 0.1 * math.exp(-((value - 1.4) / 0.012) ** 2) - 0.0001 * math.exp(-((value - 1.9) / 0.012) ** 2) for value in x]
        context = self.water_context({"record": {"x": x, "y": y}})
        guard = next(guard for guard in context["guards"] if guard["rule_id"] == "water_hydroxyl_pair")
        self.assertEqual(guard["status"], "satisfied")
        self.assertTrue(guard["hydroxyl_only_candidate"])
        self.assertFalse(guard["molecular_water_supported"])
        self.assertIn("qualified_1.9_non_detection", guard["state"])
        self.assertFalse(guard["physical_absence_proven"])

    def test_missing_1p9_coverage_does_not_support_OH_only(self):
        x = [1.3 + index * 0.005 for index in range(61)]
        y = [1.0 - 0.1 * math.exp(-((value - 1.4) / 0.012) ** 2) for value in x]
        context = self.water_context({"record": {"x": x, "y": y}})
        guard = next(guard for guard in context["guards"] if guard["rule_id"] == "water_hydroxyl_pair")
        self.assertEqual(guard["status"], "evidence_missing")
        self.assertFalse(guard["hydroxyl_only_candidate"])

    def test_unknown_acquisition_context_does_not_release_water_pair(self):
        x = [1.3 + index * 0.005 for index in range(141)]
        y = [1.0 - 0.1 * math.exp(-((value - 1.4) / 0.012) ** 2) - 0.08 * math.exp(-((value - 1.9) / 0.012) ** 2) for value in x]
        context = self.water_context({"record": {"x": x, "y": y}}, {})
        guard = next(guard for guard in context["guards"] if guard["rule_id"] == "water_hydroxyl_pair")
        self.assertEqual(guard["status"], "evidence_missing")
        self.assertFalse(guard["molecular_water_supported"])
        self.assertFalse(guard["pair_records_used_for_interpretation"])

    def test_earth_atmosphere_pair_is_not_applicable_without_correction(self):
        x = [1.3 + index * 0.005 for index in range(141)]
        y = [1.0 - 0.1 * math.exp(-((value - 1.4) / 0.012) ** 2) - 0.08 * math.exp(-((value - 1.9) / 0.012) ** 2) for value in x]
        context = self.water_context({"record": {"x": x, "y": y}}, {"acquisition_context": "earth_atmosphere_remote"})
        guard = next(guard for guard in context["guards"] if guard["rule_id"] == "water_hydroxyl_pair")
        self.assertEqual(guard["status"], "not_applicable")
        self.assertIn("alternative_diagnostic", guard["state"])
        self.assertFalse(guard["physical_absence_proven"])

    def test_registry_and_ratio_domains_are_corrected(self):
        registry = CR.load_registry()
        self.assertEqual(len(registry["rules"]), 16)
        measurement = next(rule for rule in registry["rules"] if rule["id"] == "measurement_preconditions")
        self.assertEqual(measurement["source"], "Clark 1999 §1.3")
        ratio = next(rule for rule in registry["rules"] if rule["id"] == "ratio_artifact_control")
        self.assertIn("not scalar band-depth ratios", ratio["source"])


if __name__ == "__main__":
    unittest.main()
