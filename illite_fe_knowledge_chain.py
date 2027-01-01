#!/usr/bin/env python3
"""Executable IMt-1 Fe-rich knowledge chain with explicit candidate scope.

The generic white-mica model registry keeps IMt-1 outside its ordinary scope.
This module implements only the expert-authorized IMt-1 candidate chain: a
protocol-matched 2.2 um model observation, a nested Fe-OH shoulder and same-record
VNIR Fe-related bands. The declared F004 peak and F005 weak band are optional
context only. Model-implied FeCel is not a chemical measurement, and
linked observations never become independent statistical evidence.
"""
import argparse
import hashlib
import json
import math
import statistics
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "skills" / "spectral-features"))
import analyze as A
import diagnostic_decision as DD
import illite_fe_rich as IFR
from spectral_modeling import knowledge as MK

ENTRY = IFR.ENTRY
MODEL_ID = "white_cross_FeCel_n12"
CHAIN_RULE_ID = "illite_imt1_fe_rich_knowledge_chain"
CASE_AUTHORITY = "User expert instruction on 2026-12-26: IMt-1 model-linked Fe-rich knowledge chain"
RECORD_IDS = (
    "splib07a_Illite_IMt-1.a_ASDNGb_AREF.txt",
    "splib07a_Illite_IMt-1.b_lt2um_ASDNGa_AREF.txt",
)


def _vertex(x, y, index, valid):
    if index <= 0 or index >= len(x) - 1:
        return None
    x0, x1, x2 = x[index - 1:index + 2]
    y0, y1, y2 = y[index - 1:index + 2]
    d1 = (y1 - y0) / (x1 - x0)
    d2 = (y2 - y1) / (x2 - x1)
    a = (d2 - d1) / (x2 - x0)
    if a == 0:
        return None
    position = - (d1 - a * (x0 + x1)) / (2 * a)
    return position if valid[0] < position < valid[1] else None


def model_absorption_feature(raw, model):
    """Run shared_absorption_feature_hull_parabola_v1 without auto-discovery."""
    protocol = model["protocol"]
    if protocol.get("method") != "shared_absorption_feature_hull_parabola_v1":
        raise ValueError("unsupported model absorption-feature protocol")
    x, y = A.clean(raw["x"], raw["y"])
    lo, hi = protocol["window_um"]
    valid = protocol["valid_um"]
    points = [(a, b) for a, b in zip(x, y) if lo <= a <= hi and b > 0]
    if len(points) < 3:
        return {"state": "evidence_missing", "reliable": False, "center_nm": None}
    xx = [point[0] for point in points]
    yy = [point[1] for point in points]
    continuum = A.upper_continuum(xx, yy)
    cr = [value / hull for value, hull in zip(yy, continuum)]
    indices = [index for index, value in enumerate(xx) if valid[0] < value < valid[1]]
    if not indices:
        return {"state": "evidence_missing", "reliable": False, "center_nm": None}
    best = min(indices, key=lambda index: cr[index])
    sampling = float(statistics.median(xx[index + 1] - xx[index] for index in range(len(xx) - 1)))
    edge_pinned = min(xx[best] - valid[0], valid[1] - xx[best]) < 2 * sampling
    center = _vertex(xx, cr, best, valid)
    reliable = center is not None and abs(center - xx[best]) < sampling and not edge_pinned
    return {
        "state": "observed" if reliable else "evidence_missing",
        "center_um": center if center is not None else xx[best],
        "center_nm": (center if center is not None else xx[best]) * 1000,
        "discrete_um": xx[best],
        "discrete_nm": xx[best] * 1000,
        "correction_nm": None if center is None else (center - xx[best]) * 1000,
        "sampling_nm": sampling * 1000,
        "depth": 1 - min(cr),
        "vertex_used": center is not None,
        "edge_pinned": edge_pinned,
        "reliable": reliable,
        "protocol": protocol,
        "record": raw.get("record"),
        "sensor": raw.get("sensor"),
        "auto_extrema_discovery_used": False,
    }


