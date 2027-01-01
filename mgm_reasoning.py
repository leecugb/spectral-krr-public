#!/usr/bin/env python3
"""Candidate-only MGM decomposition contracts for spectral reasoning.

MGM component centers and widths are model-derived geometry, not direct spectral
observations or mineral identifications. Alternative initializations are sensitivity
candidates, never independent votes. No result is eligible for automatic writeback.
"""
import argparse
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import re
import sys

import numpy as np

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import diagnostic_decision as DD

SCHEMA = "mgm-component-reasoning/1.0"


class MGMReasoningError(RuntimeError):
    """Raised when an external MGM result violates the reasoning adapter schema."""


def _finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _interval(value):
    return (
        isinstance(value, list) and len(value) == 2
        and all(_finite(item) and item > 0 for item in value) and value[0] < value[1]
    )


def validate_contract(contract):
    required = {
        "id", "entry", "main_uid", "H_candidate", "fit_interval_um", "start_centers_um",
        "main_reference_position_um", "main_assignment_tolerance_um",
    }
    missing = required - contract.keys()
    if missing:
        raise ValueError(f"incomplete MGM contract {contract.get('id')}: {sorted(missing)}")
    if not all(isinstance(contract[key], str) and contract[key] for key in ("id", "entry", "main_uid", "H_candidate")):
        raise ValueError("MGM identifiers and H_candidate must be nonempty strings")
    if not _interval(contract["fit_interval_um"]):
        raise ValueError(f"{contract['id']}: invalid fit interval")
    if not _finite(contract["main_reference_position_um"]) or contract["main_reference_position_um"] <= 0:
        raise ValueError(f"{contract['id']}: invalid main reference position")
    if not _finite(contract["main_assignment_tolerance_um"]) or contract["main_assignment_tolerance_um"] <= 0:
        raise ValueError(f"{contract['id']}: invalid main assignment tolerance")
    starts = contract["start_centers_um"]
    if not isinstance(starts, list) or not starts:
        raise ValueError(f"{contract['id']}: start_centers_um must be nonempty")
    component_count = None
    left, right = contract["fit_interval_um"]
    for start in starts:
        if not isinstance(start, list) or not start or not all(_finite(value) and value > 0 for value in start):
            raise ValueError(f"{contract['id']}: every start must contain positive finite centers")
        if len(set(start)) != len(start) or any(not left <= value <= right for value in start):
            raise ValueError(f"{contract['id']}: start centers must be unique and inside the fit interval")
        if component_count is None:
            component_count = len(start)
        elif len(start) != component_count:
            raise ValueError(f"{contract['id']}: all starts must use the same component count")
    secondary_reference = contract.get("secondary_reference_position_um")
    secondary_tolerance = contract.get("secondary_assignment_tolerance_um")
    if component_count > 1 and secondary_reference is None:
        raise ValueError(f"{contract['id']}: multi-component contracts require a secondary reference")
    if (secondary_reference is None) != (secondary_tolerance is None):
        raise ValueError(f"{contract['id']}: secondary reference and tolerance must be paired")
    if secondary_reference is not None and (
        not _finite(secondary_reference) or secondary_reference <= 0
        or not _finite(secondary_tolerance) or secondary_tolerance <= 0
    ):
        raise ValueError(f"{contract['id']}: invalid secondary reference or tolerance")
    if contract.get("secondary_side", "long_wavelength") not in {"long_wavelength", "short_wavelength"}:
        raise ValueError(f"{contract['id']}: unsupported secondary side")
    for key in ("main_position_range_um", "main_fwhm_range_um", "separation_range_um"):
        if contract.get(key) is not None and not _interval(contract[key]):
            raise ValueError(f"{contract['id']}: invalid {key}")
    if contract.get("stability_tolerance_um") is not None and (
        not _finite(contract["stability_tolerance_um"]) or contract["stability_tolerance_um"] <= 0
    ):
        raise ValueError(f"{contract['id']}: invalid stability tolerance")
    if "rms_target" in contract and (not _finite(contract["rms_target"]) or contract["rms_target"] <= 0):
        raise ValueError(f"{contract['id']}: invalid RMS target")
    expected_hash = contract.get("mgm_implementation_sha256")
    if expected_hash is not None and (
        not isinstance(expected_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_hash)
    ):
        raise ValueError(f"{contract['id']}: invalid MGM implementation SHA-256")
    return contract


