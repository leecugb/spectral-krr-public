#!/usr/bin/env python3
"""Offline tests for controlled white-mica/chlorite model auditing."""
import csv
import dataclasses
import hashlib
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import spectral_model_audit as SMA
from spectral_modeling import structural_formula as SF
from spectral_modeling.pipelines import AuditContext, model_result
from spectral_modeling.records import (RecordResolver, apply_chemistry_contract,
                                       chemistry_from_record, load_manifest)
from spectral_modeling.validation import (bootstrap_ci, evaluate_model, fit_ols,
                                          leave_groups_out_evaluation,
                                          single_band_inverse_identifiability)


@dataclasses.dataclass
class Record:
    name: str
    sensor: str = "NIC4"
    quality: str = "aa"
    mtype: str = "RREF"
    sample_id: str = "sample"
    instrument: str = "nicolet"
    grain: str = "coarse"
    wrange: str = "tir"


class ValidationRegression(unittest.TestCase):
    def test_exact_fit_and_deterministic_bootstrap(self):
        x = np.linspace(0, 1, 8)
        X = np.column_stack([np.ones(len(x)), x])
        y = 1.0 + 2.0 * x
        fit = fit_ols(X, y)
        self.assertEqual(fit["state"], "identified")
        np.testing.assert_allclose(fit["coefficients"], [1.0, 2.0], atol=1e-10)
        result = evaluate_model(X, y, bootstrap_reps=100, seed=42)
        self.assertAlmostEqual(result["loo"]["rmse"], 0.0, places=10)
        first = bootstrap_ci(X, y, reps=100, seed=42)
        second = bootstrap_ci(X, y, reps=100, seed=42)
        self.assertEqual(first, second)

    def test_rank_deficiency_is_not_a_model(self):
        x = np.arange(6.0)
        X = np.column_stack([x, x])
        fit = fit_ols(X, x)
        self.assertEqual(fit["state"], "not_identifiable")
        self.assertIsNone(fit["coefficients"])
        boot = bootstrap_ci(X, x, reps=20)
        self.assertEqual(boot["state"], "not_identifiable")
        self.assertEqual(boot["accepted"], 0)

    def test_underdetermined_group_fold_fails_closed(self):
        X = np.eye(4, 3)
        y = np.arange(4.0)
        result = leave_groups_out_evaluation(X, y, ["a", "a", "b", "b"])
        self.assertEqual(result["state"], "not_identifiable")
        self.assertIsNone(result["rmse"])
        self.assertTrue(all(row["state"] == "not_identifiable" for row in result["folds"]))

    def test_single_band_closure_inverse_requires_an_independent_constraint(self):
        result = single_band_inverse_identifiability(3, 1)
        self.assertEqual(result["state"], "not_uniquely_identifiable")
        self.assertEqual(result["residual_degrees_of_freedom"], 1)
        self.assertEqual(result["required_independent_constraints"], 1)


