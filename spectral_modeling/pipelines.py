"""Auditable white-mica and chlorite calibration pipelines.

All models are candidates.  Original archives, corrected variants and the newer
chl13 models remain distinct; a lower validation error never promotes a model.
"""
import csv
import math
from pathlib import Path

import numpy as np
from scipy.optimize import nnls

import spectral_skill_integration as S
from . import structural_formula as SF
from .records import (RecordResolver, apply_chemistry_contract,
                      chemistry_from_record, load_manifest, source_evidence)
from .validation import (evaluate_model, leave_groups_out_evaluation,
                         single_band_inverse_identifiability)

WHITE_E = np.array([[1, 1, 1], [0, 1, 0], [0, 0, 1],
                    [3, 1, 1], [3, 4, 4]], float)
CHL_E = np.array([[3, 3, 2], [2, 2, 4], [0, 5, 0], [5, 0, 4]], float)


def white_unmix(cations):
    value, _ = nnls(np.vstack([WHITE_E, np.ones(3) * 1e4]),
                    np.append(cations, 1e4))
    return value


def chlorite_unmix(cations):
    value, _ = nnls(CHL_E, np.asarray(cations, dtype=float))
    if value.sum() <= 0:
        raise ValueError("chlorite NNLS produced an empty endmember solution")
    return value / value.sum()