def load_mgm(path):
    """Load an explicitly supplied MGM implementation from a directory or file."""
    path = Path(path)
    module_path = path / "mgm.py" if path.is_dir() else path
    if module_path.name != "mgm.py" or not module_path.is_file():
        raise ValueError("MGM path must identify a directory containing mgm.py or an mgm.py file")
    spec = importlib.util.spec_from_file_location("spectral_krr_external_mgm", module_path)
    if spec is None or spec.loader is None:
        raise ValueError("cannot create MGM module loader")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for name in ("continuum_removal", "evaluate_start_sets"):
        if not callable(getattr(module, name, None)):
            raise ValueError(f"MGM implementation lacks required callable: {name}")
    module.__spectral_krr_provenance__ = {
        "path": str(module_path.resolve()),
        "sha256": hashlib.sha256(module_path.read_bytes()).hexdigest(),
        "version": getattr(module, "__version__", "unreported"),
        "fit_status_is_external_self_report": True,
    }
    return module


def _implementation_provenance(module):
    """Return actual source identity without treating fit-status text as verified truth."""
    provenance = getattr(module, "__spectral_krr_provenance__", None)
    if provenance is not None:
        return dict(provenance)
    path = getattr(module, "__file__", None)
    if path and Path(path).is_file():
        return {
            "path": str(Path(path).resolve()),
            "sha256": hashlib.sha256(Path(path).read_bytes()).hexdigest(),
            "version": getattr(module, "__version__", "unreported"),
            "fit_status_is_external_self_report": True,
        }
    return {
        "path": None,
        "sha256": None,
        "version": getattr(module, "__version__", "unreported"),
        "fit_status_is_external_self_report": True,
    }


def _nearest(centers, reference, excluded=None):
    candidates = [(index, abs(value - reference)) for index, value in enumerate(centers) if index != excluded]
    if not candidates:
        return None
    return min(candidates, key=lambda item: item[1])[0]