class RecordRegression(unittest.TestCase):
    def test_gds4_exact_record_and_quality_disambiguation(self):
        wrong = Record("Anhydrite_GDS42_lt250um")
        right = Record("Illite_GDS4_Marblehead")
        duplicate = Record("Illite_GDS4_Marblehead", quality="a")
        lib = SimpleNamespace(records=[wrong, duplicate, right])
        resolver = RecordResolver({"usgs": SimpleNamespace(lib=lib)})
        selected = resolver.resolve({"library": "usgs", "record_name": right.name,
                                     "sensor": "NIC4", "quality": "aa"})
        self.assertIs(selected, right)
        with self.assertRaises(ValueError):
            resolver.resolve({"library": "usgs", "record_name": right.name, "sensor": "NIC4"})

    def test_record_nested_chemistry_source_is_forwarded(self):
        context = AuditContext.__new__(AuditContext)
        context.resolver = object()
        record_spec = {"library": "usgs", "sample": "x",
                       "chemistry": {"source_record": {"ref": "chemistry_record"}}}
        with mock.patch(
            "spectral_modeling.pipelines.chemistry_from_record",
            return_value={"apfu": {"Si": 1.0}, "oxides": {}},
        ) as call:
            context.chemistry(record_spec)
        self.assertEqual(call.call_args.args[2], record_spec["chemistry"])

    def test_required_chemistry_and_declared_total_iron(self):
        chemistry = {"oxides": {"SiO2": 45.0, "Al2O3": 35.0, "Fe2O3": 2.0}}
        spec = {"sample": "x", "required_oxides": ["SiO2", "Al2O3"],
                "iron_reporting": "Fe2O3_total"}
        oxides, contract = apply_chemistry_contract(chemistry, spec)
        self.assertEqual(oxides["FeO"], 0.0)
        self.assertEqual(contract["explicit_zero_fill"], ["FeO"])
        with self.assertRaises(ValueError):
            apply_chemistry_contract({"oxides": {"Al2O3": 35.0, "Fe2O3": 2.0}}, spec)
        with self.assertRaises(ValueError):
            apply_chemistry_contract({"oxides": {"SiO2": 45.0, "Al2O3": 35.0}},
                                     {**spec, "iron_reporting": "any_total_iron"})

    def test_relab_phase_selection_does_not_default_to_first_row(self):
        record = SimpleNamespace(spec_id="c1", specimen_id="S", name="sample",
                                 material_type="Mineral", mineral_type="",
                                 mineral_subtype="", rock_type="", instrument="RELAB",
                                 geometry="Bidirectional", subdir="bdr3", group="mica",
                                 range_um=(0.35, 2.6))
        rows = [{"phase": "Muscovite", "oxides": {"SiO2": 45.0}},
                {"phase": "Quartz", "oxides": {"SiO2": 99.0}}]
        lib = SimpleNamespace(get=lambda value: record, chemistry_rows=lambda value: rows)
        adapter = SimpleNamespace(lib=lib, library="relab", root=Path("/tmp"),
                                  source_files=lambda value: [])
        resolver = RecordResolver({"relab": adapter})
        record_spec = {"library": "relab", "spec_id": "c1", "sample": "x"}
        with self.assertRaises(ValueError):
            chemistry_from_record(resolver, record_spec)
        selected = chemistry_from_record(resolver, record_spec, {"phase": "Muscovite"})
        self.assertEqual(selected["oxides"]["SiO2"], 45.0)
        self.assertEqual(len(selected["rows"]), 2)


