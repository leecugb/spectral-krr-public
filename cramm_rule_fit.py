#!/usr/bin/env python3
"""Independent, single-spectrum CRAMM rule-fit observation evaluator.

This is a clean implementation of the algorithm structure documented by the
provided CRAMM backup. It evaluates rules as candidates only. It does not execute
third-party code, reproduce an EMIT scene, or claim classification accuracy.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "skills" / "spectral-features"))
import analyze as A

SCHEMA = "cramm-rule-fit-observation/1.0"


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_bundle(data_dir):
    data_dir = Path(data_dir)
    rf_path = data_dir / "rf.json"
    npz_path = data_dir / "rf77_splib07_1nm.npz"
    rules = json.loads(rf_path.read_text(encoding="utf-8"))["rf"]
    data = np.load(npz_path, allow_pickle=False)
    return {
        "rules": rules,
        "grid": np.asarray(data["grid"], dtype="float64"),
        "labels": [str(value) for value in data["label"]],
        "rule_names": [str(value) for value in data["rule"]],
        "spectra": np.asarray(data["spectra"], dtype="float64"),
        "rf_path": rf_path,
        "npz_path": npz_path,
    }


def resample_gaussian(bands, data, w, bp):
    """Resample positive reference samples with the documented Gaussian kernel."""
    bands = np.asarray(bands, dtype="float64")
    data = np.asarray(data, dtype="float64")
    w = np.asarray(w, dtype="float64")
    bp = np.asarray(bp, dtype="float64")
    halfs = bp / 2
    sigmas = (halfs**2 / np.log(2)) ** 0.5
    output = np.empty(len(w), dtype="float64")
    for index, center in enumerate(w):
        half = halfs[index]
        mask = (bands < center + half) & (bands > center - half)
        values = data[mask]
        if not len(values):
            output[index] = np.nan
            continue
        weights = np.exp(-((bands[mask] - center) ** 2) / sigmas[index] ** 2)
        positive = values > 0
        values = values[positive]
        weights = weights[positive]
        output[index] = (values * weights).sum() / weights.sum() if len(values) else np.nan
    return output


def _continuum_list(value):
    if value is None:
        return [None] * 8
    return [
        value.get("left_min"), value.get("left_max"), value.get("mean_min"), value.get("mean_max"),
        value.get("right_min"), value.get("right_max"), value.get("ratio_min"), value.get("ratio_max"),
    ]


def precompute_feature(reference, wl, endpoints):
    wl = np.asarray(wl, dtype="float64")
    reference = np.asarray(reference, dtype="float64")
    mask = (wl >= endpoints[0]) & (wl <= endpoints[3]) & np.isfinite(reference)
    left = (wl >= endpoints[0]) & (wl <= endpoints[1])
    right = (wl >= endpoints[2]) & (wl <= endpoints[3])
    if not mask.any() or not left.any() or not right.any():
        return None
    x_av = np.array([wl[left].mean(), wl[right].mean()])
    if x_av[1] == x_av[0]:
        return None
    left_values = reference[left]
    right_values = reference[right]
    left_mean = left_values[np.isfinite(left_values)]
    right_mean = right_values[np.isfinite(right_values)]
    if not left_mean.size or not right_mean.size:
        return None
    y_av = np.array([left_mean.mean(), right_mean.mean()])
    continuum_values = A.upper_continuum(wl[mask], reference[mask])
    con_ = np.array([value / continuum for value, continuum in zip(reference[mask], continuum_values)])
    n = len(con_)
    scc = np.dot(con_, con_)
    sc = con_.sum()
    det = scc * n - sc * sc
    if det == 0:
        return None
    b = np.empty((2, n), dtype="float64")
    b[0, :] = (n * con_ - sc) / det
    b[1, :] = (scc - sc * con_) / det
    depth_factor = 1 - con_.min() if con_.mean() < 1 else con_.max() - 1
    return {
        "mask": mask, "left": left, "right": right, "x_av": x_av,
        "con_": con_, "B": b, "depth_factor": depth_factor,
    }


def fit_r2_depth(con, con_, b, depth_factor):
    con = np.asarray(con, dtype="float64")
    k0 = b[0] @ con
    k1 = b[1] @ con
    if not np.isfinite(k0) or not np.isfinite(k1) or k0 <= 0:
        return np.nan, np.nan, np.nan, np.nan, np.nan, np.nan, np.nan
    fitted = k0 * con_ + k1
    residual = con - fitted
    mean = con.mean()
    ss_tot = np.square(con - mean).sum()
    if ss_tot == 0:
        return np.nan, np.nan, np.nan, np.nan, np.nan, np.nan, np.nan
    r2 = np.square(fitted - mean).sum() / ss_tot
    depth = depth_factor * k0
    residual_max_abs = float(np.max(np.abs(residual)))
    residual_rms = float(np.sqrt(np.mean(np.square(residual))))
    residual_dof = max(int(con.size - 2), 0)
    return r2, depth, k0, k1, residual_max_abs, residual_rms, residual_dof


def evaluate_feature(spectrum, reference, wl, feature):
    pre = precompute_feature(reference, wl, feature["continuum_endpoints"])
    if pre is None:
        return {"accepted": False, "reason": "invalid_or_singular_continuum"}
    y_av = np.array([spectrum[pre["left"]].mean(), spectrum[pre["right"]].mean()])
    constraints = _continuum_list(feature.get("continuum_constraints"))
    valid = np.ones(1, dtype=bool)[0]
    if constraints[0] is not None:
        valid &= y_av[0] >= constraints[0]
    if constraints[1] is not None:
        valid &= y_av[0] <= constraints[1]
    if constraints[2] is not None:
        valid &= y_av.mean() >= constraints[2]
    if constraints[3] is not None:
        valid &= y_av.mean() <= constraints[3]
    if constraints[4] is not None:
        valid &= y_av[1] >= constraints[4]
    if constraints[5] is not None:
        valid &= y_av[1] <= constraints[5]
    with np.errstate(invalid="ignore", divide="ignore"):
        if constraints[6] is not None:
            valid &= y_av[1] / y_av[0] >= constraints[6]
        if constraints[7] is not None:
            valid &= y_av[1] / y_av[0] <= constraints[7]
    if not valid:
        return {"accepted": False, "reason": "continuum_constraints"}
    continuum_values = A.upper_continuum(wl[pre["mask"]], spectrum[pre["mask"]])
    con = np.array([value / continuum for value, continuum in zip(spectrum[pre["mask"]], continuum_values)])
    r2, depth, k0, k1, residual_max_abs, residual_rms, residual_dof = fit_r2_depth(con, pre["con_"], pre["B"], pre["depth_factor"])
    fit_constraint = feature.get("fit_constraint")
    depth_constraints = feature.get("depth_constraints") or [None, None]
    accepted = np.isfinite(r2) and np.isfinite(depth)
    reason = "fit_or_depth_constraints"
    if fit_constraint is not None:
        accepted &= r2 >= fit_constraint
    if depth_constraints[0] is not None:
        accepted &= depth >= depth_constraints[0]
    if depth_constraints[1] is not None:
        accepted &= depth <= depth_constraints[1]
    residual_limit = feature.get("residual_max_abs")
    if residual_limit is not None:
        # Fail closed on malformed limits or non-finite residuals rather than
        # skipping the residual veto through NaN comparisons.
        if (
            isinstance(residual_limit, bool)
            or not isinstance(residual_limit, (int, float))
            or not np.isfinite(residual_limit)
            or residual_limit < 0
        ):
            accepted = False
            reason = "invalid_residual_max_abs"
        elif not np.isfinite(residual_max_abs):
            accepted = False
            reason = "residual_structure_unavailable"
        elif residual_max_abs > residual_limit:
            accepted = False
            reason = "residual_structure_constraint"
    return {
        "accepted": bool(accepted), "reason": "accepted" if accepted else reason,
        "r2": r2, "depth": depth, "k0": k0, "k1": k1,
        "residual_max_abs": residual_max_abs,
        "residual_rms": residual_rms,
        "residual_degrees_of_freedom": residual_dof,
        "low_dof_review_required": residual_dof < 6,
        "weight": feature.get("feature_weight", 0.0),
    }


def evaluate_rule(spectrum, reference, wl, rule, rule_name, negative_references=None):
    """Evaluate all positive, negative, ratio and weighted constraints."""
    spectrum = np.asarray(spectrum, dtype="float64")
    reference = np.asarray(reference, dtype="float64")
    wl = np.asarray(wl, dtype="float64")
    if spectrum.shape != wl.shape or reference.shape != wl.shape:
        raise ValueError("spectrum/reference/wavelength shape mismatch")
    negative_references = negative_references or {}
    fit = depth = fd = 0.0
    raw_depths = []
    feature_results = []
    rejection = None
    for index, feature in enumerate(rule.get("diagnostic_features", [])):
        result = evaluate_feature(spectrum, reference, wl, feature)
        raw_depths.append(result.get("depth", np.nan))
        feature_results.append({"kind": "diagnostic", "index": index, **result})
        if not result["accepted"]:
            rejection = rejection or f"diagnostic_{index}_{result['reason']}"
            continue
        weight = result["weight"]
        fit += result["r2"] * weight
        depth += result["depth"] * weight
        fd += result["r2"] * weight * result["depth"]
    if rejection is None:
        for index, feature in enumerate(rule.get("not_absolute_features", [])):
            record = feature.get("reflectance_record")
            negative_reference = negative_references.get(record)
            if negative_reference is None:
                return {
                    "schema": SCHEMA, "rule": rule_name,
                    "state": "rule_unresolved_negative_reference",
                    "rejection_reason": f"missing_negative_reference_{record}",
                    "feature_results": feature_results,
                    "mineral_attribution_accuracy_established": False,
                    "writeback_eligible": False,
                }
            result = evaluate_feature(spectrum, negative_reference, wl, {
                "continuum_endpoints": feature["continuum_endpoints"],
                "continuum_constraints": None,
            })
            bad = (
                np.isfinite(result.get("r2")) and np.isfinite(result.get("depth"))
                and result["r2"] >= feature["fit_constraint"]
                and result["depth"] >= feature["absolute_depth_constraint"]
            )
            feature_results.append({"kind": "not_absolute", "index": index, **result, "triggered": bool(bad)})
            if bad:
                rejection = f"not_absolute_{index}"
                break
    if rejection is None:
        first_depth = raw_depths[0] if raw_depths else np.nan
        for index, feature in enumerate(rule.get("not_relative_features", [])):
            record = feature.get("reflectance_record")
            negative_reference = negative_references.get(record)
            if negative_reference is None:
                return {
                    "schema": SCHEMA, "rule": rule_name,
                    "state": "rule_unresolved_negative_reference",
                    "rejection_reason": f"missing_negative_reference_{record}",
                    "feature_results": feature_results,
                    "mineral_attribution_accuracy_established": False,
                    "writeback_eligible": False,
                }
            result = evaluate_feature(spectrum, negative_reference, wl, {
                "continuum_endpoints": feature["continuum_endpoints"],
                "continuum_constraints": None,
            })
            bad = (
                np.isfinite(result.get("r2")) and np.isfinite(result.get("depth"))
                and result["r2"] >= feature["fit_constraint"]
                and result["depth"] >= first_depth * feature["relative_depth_threshold"]
            )
            feature_results.append({"kind": "not_relative", "index": index, **result, "triggered": bool(bad)})
            if bad:
                rejection = f"not_relative_{index}"
                break
    ratio = None
    ratio_max = rule.get("max_depth_ratio_feat1_over_feat0")
    if rejection is None and ratio_max is not None and len(raw_depths) >= 2:
        if np.isfinite(raw_depths[0]) and np.isfinite(raw_depths[1]) and raw_depths[0] > 0:
            ratio = raw_depths[1] / raw_depths[0]
            if ratio >= ratio_max:
                rejection = "depth_ratio_constraint"
    constraints = rule.get("weighted_constraints") or {}
    if rejection is None:
        minimum_fit = constraints.get("min_weighted_fit")
        minimum_depth = constraints.get("min_weighted_depth")
        maximum_depth = constraints.get("max_weighted_depth")
        minimum_fd = constraints.get("min_fit_depth_product")
        if minimum_fit is not None and fit < minimum_fit:
            rejection = "min_weighted_fit"
        elif minimum_depth is not None and depth < minimum_depth:
            rejection = "min_weighted_depth"
        elif maximum_depth is not None and depth > maximum_depth:
            rejection = "max_weighted_depth"
        elif minimum_fd is not None and fd <= minimum_fd:
            rejection = "min_fit_depth_product"
    return {
        "schema": SCHEMA,
        "rule": rule_name,
        "state": "rule_rejected" if rejection else "rule_fit_candidate",
        "rejection_reason": rejection,
        "fit": fit if rejection is None else None,
        "depth": depth if rejection is None else None,
        "fd": fd if rejection is None else None,
        "raw_depth_ratio": ratio,
        "feature_results": feature_results,
        "mineral_attribution_accuracy_established": False,
        "writeback_eligible": False,
    }


def evaluate_rule_set(spectrum, wl, rules, reference_map):
    """Evaluate a spectrum against a rule library and rank review candidates."""
    candidates = []
    rejections = []
    unresolved = []
    for name, rule in rules.items():
        if name not in reference_map:
            unresolved.append({"rule": name, "reason": "primary_reference_missing"})
            continue
        result = evaluate_rule(spectrum, reference_map[name], wl, rule, name, reference_map)
        if result["state"] == "rule_unresolved_negative_reference":
            unresolved.append({"rule": name, "reason": result["rejection_reason"]})
        elif result["state"] == "rule_rejected":
            rejections.append({"rule": name, "reason": result["rejection_reason"]})
        else:
            candidates.append(result)
    candidates.sort(key=lambda item: item["fit"], reverse=True)
    return {
        "schema": "cramm-rule-set-evaluation/1.0",
        "candidates": candidates,
        "candidate_count": len(candidates),
        "rejected_count": len(rejections),
        "unresolved_reference_count": len(unresolved),
        "rejections": rejections,
        "unresolved_references": unresolved,
        "ranking_semantics": "rule_fit_priority_not_mineral_probability",
        "mineral_attribution_accuracy_established": False,
        "writeback_eligible": False,
    }


def prepare_reference_map(bundle, target_grid=None, fwhm_scale=1.0):
    """Resolve native references or resample them with estimated target FWHM."""
    if target_grid is None or (
        len(target_grid) == len(bundle["grid"]) and np.array_equal(target_grid, bundle["grid"])
    ):
        return {
            name: bundle["spectra"][index]
            for index, name in enumerate(bundle["rule_names"])
        }, "native_1nm_reference_grid", None
    target_grid = np.asarray(target_grid, dtype="float64")
    if len(target_grid) < 2 or not (np.diff(target_grid) > 0).all():
        raise ValueError("target wavelength grid must be strictly increasing")
    spacing = np.diff(target_grid)
    fwhm = np.full(len(target_grid), float(np.median(spacing)) * float(fwhm_scale))
    reference_map = {}
    for index, name in enumerate(bundle["rule_names"]):
        reference_map[name] = resample_gaussian(bundle["grid"], bundle["spectra"][index], target_grid, fwhm)
    return reference_map, "gaussian_resample_estimated_sampling_fwhm", fwhm


def replay_reference_rules(data_dir, out_dir):
    bundle = load_bundle(data_dir)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=False)
    rows = []
    reference_map = {name: bundle["spectra"][index] for index, name in enumerate(bundle["rule_names"])}
    for index, rule_name in enumerate(bundle["rule_names"]):
        if rule_name not in bundle["rules"]:
            rows.append({"rule": rule_name, "state": "rule_definition_missing"})
            continue
        result = evaluate_rule(
            bundle["spectra"][index], bundle["spectra"][index], bundle["grid"],
            bundle["rules"][rule_name], rule_name, reference_map,
        )
        result["sample"] = bundle["labels"][index]
        rows.append(result)
    summary = {
        "schema": "cramm-reference-rule-fit-replay/1.0",
        "reference_spectra": len(rows),
        "rule_fit_candidates": sum(row["state"] == "rule_fit_candidate" for row in rows),
        "rule_rejected": sum(row["state"] == "rule_rejected" for row in rows),
        "rule_definition_missing": sum(row["state"] == "rule_definition_missing" for row in rows),
        "input_sha256": {"rf.json": sha256(bundle["rf_path"]), "rf77_splib07_1nm.npz": sha256(bundle["npz_path"])},
        "full_scene_executed": False,
        "emit_golden_regression_executed": False,
        "independent_accuracy_established": False,
        "boundary": "Single-spectrum rule self-evaluation on reference data, not independent classification accuracy.",
    }
    (out_dir / "rows.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2, allow_nan=True) + "\n", encoding="utf-8")
    (out_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(replay_reference_rules(args.data_dir, args.out), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