def evaluate_candidate(contract, model, data, start_index):
    """Apply declared component-position constraints to one model-derived fit."""
    required_model = {"gcent", "gfwhm", "gstr", "fit_status"}
    if not required_model <= model.keys() or "rms" not in data:
        raise MGMReasoningError("MGM candidate lacks required model fields or RMS")
    if not isinstance(model["fit_status"], dict) or not isinstance(model["fit_status"].get("review_state"), str):
        raise MGMReasoningError("MGM candidate requires explicit fit_status.review_state")
    if "rms_target" in contract and "rms_target_met" not in model["fit_status"]:
        raise MGMReasoningError("RMS-constrained MGM candidate requires explicit fit_status.rms_target_met")
    if not _finite(data["rms"]):
        raise MGMReasoningError("MGM candidate RMS must be finite")
    centers = (np.asarray(model["gcent"], dtype=float) / 1000.0).tolist()
    widths = (np.asarray(model["gfwhm"], dtype=float) / 1000.0).tolist()
    strengths = np.asarray(model["gstr"], dtype=float).tolist()
    if not centers or not len(centers) == len(widths) == len(strengths):
        raise MGMReasoningError("MGM component arrays must be nonempty and have equal lengths")
    if any(not _finite(value) for value in centers + widths + strengths):
        raise MGMReasoningError("MGM component arrays must be finite")
    fit_status = model["fit_status"]
    missing, violated = [], []
    if fit_status["review_state"] != "finite_candidate_decomposition":
        missing.append("qualified_component_fit")
    if "rms_target" in contract and not fit_status.get("rms_target_met", False):
        violated.append("rms_target")
    main_index = _nearest(centers, contract["main_reference_position_um"])
    main = None
    if main_index is None:
        missing.append("main_component")
    else:
        main_offset = centers[main_index] - contract["main_reference_position_um"]
        main = {
            "component_index": main_index, "center_um": centers[main_index],
            "fwhm_um": widths[main_index], "strength": strengths[main_index],
            "reference_offset_um": main_offset,
        }
        if abs(main_offset) > contract["main_assignment_tolerance_um"]:
            violated.append("main_component_outside_assignment_tolerance")
            main = None
    if main is not None:
        main_range = contract.get("main_position_range_um")
        if main_range is not None and not main_range[0] <= main["center_um"] <= main_range[1]:
            violated.append("main_position_range")
        width_range = contract.get("main_fwhm_range_um")
        if width_range is not None and not width_range[0] <= main["fwhm_um"] <= width_range[1]:
            violated.append("main_fwhm_range")
    secondary = None
    if contract.get("secondary_reference_position_um") is not None and main_index is not None:
        secondary_index = _nearest(centers, contract["secondary_reference_position_um"], excluded=main_index)
        if secondary_index is None:
            missing.append("secondary_component")
        else:
            offset = centers[secondary_index] - contract["secondary_reference_position_um"]
            secondary = {
                "component_index": secondary_index, "center_um": centers[secondary_index],
                "fwhm_um": widths[secondary_index], "strength": strengths[secondary_index],
                "reference_offset_um": offset,
            }
            if abs(offset) > contract["secondary_assignment_tolerance_um"]:
                violated.append("secondary_component_outside_assignment_tolerance")
    if main is not None and secondary is not None:
        long_side = contract.get("secondary_side", "long_wavelength") == "long_wavelength"
        if (long_side and secondary["center_um"] <= main["center_um"]) or (
            not long_side and secondary["center_um"] >= main["center_um"]
        ):
            violated.append("secondary_relative_order")
        separation = secondary["center_um"] - main["center_um"]
        secondary["signed_separation_um"] = separation
        separation_range = contract.get("separation_range_um")
        if separation_range is not None and not separation_range[0] <= separation <= separation_range[1]:
            violated.append("separation_range")
    if "qualified_component_fit" in missing:
        state, reason = "evidence_missing", "+".join(missing + violated)
    elif violated:
        state, reason = "violated", "+".join(violated)
    elif missing:
        state, reason = "evidence_missing", "+".join(missing)
    else:
        state, reason = "satisfied", "declared_model_component_constraints_satisfied"
    curves = {}
    if all(key in data for key in ("wavel", "ratio", "fit", "resid", "gauss")):
        curves = {
            "wavelength_um": (np.asarray(data["wavel"], dtype=float) / 1000.0).tolist(),
            "observed_log_cr": np.asarray(data["ratio"], dtype=float).tolist(),
            "fit_log_cr": np.asarray(data["fit"], dtype=float).tolist(),
            "residual_log_cr": np.asarray(data["resid"], dtype=float).tolist(),
            "components_log_cr": np.asarray(data["gauss"], dtype=float).tolist(),
        }
    for key in ("raw_reflectance", "upper_continuum", "CR"):
        if key in data:
            curves[key] = np.asarray(data[key], dtype=float).tolist()
    return {
        "start_index": start_index,
        "state": state,
        "reason": reason,
        "main_component": main,
        "secondary_component": secondary,
        "curves": curves,
        "rms": data["rms"],
        "rms_acceptance_declared": "rms_target" in contract,
        "fit_status": fit_status,
        "model_derived_geometry": True,
        "direct_spectral_observation": False,
        "component_identifiability_proven": False,
        "mineral_attribution_proven": False,
        "writeback_eligible": False,
    }


def _stability(contract, candidates):
    tolerance = contract.get("stability_tolerance_um")
    if tolerance is None:
        return {"state": "not_assessed", "tolerance_um": None}
    positions = []
    for candidate in candidates:
        main = candidate.get("main_component")
        if main is None:
            return {"state": "unresolved", "reason": "main_position_missing_on_candidate"}
        row = [main["center_um"]]
        secondary = candidate.get("secondary_component")
        if contract.get("secondary_reference_position_um") is not None:
            if secondary is None:
                return {"state": "unresolved", "reason": "secondary_position_missing_on_candidate"}
            row.append(secondary["center_um"])
        positions.append(row)
    spans = np.ptp(np.asarray(positions), axis=0)
    state = "stable" if np.all(spans <= tolerance) else "unstable"
    return {
        "state": state,
        "tolerance_um": tolerance,
        "position_spans_um": spans.tolist(),
        "candidate_states": [candidate.get("state") for candidate in candidates],
        "scope": "all_declared_start_geometries_including_constraint_violated_candidates; not an evidence vote",
        "majority_vote_used": False,
        "component_identifiability_proven": False,
    }