def case_scope(sample):
    """Preserve the generic guard while recording the narrow expert exception."""
    if sample["entry"] != ENTRY:
        return {"state": "not_applicable", "candidate_execution_allowed": False}
    return {
        "state": "expert_scoped_candidate_allowed_for_IMt1_only",
        "candidate_execution_allowed": True,
        "authority": CASE_AUTHORITY,
        "generic_scope": MK.sample_scope(sample["entry"], "white_mica"),
        "generic_guard_modified": False,
        "model_id": MODEL_ID,
        "target_mineral_inheritance_allowed": False,
        "confirmed_composition_or_phase_allowed": False,
        "writeback_eligible": False,
    }


def model_implied_fe_cel(model, center_nm, entry):
    """Back-project only within the explicit IMt-1 expert-scoped candidate case."""
    if entry != ENTRY or model.get("model_id") != MODEL_ID:
        raise ValueError("FeCel back-projection is restricted to the declared IMt-1 model and sample")
    equation = model["equation"]
    value = (center_nm - equation["intercept"]) / equation["coefficients"][0]
    bounds = model["domain"]["ranges"]["FeCel_percent"]
    inside = bounds[0] <= value <= bounds[1]
    return {
        "model_id": model["model_id"],
        "sample_entry": entry,
        "sample_scope": "expert_scoped_IMt1_candidate_only",
        "model_implied_FeCel_percent": value,
        "reviewed_FeCel_range_percent": bounds,
        "state": "model_implied_candidate_in_reviewed_domain" if inside else "out_of_domain_model_implied_candidate",
        "inverse_mapping_performed": True,
        "composition_measurement": False,
        "Fe_valence_measured": False,
        "unique_full_composition_proven": False,
        "writeback_eligible": False,
    }


def _nested_observation(sample, raw, record, sensor, tolerance=0.02):
    parent = IFR._feature(sample, IFR.PARENT_UID)
    shoulder = IFR._feature(sample, IFR.SHOULDER_UID)
    parent_band = IFR._stored_band(parent, raw)
    shoulder_band = IFR._stored_band(shoulder, raw)
    nested = (shoulder_band["full_left"] >= parent_band["full_left"] and
              shoulder_band["full_right"] <= parent_band["full_right"])
    long_side = shoulder_band["band_pos"] > parent_band["band_pos"]
    positions = (
        abs(parent_band["band_pos"] - parent["wavelength"]) <= tolerance
        and abs(shoulder_band["band_pos"] - shoulder["wavelength"]) <= tolerance
    )
    qualified = (
        nested and long_side and positions
        and not parent_band["cr_at_endpoint"] and not shoulder_band["cr_at_endpoint"]
    )
    state = "satisfied" if qualified else "violated" if nested and positions and not long_side else "evidence_missing"
    return DD.observation(
        state, record=record, sensor=sensor,
        relation="parent_nested_long_side_FeOH_shoulder",
        parent_uid=IFR.PARENT_UID, shoulder_uid=IFR.SHOULDER_UID,
        parent_CR_center_um=parent_band["band_pos"],
        shoulder_CR_center_um=shoulder_band["band_pos"],
        parent_raw_center_um=parent_band["raw_band_pos"],
        shoulder_raw_center_um=shoulder_band["raw_band_pos"],
        parent_depth=parent_band["depth"], shoulder_depth=shoulder_band["depth"],
        nested_inside_parent=nested, long_side_of_parent=long_side,
        raw_endpoint_limited=bool(shoulder_band["raw_at_endpoint"]),
        shoulder_shape_uniquely_proves_FeOH=False,
    )