class StructuralFormulaRegression(unittest.TestCase):
    GDS108 = {"SiO2": 44.00, "TiO2": 0.13, "Al2O3": 35.00, "Fe2O3": 2.20,
              "FeO": 0.26, "MnO": 0.07, "MgO": 0.57, "CaO": 0.22,
              "Na2O": 0.72, "K2O": 9.60, "P2O5": 0.01, "F": 0.29,
              "CO2": 0.01, "H2O+": 5.60, "H2O-": 2.00, "Total": 100.68}

    def test_gds108_and_oh_deficit(self):
        result = SF.mica_formula(self.GDS108, "split", f_wt=0.29, h2o_wt=5.60)
        self.assertAlmostEqual(result["f"], 4.11184, delta=1e-4)
        self.assertAlmostEqual(result["AlVI"], 1.8340, delta=5e-4)
        self.assertAlmostEqual(result["OH"], 1.9372, delta=5e-4)
        self.assertTrue(all(result["qc"].values()))
        deficit = SF.mica_formula({"SiO2": 46.0, "Al2O3": 33.5, "K2O": 10.5,
                                   "FeO": 2.3, "MgO": 0.5, "H2O+": 4.0},
                                  "fe2", h2o_wt=2.6)
        self.assertEqual(deficit["OH_src"], "measured(deficit)")
        self.assertNotEqual(round(deficit["bal"], 2), 0.0)

    def test_valence_modes_and_chlorite_charge_basis(self):
        chem = {"SiO2": 46.0, "Al2O3": 33.0, "K2O": 10.0, "Fe2O3": 3.0, "FeO": 1.0}
        split = SF.mica_formula(chem, "split")
        fe2 = SF.mica_formula(chem, "fe2")
        self.assertAlmostEqual(split["Fe3"] + split["Fe2"], fe2["Fe2"], places=6)
        chl = SF.chlorite_formula({"SiO2": 30.0, "Al2O3": 18.0, "Fe2O3": 3.0,
                                   "FeO": 8.0, "MgO": 32.0, "MnO": 0.2}, "split")
        self.assertAlmostEqual(chl["xAl"] + chl["xFe"] + chl["xMg"], 1.0)
        self.assertGreater(chl["f"], 0)

    def test_qc_guards_and_sr_ba_rendering(self):
        high_si = SF.mica_formula({"SiO2": 80.0, "Al2O3": 5.0, "K2O": 10.0,
                                   "MgO": 1.0}, "fe2")
        self.assertFalse(high_si["qc"]["tet_ok"])
        with_sr = SF.mica_formula({**self.GDS108, "SrO": 0.2, "BaO": 0.1},
                                  "split", f_wt=0.29, h2o_wt=5.60)
        self.assertIn("Sr", with_sr["formula"])
        self.assertIn("Ba", with_sr["formula"])
        for callback, value in (
            (lambda: SF.mica_formula({}, "split"), "empty"),
            (lambda: SF.mica_formula({"SiO2": -1.0}, "split"), "negative"),
            (lambda: SF.chlorite_formula({"SiO2": 0.0}, "fe2"), "zero"),
            (lambda: SF.mica_cations5({"SiO2": 0.0}), "zero"),
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                callback()

    def test_upstream_source_hash_is_recorded(self):
        self.assertEqual(SF.UPSTREAM_SHA256,
                         "66e097e5dc9d7f044931208182acaa6d2e8fa5dfbea1eefd8a3281f4f358737f")


class ManifestAndOutputRegression(unittest.TestCase):
    def test_manifest_counts_refs_and_portability(self):
        path = ROOT / "config" / "spectral_model_records.json"
        manifest = load_manifest(path)
        self.assertEqual(len(manifest["record_library"]), 33)
        self.assertEqual({name: len(value["records"]) for name, value in manifest["datasets"].items()},
                         {"white_cross_n12": 12, "white_structure_n14": 14,
                          "chlorite_cross_n12": 12, "chlorite_chl13": 13})
        text = path.read_text(encoding="utf-8")
        self.assertNotIn("/media/", text)
        self.assertNotIn("D:/", text)
        for relative in manifest["canonical_tables"].values():
            self.assertTrue((ROOT / relative).is_file())
        for name, expected in manifest["canonical_table_hashes"].items():
            actual = hashlib.sha256((ROOT / manifest["canonical_tables"][name]).read_bytes()).hexdigest()
            self.assertEqual(actual, expected)

    def test_model_output_retains_specimen_and_library_boundaries(self):
        rows = [{"sample": "a", "library": "usgs", "specimen_key": "same", "position_nm": 1.0},
                {"sample": "b", "library": "eco", "specimen_key": "same", "position_nm": 2.0},
                {"sample": "c", "library": "relab", "specimen_key": "other", "position_nm": 3.0},
                {"sample": "d", "library": "usgs", "specimen_key": "fourth", "position_nm": 4.0}]
        result = model_result("candidate", [[1.0], [1.0], [1.0], [1.0]], rows,
                              bootstrap_reps=10, group_by_library=True)
        self.assertIn("leave_specimen_out", result["evaluation"])
        self.assertIn("leave_library_out", result["evaluation"])
        self.assertEqual(result["scientific_status"], "candidate_not_promoted")
        self.assertFalse(result["writeback_eligible"])

    def test_archive_and_live_rebuild_remain_separate(self):
        dataset = {"models": {"m": {"evaluation": {
            "fit": {"coefficients": [2.0], "r2": 0.8}, "loo": {"rmse": 0.1},
        }}}, "archived_models": {"m": {
            "coefficients_legacy": [1.9], "R2": 0.79, "LOO_nm": 0.2,
        }}}
        comparison = SMA.archived_comparisons({"dataset": dataset})["m"]
        self.assertEqual(comparison["archived_coefficients"], [1.9])
        self.assertEqual(comparison["rebuilt_coefficients"], [2.0])
        self.assertAlmostEqual(comparison["max_abs_coefficient_difference"], 0.1)
        self.assertEqual(comparison["archived_LOO_nm"], 0.2)

    def test_existing_output_is_rejected_before_reading_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "existing"
            out.mkdir()
            with self.assertRaises(FileExistsError):
                SMA.run(out, ROOT / "missing.json",
                        {"usgs": tmp, "eco": tmp, "relab": tmp})


if __name__ == "__main__":
    unittest.main()