def evaluate_case(contract, sample, repository, mgm_module):
    """Run all declared starts on one source record and produce one DD observation."""
    validate_contract(contract)
    feature = next((row for row in sample.get("features", []) if row["uid"] == contract["main_uid"]), None)
    if feature is None:
        raise ValueError(f"{contract['id']}: main UID not found in sample")
    feature_record = feature.get("source", {}).get("record")
    if contract.get("record") and feature_record and contract["record"] != feature_record:
        raise ValueError(f"{contract['id']}: contract record conflicts with main-UID source record")
    record = contract.get("record") or feature_record
    implementation = _implementation_provenance(mgm_module)
    expected_hash = contract.get("mgm_implementation_sha256")
    if expected_hash is not None and implementation.get("sha256") != expected_hash:
        raise ValueError(f"{contract['id']}: MGM implementation SHA-256 mismatch")
    curves = repository.curves(sample["entry"])["curves"]
    if record not in curves:
        raise ValueError(f"{contract['id']}: declared source record unavailable")
    raw = curves[record]
    x = np.asarray(raw["x"], dtype=float)
    y = np.asarray(raw["y"], dtype=float)
    valid = np.isfinite(x) & np.isfinite(y)
    x, y = x[valid], y[valid]
    order = np.argsort(x)
    x, y = x[order], y[order]
    if not np.all(np.diff(x) > 0):
        raise ValueError(f"{contract['id']}: source wavelengths must be unique after cleaning")
    left, right = contract["fit_interval_um"]
    if x[0] > left or x[-1] < right:
        raise ValueError(f"{contract['id']}: fit interval exceeds source coverage")
    step = contract.get("resampling_step_um", 0.005)
    if not _finite(step) or step <= 0:
        raise ValueError("resampling_step_um must be positive")
    grid = np.arange(left, right + step * 0.5, step)
    grid = np.unique(np.concatenate(([left], grid[grid <= right], [right])))
    reflectance = np.interp(grid, x, y)
    norm, _ = mgm_module.continuum_removal(grid * 1000.0, reflectance)
    data = np.column_stack([grid * 1000.0, norm])
    starts_nm = [(np.asarray(start, dtype=float) * 1000.0).tolist() for start in contract["start_centers_um"]]
    fits = mgm_module.evaluate_start_sets(
        starts_nm, data,
        init_options=({"rms_target": contract["rms_target"]} if "rms_target" in contract else {}),
        process_options={"max_nfev": contract.get("max_nfev", 2000)},
    )
    for item in fits["candidates"]:
        item["data"]["raw_reflectance"] = reflectance
        item["data"]["upper_continuum"] = reflectance / norm
        item["data"]["CR"] = norm
    candidates = [
        evaluate_candidate(contract, item["model"], item["data"], item["start_index"])
        for item in fits["candidates"]
    ]
    stability = _stability(contract, candidates)
    states = [candidate["state"] for candidate in candidates]
    if states and all(state == "violated" for state in states):
        state, reason = "violated", "all_start_candidates_violate_declared_constraints"
    elif any(state == "evidence_missing" for state in states):
        state, reason = "evidence_missing", "one_or_more_start_candidates_missing_qualified_component_geometry"
    elif any(state == "violated" for state in states):
        state, reason = "evidence_missing", "competing_start_states_model_identifiability_unresolved"
    elif stability["state"] == "unstable":
        state, reason = "evidence_missing", "component_positions_unstable_across_declared_starts"
    elif stability["state"] == "unresolved":
        state, reason = "evidence_missing", "stability_evaluation_unresolved"
    elif all(candidate["state"] == "satisfied" for candidate in candidates):
        state, reason = "satisfied", "all_declared_starts_satisfy_constraints_with_declared_stability"
    else:
        state, reason = "evidence_missing", "component_constraints_not_resolved"
    observation = DD.observation(
        state,
        schema=SCHEMA,
        mechanism_id=contract["id"],
        record=record,
        reason=reason,
        candidates=candidates,
        stability=stability,
        B_state="model_derived_geometry_not_direct_observation",
        H_state="candidate_not_independently_confirmed",
        same_record_required=True,
        alternative_starts_are_independent_votes=False,
        start_aggregation_rule="all_violated→violated; all_satisfied_and_stable→satisfied; mixed_or_degenerate→evidence_missing",
        local_CR_morphology_is_independent_reflectance_peak=False,
        component_identifiability_proven=False,
        mineral_attribution_proven=False,
        physical_absence_proven=False,
        writeback_eligible=False,
    )
    rule = {
        "id": contract["id"], "H_candidate": contract["H_candidate"],
        "source": "declared MGM component-geometry contract",
        "ordered_stages": [{"observation": "mgm_component_contract", "required": True,
                            "role": "model_derived_component_geometry"}],
        "writeback_eligible": False,
    }
    decision = DD.evaluate_rule(rule, {"mgm_component_contract": observation})
    return {
        "schema": "mgm-reasoning-evaluation/1.0",
        "contract": contract,
        "source": {
            "entry": sample["entry"], "main_uid": contract["main_uid"],
            "geometry_uid": contract.get("geometry_uid"), "record": record, "sensor": raw.get("sensor"),
            "source_point_count": len(x), "resampled_point_count": len(grid),
            "raw_spectrum_sha256": hashlib.sha256(
                json.dumps([x.tolist(), y.tolist()], separators=(",", ":")).encode("utf-8")
            ).hexdigest(),
            "mgm_implementation": implementation,
            "mgm_implementation_hash_pinned": expected_hash is not None,
            "external_fit_status_requires_integration_review": True,
        },
        "observation": observation,
        "decision": decision,
        "main_library_modified": False,
        "writeback_eligible": False,
    }