def _vnir_observation(sample, raw, record, sensor, tolerance=0.02):
    details = []
    for uid in IFR.FE2_UIDS:
        feature = IFR._feature(sample, uid)
        band = IFR._stored_band(feature, raw)
        details.append({
            "uid": uid,
            "declared_center_um": feature["wavelength"],
            "raw_center_um": band["raw_band_pos"],
            "CR_center_um": band["band_pos"],
            "depth": band["depth"],
            "raw_at_endpoint": band["raw_at_endpoint"],
            "CR_at_endpoint": band["cr_at_endpoint"],
            "position_compatible": abs(band["band_pos"] - feature["wavelength"]) <= tolerance,
            "strength_source": "expert_model_not_local_depth_alone",
        })
    qualified = all(
        row["position_compatible"] and not row["raw_at_endpoint"] and not row["CR_at_endpoint"]
        and math.isfinite(row["depth"]) and row["depth"] > 0
        for row in details
    )
    return DD.observation(
        "satisfied" if qualified else "evidence_missing", record=record, sensor=sensor,
        bands=details, Fe_valence_or_site_occupancy_proven=False,
    )


def _peak_context_observation(sample, raw, record, sensor, tolerance=0.02):
    """Evaluate the declared F004 interval as optional peak context, never as a band."""
    feature = IFR._feature(sample, IFR.PEAK_UID)
    vector = feature["vector"]
    x, y = A.clean(raw["x"], raw["y"])
    if not x or x[0] > vector["full_left"] + 1e-6 or x[-1] < vector["full_right"] - 1e-6:
        return DD.observation("evidence_missing", record=record, sensor=sensor, uid=IFR.PEAK_UID)
    li = min(range(len(x)), key=lambda index: abs(x[index] - vector["full_left"]))
    ri = min(range(len(x)), key=lambda index: abs(x[index] - vector["full_right"]))
    if li >= ri:
        return DD.observation("evidence_missing", record=record, sensor=sensor, uid=IFR.PEAK_UID)
    xs, ys = x[li:ri + 1], y[li:ri + 1]
    continuum = A.lower_continuum(xs, ys)
    if any(not math.isfinite(value) or value <= 0 for value in continuum):
        return DD.observation("evidence_missing", record=record, sensor=sensor, uid=IFR.PEAK_UID)
    cr = [value / base for value, base in zip(ys, continuum)]
    peak_index = max(range(len(cr)), key=lambda index: cr[index])
    raw_index = max(range(li, ri + 1), key=lambda index: y[index])
    prominence = cr[peak_index] - 1.0
    sigma = A.noise_sigma(y)
    median = statistics.median(y)
    prominence_floor = max(0.003, 3.0 * sigma / median) if median else 0.003
    cr_at_endpoint = peak_index in (0, len(cr) - 1)
    raw_at_endpoint = raw_index in (li, ri)
    position_compatible = (
        abs(xs[peak_index] - feature["wavelength"]) <= tolerance
        and abs(x[raw_index] - feature["wavelength"]) <= tolerance
    )
    qualified_geometry = (
        not cr_at_endpoint and not raw_at_endpoint
        and math.isfinite(prominence) and prominence >= prominence_floor
    )
    state = (
        "satisfied" if qualified_geometry and position_compatible
        else "violated" if qualified_geometry and not position_compatible
        else "evidence_missing"
    )
    return DD.observation(
        state, record=record, sensor=sensor,
        uid=IFR.PEAK_UID, feature_type="peak", role="optional_two_sided_saturation_context",
        declared_interval_um=[xs[0], xs[-1]], CR_peak_um=xs[peak_index],
        raw_peak_um=x[raw_index], prominence=prominence, prominence_floor=prominence_floor,
        CR_at_endpoint=cr_at_endpoint, raw_at_endpoint=raw_at_endpoint,
        position_compatible=position_compatible, continuum_method="lower_hull_v1",
        saturation_proven=False, Fe_valence_or_site_occupancy_proven=False,
        independent_evidence_established=False,
    )