def read_csv_rows(path):
    with Path(path).open(encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


class AuditContext:
    def __init__(self, manifest_path, roots, adapters=None):
        self.manifest_path = Path(manifest_path)
        self.manifest = load_manifest(manifest_path)
        self.adapters = adapters or {
            key: S.LibraryAdapter(key, roots[key]) for key in S.LIBRARIES
        }
        self.resolver = RecordResolver(self.adapters, self.manifest.get("record_library"))

    def measure(self, record_spec, protocol_name=None):
        protocol_name = protocol_name or record_spec["protocol"]
        raw_protocol = self.manifest["protocols"][protocol_name]
        protocol = S.validate_protocol(raw_protocol["window"], raw_protocol["valid"],
                                       raw_protocol["continuum"])
        records = self.resolver.resolve_many(record_spec)
        observations = []
        for record in records:
            adapter = self.adapters[record_spec["library"]]
            spectrum = adapter.lib.load(record)
            feature = spectrum.absorption_feature(
                *protocol["window_um"], valid=tuple(protocol["valid_um"]),
                continuum=protocol["continuum"],
            )
            row = {
                "center_nm": S.finite(feature.center) * 1000
                if S.finite(feature.center) is not None else None,
                "discrete_nm": S.finite(feature.discrete) * 1000
                if S.finite(feature.discrete) is not None else None,
                "correction_nm": S.finite(feature.correction) * 1000
                if S.finite(feature.correction) is not None else None,
                "sampling_nm": S.finite(feature.sampling) * 1000
                if S.finite(feature.sampling) is not None else None,
                "depth": S.finite(feature.depth), "n_points": feature.n_points,
                "vertex_used": feature.vertex_used, "reliable": feature.reliable,
                "edge_pinned": feature.edge_pinned,
                "source": source_evidence(adapter, record),
            }
            if row["center_nm"] is None or not row["reliable"] or row["edge_pinned"]:
                raise ValueError("model observation failed QC: %s/%s" %
                                 (record_spec["sample"], record_spec["library"]))
            observations.append(row)
        centers = [row["center_nm"] for row in observations]
        depths = [row["depth"] for row in observations]
        return {
            "position_nm": centers[0] if len(centers) == 1 else float(np.mean(centers)),
            "depth": depths[0] if len(depths) == 1 else float(np.mean(depths)),
            "aggregation": record_spec.get("selection", "single_explicit_record"),
            "protocol_name": protocol_name, "protocol": protocol,
            "observations": observations,
        }

    def chemistry(self, record_spec, override=None):
        override = override or record_spec.get("chemistry")
        chemistry = chemistry_from_record(self.resolver, record_spec, override)
        if chemistry.get("apfu") is not None:
            return chemistry, {}, {
                "basis": "probe_apfu", "iron_reporting": "not_applicable_apfu",
                "explicit_zero_fill": [], "required_oxides": [],
            }
        oxides, contract = apply_chemistry_contract(chemistry, record_spec)
        return chemistry, oxides, contract

    def canonical_rows(self, name):
        relative = self.manifest["canonical_tables"][name]
        return read_csv_rows(self.manifest_path.parent.parent / relative)


def model_result(model_id, X, rows, target="position_nm", seed=42,
                 bootstrap_reps=5000, group_by_library=True):
    X = np.asarray(X, dtype=float)
    y = np.asarray([row[target] for row in rows], dtype=float)
    groups = [row["library"] for row in rows] if group_by_library else None
    specimens = [row["specimen_key"] for row in rows]
    evaluation = evaluate_model(X, y, groups=None,
                                bootstrap_reps=bootstrap_reps, seed=seed)
    evaluation["leave_specimen_out"] = leave_groups_out_evaluation(X, y, specimens)
    if groups is not None:
        evaluation["leave_library_out"] = leave_groups_out_evaluation(X, y, groups)
    return {
        "model_id": model_id,
        "training_samples": [row["sample"] for row in rows],
        "specimen_keys": [row["specimen_key"] for row in rows],
        "target": target,
        "evaluation": evaluation,
        "scientific_status": "candidate_not_promoted",
        "H_state": "not_independently_evaluated",
        "writeback_eligible": False,
        "main_library_modified": False,
    }


def white_cross(context):
    dataset = context.manifest["datasets"]["white_cross_n12"]
    rows = []
    for spec in dataset["records"]:
        measured = context.measure(spec)
        chemistry, oxides, contract = context.chemistry(spec)
        fractions = white_unmix(np.asarray(SF.mica_cations5(oxides))) * 100
        rows.append({
            "sample": spec["sample"], "library": spec["library"],
            "specimen_key": spec["specimen_key"], "position_nm": measured["position_nm"],
            "Musc_percent": fractions[0], "Cel_percent": fractions[1],
            "FeCel_percent": fractions[2], "measurement": measured,
            "chemistry": chemistry, "chemistry_contract": contract,
            "role": spec["role"],
        })
    X3 = [[row["Cel_percent"], row["FeCel_percent"], 1.0] for row in rows]
    X1 = [[row["FeCel_percent"], 1.0] for row in rows]
    return {
        "dataset": "white_cross_n12", "rows": rows,
        "models": {
            "shared_3EM_n12": model_result("white_cross_3EM_n12", X3, rows,
                                            seed=42, bootstrap_reps=5000),
            "univariate_FeCel_n12": model_result("white_cross_FeCel_n12", X1, rows,
                                                  seed=42, bootstrap_reps=5000),
        },
        "scope": dataset["scope"],
        "archived_models": dataset.get("archived_models") or {},
        "inverse_identifiability": single_band_inverse_identifiability(),
        "writeback_eligible": False, "main_library_modified": False,
    }


def mica_proportions(formula):
    fe = formula["Fe3"] + formula["Fe2"]
    total = formula["AlVI"] + fe + formula["Mg"]
    if total <= 0:
        raise ValueError("white-mica closed-set denominator must be positive")
    return {"xAl": formula["AlVI"] / total, "xFe": fe / total,
            "xMg": formula["Mg"] / total, "xAltet": formula["AlIV"] / 4.0}


def white_structure(context):
    dataset = context.manifest["datasets"]["white_structure_n14"]
    canonical = {row["sample"]: row for row in context.canonical_rows("mica14")}
    rows = []
    for spec in dataset["records"]:
        measured = context.measure(spec)
        chemistry, oxides, contract = context.chemistry(spec)
        water = oxides.get("H2O+") if oxides.get("H2O+") is not None else oxides.get("H2O")
        default_formula = SF.mica_formula(
            oxides, spec["fe_mode"], f_wt=oxides.get("F"),
            cl_wt=oxides.get("Cl"), h2o_wt=water,
        )
        archived_formula = default_formula
        addition = spec.get("other_loi_water_addition")
        if addition is not None:
            archived_formula = SF.mica_formula(
                oxides, spec["fe_mode"], f_wt=oxides.get("F"),
                cl_wt=oxides.get("Cl"), h2o_wt=(water or 0.0) + addition,
            )
        formula = archived_formula
        row = {
            "sample": spec["sample"], "library": spec["library"],
            "specimen_key": spec["specimen_key"], "position_nm": measured["position_nm"],
            "role": spec["role"], "formula": formula,
            "default_no_LOI_addition_formula": default_formula,
            "measurement": measured, "chemistry": chemistry,
            "chemistry_contract": contract,
        }
        row.update(mica_proportions(formula))
        old = canonical[spec["sample"]]
        row["canonical_comparison"] = {
            "position_difference_nm": row["position_nm"] - float(old["pos2200"]),
            "max_formula_abs_difference": max(
                abs(float(old[key]) - formula[key]) for key in
                ("Si", "AlIV", "AlVI", "Fe3", "Fe2", "Mg", "K", "OH", "F", "f")
            ),
            "OH_src_matches": old["OH_src"] == formula["OH_src"],
        }
        rows.append(row)
    core = [row for row in rows if row["role"] == "train"]
    blind = [row for row in rows if row["role"] == "blind_illite"]
    designs = {
        "P3": [[row["xAl"], row["xFe"], row["xMg"]] for row in core],
        "F4ni": [[row["xAl"], row["xFe"], row["xMg"], row["xAltet"]] for row in core],
        "T1": [[1.0, row["xFe"], row["xMg"], row["xAltet"]] for row in core],
        "FULL_rank_deficient_control": [[1.0, row["xAl"], row["xFe"], row["xMg"], row["xAltet"]]
                                        for row in core],
    }
    models = {name: model_result("white_structure_" + name, design, core,
                                 seed=20260812, bootstrap_reps=5000)
              for name, design in designs.items()}
    blind_predictions = {}
    for name in ("P3", "T1"):
        fit = models[name]["evaluation"]["fit"]
        beta = np.asarray(fit["coefficients"])
        entries = []
        for row in blind:
            vector = ([row["xAl"], row["xFe"], row["xMg"]] if name == "P3" else
                      [1.0, row["xFe"], row["xMg"], row["xAltet"]])
            predicted = float(np.asarray(vector) @ beta)
            entries.append({"sample": row["sample"], "measured_nm": row["position_nm"],
                            "predicted_nm": predicted,
                            "residual_nm": row["position_nm"] - predicted})
        blind_predictions[name] = entries
    water = []
    for row in rows:
        archived = row["formula"]
        default = row["default_no_LOI_addition_formula"]
        if archived is default:
            continue
        water.append({
            "sample": row["sample"],
            "archived": {key: archived[key] for key in ("OH", "OH_src", "nH2O", "bal", "fw")},
            "without_LOI_addition": {key: default[key] for key in ("OH", "OH_src", "nH2O", "bal", "fw")},
            "model_proportions_changed": any(
                row[key] != mica_proportions(default)[key] for key in ("xAl", "xFe", "xMg", "xAltet")
            ),
        })
    return {
        "dataset": "white_structure_n14", "rows": rows, "models": models,
        "blind_illite_predictions": blind_predictions,
        "water_sensitivity": water,
        "canonical_max_position_difference_nm": max(
            abs(row["canonical_comparison"]["position_difference_nm"]) for row in rows
        ),
        "canonical_max_formula_difference": max(
            row["canonical_comparison"]["max_formula_abs_difference"] for row in rows
        ),
        "scope": dataset["scope"], "archived_models": dataset.get("archived_models") or {},
        "inverse_identifiability": single_band_inverse_identifiability(),
        "writeback_eligible": False, "main_library_modified": False,
    }


def chlorite_cross(context):
    dataset = context.manifest["datasets"]["chlorite_cross_n12"]
    rows = []
    corrected_rows = []
    corrections = []
    for spec in dataset["records"]:
        measured = context.measure(spec)
        chemistry, oxides, contract = context.chemistry(spec)
        apfu = chemistry.get("apfu")
        fractions = (chlorite_unmix([apfu["Si"], apfu["Al"], apfu.get("Fe", 0.0),
                                    apfu.get("Mg", 0.0)]) * 100 if apfu is not None else
                     chlorite_unmix(SF.chlorite_cations4(oxides)) * 100)
        row = {
            "sample": spec["sample"], "library": spec["library"],
            "specimen_key": spec["specimen_key"], "position_nm": measured["position_nm"],
            "Clin_percent": fractions[0], "Daph_percent": fractions[1],
            "Ames_percent": fractions[2], "measurement": measured,
            "chemistry": chemistry, "chemistry_contract": contract,
        }
        rows.append(row)
        if spec.get("drop_in_corrected_unique"):
            continue
        corrected = dict(row)
        if spec.get("corrected_chemistry"):
            fixed_chemistry, fixed_oxides, fixed_contract = context.chemistry(
                spec, spec["corrected_chemistry"]
            )
            fixed = chlorite_unmix(SF.chlorite_cations4(fixed_oxides)) * 100
            corrected.update(
                Clin_percent=fixed[0], Daph_percent=fixed[1], Ames_percent=fixed[2],
                chemistry=fixed_chemistry, chemistry_contract=fixed_contract,
            )
            corrections.append({
                "sample": spec["sample"], "specimen_key": spec["specimen_key"],
                "original_oxides": oxides, "corrected_oxides": fixed_oxides,
                "original_fractions": [row["Clin_percent"], row["Daph_percent"], row["Ames_percent"]],
                "corrected_fractions": fixed.tolist(),
            })
        corrected_rows.append(corrected)
    def design(values):
        return [[row["Daph_percent"], row["Ames_percent"], 1.0] for row in values]
    return {
        "dataset": "chlorite_cross_n12", "rows": rows,
        "models": {
            "archived_3EM_n12": model_result("chlorite_cross_archived_n12", design(rows), rows,
                                              seed=42, bootstrap_reps=10000),
            "corrected_unique_n11_candidate": model_result(
                "chlorite_cross_corrected_unique_n11_candidate", design(corrected_rows),
                corrected_rows, seed=42, bootstrap_reps=10000,
            ),
        },
        "corrected_rows": corrected_rows, "chemistry_corrections": corrections,
        "scope": dataset["scope"], "archived_models": dataset.get("archived_models") or {},
        "inverse_identifiability": single_band_inverse_identifiability(),
        "writeback_eligible": False, "main_library_modified": False,
    }


def chlorite_chl13(context):
    dataset = context.manifest["datasets"]["chlorite_chl13"]
    canonical = {row["sid"]: row for row in context.canonical_rows("chl13_features")}
    rows = []
    for spec in dataset["records"]:
        first = context.measure(spec, "chlorite2250_cr")
        second = context.measure(spec, "chlorite2350_cr")
        chemistry, oxides, contract = context.chemistry(spec)
        apfu = chemistry.get("apfu")
        formula = (SF.chlorite_from_apfu(apfu) if apfu is not None else
                   SF.chlorite_formula(oxides, spec["fe_mode"]))
        row = {
            "sample": spec["sample"], "library": spec["library"],
            "specimen_key": spec["specimen_key"],
            "position_nm": first["position_nm"], "position2250_nm": first["position_nm"],
            "position2350_nm": second["position_nm"],
            "depth2250": first["depth"], "depth2350": second["depth"],
            "xAl": formula["xAl"], "xFe": formula["xFe"], "xMg": formula["xMg"],
            "xAltet": formula["xAltet"], "formula": formula,
            "measurement2250": first, "measurement2350": second,
            "chemistry": chemistry, "chemistry_contract": contract,
        }
        old = canonical[spec["sample"]]
        row["canonical_comparison"] = {
            "position2250_difference_nm": first["position_nm"] - float(old["pos2250"]),
            "position2350_difference_nm": second["position_nm"] - float(old["pos2350"]),
            "max_composition_difference": max(
                abs(row[key] - float(old[key])) for key in ("xAl", "xFe", "xMg", "xAltet")
            ),
        }
        rows.append(row)
    X = [[row["xAl"], row["xFe"], row["xMg"]] for row in rows]
    models = {
        "M1_pos2250": model_result("chl13_M1_pos2250", X, rows, target="position2250_nm",
                                   seed=20260814, bootstrap_reps=5000),
        "M2_pos2350": model_result("chl13_M2_pos2350", X, rows, target="position2350_nm",
                                   seed=20260814, bootstrap_reps=5000),
    }
    p1 = np.asarray([row["position2250_nm"] for row in rows])
    p2 = np.asarray([row["position2350_nm"] for row in rows])
    return {
        "dataset": "chlorite_chl13", "rows": rows, "models": models,
        "dual_band": {
            "position_pearson_r": float(np.corrcoef(p1, p2)[0, 1]),
            "second_band_does_not_automatically_resolve_Fe_Mg": True,
            "M2_role": "cross-instrument review anchor, not an automatic extra compositional equation",
        },
        "canonical_max_position_difference_nm": max(
            max(abs(row["canonical_comparison"]["position2250_difference_nm"]),
                abs(row["canonical_comparison"]["position2350_difference_nm"])) for row in rows
        ),
        "canonical_max_composition_difference": max(
            row["canonical_comparison"]["max_composition_difference"] for row in rows
        ),
        "application_boundary": dataset["scope"],
        "archived_models": dataset.get("archived_models") or {},
        "inverse_identifiability": single_band_inverse_identifiability(),
        "writeback_eligible": False, "main_library_modified": False,
    }


def run_pipelines(context):
    return {
        "white_cross": white_cross(context),
        "white_structure": white_structure(context),
        "chlorite_cross": chlorite_cross(context),
        "chlorite_chl13": chlorite_chl13(context),
    }