def evaluate_cases(contracts, library, repository, mgm_module):
    samples = {sample["entry"]: sample for sample in library["samples"]}
    evaluations = [evaluate_case(contract, samples[contract["entry"]], repository, mgm_module) for contract in contracts]
    states = {}
    for evaluation in evaluations:
        state = evaluation["decision"]["state"]
        states[state] = states.get(state, 0) + 1
    return {
        "schema": "mgm-reasoning-run/1.0",
        "evaluations": evaluations,
        "summary": {
            "cases_evaluated": len(evaluations),
            "states": dict(sorted(states.items())),
            "candidate_supported_case_ids": [row["contract"]["id"] for row in evaluations if row["decision"]["state"] == "candidate_supported_not_confirmed"],
            "independent_validation": False,
            "component_identifiability_proven": False,
            "mineral_attribution_proven": False,
            "accuracy_estimated": False,
            "main_library_modified": False,
            "writeback_eligible_objects": 0,
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, default=ROOT / "sample_parse_library.json")
    parser.add_argument("--cards-dir", type=Path, default=ROOT / "sample_parse_cards_20261022" / "sample_parse_cards")
    parser.add_argument("--contracts", type=Path, required=True, help="JSON list of case-specific MGM contracts")
    parser.add_argument("--mgm-path", type=Path, required=True, help="external MGM directory or mgm.py file")
    parser.add_argument("--out", type=Path, required=True, help="new output directory")
    args = parser.parse_args()
    library = json.loads(args.library.read_text(encoding="utf-8"))
    contracts = json.loads(args.contracts.read_text(encoding="utf-8"))
    if not isinstance(contracts, list) or not contracts:
        raise ValueError("contracts must be a nonempty JSON list")
    import spectral_proposition_engine as SPE
    result = evaluate_cases(contracts, library, SPE.CardRepository(args.cards_dir), load_mgm(args.mgm_path))
    args.out.mkdir(parents=True, exist_ok=False)
    (args.out / "evaluations.json").write_text(json.dumps(result["evaluations"], ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    (args.out / "summary.json").write_text(json.dumps(result["summary"], ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps(result["summary"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