def _weak_fe_context_observation(sample, raw, record, sensor, tolerance=0.02):
    """Retain F005 as optional weak Fe-related context with raw endpoint limits."""
    feature = IFR._feature(sample, "F005")
    x, y = A.clean(raw["x"], raw["y"])
    vector = feature["vector"]
    if not x or x[0] > vector["full_left"] + 1e-6 or x[-1] < vector["full_right"] - 1e-6:
        return DD.observation(
            "evidence_missing", record=record, sensor=sensor, uid="F005",
            feature_type="band", role="optional_weak_Fe_related_context",
            Fe_valence_or_site_occupancy_proven=False, independent_evidence_established=False,
        )
    band = IFR._stored_band(feature, raw)
    sigma = A.noise_sigma(y)
    median = statistics.median(y)
    depth_floor = max(0.003, 3.0 * sigma / median) if median else 0.003
    position_compatible = abs(band["band_pos"] - feature["wavelength"]) <= tolerance
    qualified_geometry = (
        not band["cr_at_endpoint"]
        and math.isfinite(band["depth"]) and band["depth"] >= depth_floor
    )
    state = (
        "satisfied" if qualified_geometry and position_compatible
        else "violated" if qualified_geometry and not position_compatible
        else "evidence_missing"
    )
    return DD.observation(
        state, record=record, sensor=sensor,
        uid="F005", feature_type="band", role="optional_weak_Fe_related_context",
        declared_center_um=feature["wavelength"], CR_center_um=band["band_pos"],
        raw_center_um=band["raw_band_pos"], depth=band["depth"], depth_floor=depth_floor,
        raw_endpoint_limited=bool(band["raw_at_endpoint"]), CR_at_endpoint=band["cr_at_endpoint"],
        position_compatible=position_compatible, continuum_method="upper_hull_v1",
        Fe_valence_or_site_occupancy_proven=False, independent_evidence_established=False,
    )


def _edge_observation(raw, record, sensor):
    x, y = A.clean(raw["x"], raw["y"])
    pairs = [(a, b) for a, b in zip(x, y) if 0.35 <= a <= 0.56]
    if len(pairs) < 2 or pairs[0][0] > 0.35 or pairs[-1][0] < 0.56:
        return DD.observation("evidence_missing", record=record, sensor=sensor)
    slope = (pairs[-1][1] - pairs[0][1]) / (pairs[-1][0] - pairs[0][0])
    return DD.observation(
        "satisfied" if slope > 0 else "violated", record=record, sensor=sensor,
        interval_um=[0.35, 0.56], slope_per_um=slope,
        saturation_proven=False,
    )


def evaluate_record(sample, raw, model, record):
    sensor = raw["sensor"]
    feature = model_absorption_feature(raw, model)
    implied = None
    model_state = "evidence_missing"
    if feature["reliable"]:
        implied = model_implied_fe_cel(model, feature["center_nm"], sample["entry"])
        if implied["state"] == "model_implied_candidate_in_reviewed_domain":
            model_state = "satisfied"
        elif implied["state"] == "out_of_domain_model_implied_candidate":
            model_state = "not_applicable"
    observations = {
        "main_band_model": DD.observation(
            model_state, record=record, sensor=sensor,
            model_id=MODEL_ID, protocol=feature["protocol"],
            reliable=feature["reliable"], center_nm=feature["center_nm"],
            model_implied_state=(implied or {}).get("state", "not_evaluated"),
        ),
        "nested_FeOH": _nested_observation(sample, raw, record, sensor),
        "VNIR_Fe_pair": _vnir_observation(sample, raw, record, sensor),
        "shortwave_edge": _edge_observation(raw, record, sensor),
        "reflectance_peak_context": _peak_context_observation(sample, raw, record, sensor),
        "weak_Fe_band_context": _weak_fe_context_observation(sample, raw, record, sensor),
        "external:independent_Fe_structure": DD.observation(
            "evidence_missing", record=record,
            resolution="independent_XRD_structural_chemistry_and_valence_not_supplied",
        ),
    }
    rule = {
        "id": CHAIN_RULE_ID,
        "H_candidate": "Fe_rich_illite_white_mica_including_unconfirmed_phengite_candidate",
        "source": "IFR.expert_model + spectral_model_knowledge.white_cross_FeCel_n12 + user expert instruction 2026-12-26",
        "ordered_stages": [
            {"observation": "main_band_model", "required": True, "role": "protocol_matched_composition_model"},
            {"observation": "nested_FeOH", "required": True, "role": "nested_local_OH_environment"},
            {"observation": "VNIR_Fe_pair", "required": True, "role": "Fe_related_electronic_absorption"},
            {"observation": "shortwave_edge", "required": False, "role": "supporting_edge_context"},
            {"observation": "reflectance_peak_context", "required": False, "role": "optional_two_sided_saturation_candidate_context"},
            {"observation": "weak_Fe_band_context", "required": False, "role": "optional_weak_Fe_related_context"},
            {"observation": "external:independent_Fe_structure", "required": False, "role": "optional_independent_confirmation"},
        ],
        "writeback_eligible": False,
    }
    evaluation = DD.evaluate_rule(rule, observations)
    qualified = evaluation["state"] == "candidate_supported_not_confirmed"
    evaluation.update({
        "record": record,
        "sensor": sensor,
        "main_band_feature": feature,
        "model_implied_composition": implied,
        "mechanistic_coherence": {
            "status": "strengthened_by_qualified_declared_relation" if qualified else "not_established",
            "support_scale": "ordinal_mechanistic_coherence_only",
            "statistical_confidence_computed": False,
            "independent_evidence_established": False,
        },
        "shared_geometry_dependency": "main band, model-implied composition and nested shoulder are partly dependent",
        "optional_context_uids": [IFR.PEAK_UID, "F005"],
        "optional_context_is_required_evidence": False,
        "optional_context_is_independent_evidence": False,
        "optional_context_positive_support_added": False,
        "optional_context_can_confirm_or_contradict_H": False,
        "optional_context_conflict_policy": "qualified_optional_conflict_yields_unresolved_competing_evidence",
        "optional_context_changed_current_candidate_state": (
            evaluation["state"] == "unresolved_competing_evidence"
            and any(key in evaluation["optional_violated"] for key in ("reflectance_peak_context", "weak_Fe_band_context"))
        ),
        "same_record_required": True,
        "candidate_ranking_performed": False,
        "H_state": "candidate_not_independently_confirmed",
        "mineral_attribution_proven": False,
        "phengite_confirmed": False,
        "writeback_eligible": False,
    })
    return evaluation


def aggregate_record_states(record_states):
    """Aggregate declared record states without inventing a missing-evidence cause."""
    states = set(record_states)
    if not states:
        raise ValueError("no IMt-1 record states supplied")
    if states == {"candidate_supported_not_confirmed"}:
        return "candidate_supported_not_confirmed"
    if "candidate_supported_not_confirmed" in states:
        return "unresolved_competing_record_states"
    if "contradicted" in states:
        return "contradicted_on_qualified_record"
    if "unresolved_competing_evidence" in states:
        return "unresolved_competing_evidence"
    if states == {"not_applicable"}:
        return "not_applicable"
    if "unresolved_required_evidence_missing" in states:
        return "unresolved_required_evidence_missing"
    return "unresolved_other_record_states"


def evaluate_case(library, repository):
    sample = next(sample for sample in library["samples"] if sample["entry"] == ENTRY)
    scope = case_scope(sample)
    if not scope["candidate_execution_allowed"]:
        raise ValueError("IMt-1 case scope is not authorized")
    registry = MK.load_registry()
    model = next(model for model in registry["models"] if model["model_id"] == MODEL_ID)
    curves = repository.curves(ENTRY)["curves"]
    missing = [record for record in RECORD_IDS if record not in curves]
    if missing:
        raise ValueError(f"missing declared IMt-1 ASDNG records: {missing}")
    records = [evaluate_record(sample, curves[record], model, record) for record in RECORD_IDS]
    states = {row["state"] for row in records}
    state = aggregate_record_states(states)
    edges = [
        {"from": "IMt-1:F006", "to": f"model:{MODEL_ID}", "type": "protocol_matched_composition_model_candidate"},
        {"from": "IMt-1:F006", "to": "IMt-1:F003", "type": "parent_nested_long_side_FeOH_shoulder"},
        {"from": "IMt-1:F003", "to": "H:Fe_rich_IMt1", "type": "local_OH_environment_support"},
        {"from": "IMt-1:F001", "to": "H:Fe_rich_IMt1", "type": "Fe_related_electronic_absorption_support"},
        {"from": "IMt-1:F002", "to": "H:Fe_rich_IMt1", "type": "Fe_related_electronic_absorption_support"},
        {"from": f"model:{MODEL_ID}", "to": "H:Fe_rich_IMt1", "type": "model_implied_composition_consistency"},
        {"from": "IMt-1:F004", "to": "H:Fe_rich_IMt1", "type": "optional_saturation_candidate_context", "support_effect": "context_only"},
        {"from": "IMt-1:F005", "to": "H:Fe_rich_IMt1", "type": "optional_weak_Fe_related_context", "support_effect": "context_only"},
    ]
    summary = {
        "schema": "illite-fe-knowledge-chain/1.2",
        "rule_id": CHAIN_RULE_ID,
        "entry": ENTRY,
        "state": state,
        "records": [row["record"] for row in records],
        "record_states": {row["record"]: row["state"] for row in records},
        "model_centers_nm": {row["record"]: row["main_band_feature"]["center_nm"] for row in records},
        "model_implied_FeCel_percent": {
            row["record"]: (row["model_implied_composition"] or {}).get("model_implied_FeCel_percent")
            for row in records
        },
        "mechanistic_coherence_states": {
            row["record"]: row["mechanistic_coherence"]["status"] for row in records
        },
        "optional_context_states": {
            row["record"]: {
                trace["observation"]: trace["state"] for trace in row["ordered_trace"]
                if trace["observation"] in {"reflectance_peak_context", "weak_Fe_band_context"}
            } for row in records
        },
        "optional_context_is_required_evidence": False,
        "optional_context_is_independent_evidence": False,
        "optional_context_positive_support_added": False,
        "optional_context_can_confirm_or_contradict_H": False,
        "optional_context_conflict_policy": "qualified_optional_conflict_yields_unresolved_competing_evidence",
        "optional_context_changed_current_candidate_state": any(
            row["optional_context_changed_current_candidate_state"] for row in records
        ),
        "scope": scope,
        "knowledge_edges": edges,
        "source_mineral_inheritance_allowed": False,
        "statistical_confidence_computed": False,
        "independent_validation": False,
        "composition_measurement_performed": False,
        "Fe_valence_or_site_occupancy_proven": False,
        "phengite_confirmed": False,
        "confirmed_mineral_assignments": 0,
        "writeback_eligible_objects": 0,
        "main_library_modified": False,
        "boundary": "Expert-scoped model-implied composition and coherent same-record relations support a candidate only; shared geometry is not independent evidence.",
    }
    return {"records": records, "summary": summary}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, default=ROOT / "sample_parse_library.json")
    parser.add_argument("--cards-dir", type=Path, default=ROOT / "sample_parse_cards_20261022" / "sample_parse_cards")
    parser.add_argument("--usgs-dir", type=Path, default=ROOT / "usgs_splib07")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    import spectral_proposition_engine as SPE
    before = hashlib.sha256(args.library.read_bytes()).hexdigest()
    library = json.loads(args.library.read_text(encoding="utf-8"))
    repository = SPE.OfficialRecordRepository(args.cards_dir, args.usgs_dir)
    result = evaluate_case(library, repository)
    after = hashlib.sha256(args.library.read_bytes()).hexdigest()
    if before != after:
        raise RuntimeError("main library changed during IMt-1 evaluation")
    result["summary"]["library_sha256"] = before
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    for name, value in result.items():
        (out / f"{name}.json").write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(result["summary"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
