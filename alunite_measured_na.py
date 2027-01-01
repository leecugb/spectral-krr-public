#!/usr/bin/env python3
"""Textual measured Na/K evidence and candidate models for USGS alunite.

This module separates measured Na mole fractions reported in archive prose from
entry/preparation labels and structured oxide tables.  Every model remains a
candidate.  Repeated records share evidence and are grouped by specimen for
validation; multiphase bulk compositions are not promoted to pure endmembers.
"""
import re

import numpy as np

from spectral_modeling.validation import evaluate_model

AA_NA = re.compile(
    r"(?P<na>\d+(?:\.\d+)?)\s*mole\s*%\s*Na"
    r"(?P<between>.{0,140}?atomic\s+absorption(?:\s+analysis)?)",
    re.I | re.S,
)
K_NA = re.compile(r"\b(?P<k>\d+(?:\.\d+)?)\s*mole\s*%\s*K\b", re.I)
BULK_EQUAL = re.compile(
    r"bulk\s+compositional\s+analysis.{0,100}?X\s*Na\s*=\s*(?P<na>\d*\.\d+)",
    re.I | re.S,
)
COMBINED_XNA = re.compile(
    r"combined.{0,140}?(?P<na>\d*\.\d+)\s*X\s*Na\s+composition",
    re.I | re.S,
)
XRF_XNA = re.compile(
    r"XRF\s+analysis\b.{0,220}?(?P<na>\d*\.\d+)\s*X\s*Na",
    re.I | re.S,
)


def _context(text, match, radius=180):
    return " ".join(text[max(0, match.start() - 100):min(len(text), match.end() + radius)].split())


def _specimen_group(name, sample_id):
    if name in {"Alunite0.35K+.65Na_CU91-217H", "Alunite_K-Na_CU91-217H1_LowT"}:
        return "CU91-217H_shared_bulk_specimen"
    return sample_id


def evidence_from_metadata(name, sample_id, sample_description, composition_text):
    """Extract only explicit measured Na/K evidence, never infer it from a name."""
    combined = " ".join((sample_description or "", composition_text or ""))
    match = AA_NA.search(combined)
    if match:
        between = match.group("between")
        k_match = K_NA.search(between)
        evidence_text = _context(combined, match)
        two_phase = "two alunite phases" in evidence_text.lower()
        return {
            "measured_Na_fraction": float(match.group("na")) / 100.0,
            "measured_K_fraction": float(k_match.group("k")) / 100.0 if k_match else None,
            "measurement_method": "atomic_absorption_analysis",
            "evidence_class": "textual_measured_Na_K_mole_fraction",
            "evidence_scope": "bulk_two_alunite_phases" if two_phase else "bulk_alunite_Na_K",
            "multiphase_alunite_scope": two_phase,
            "specimen_group": _specimen_group(name, sample_id),
            "evidence_text": evidence_text,
            "source_is_entry_label_only": False,
            "structured_oxide_table_implied": False,
        }
    match = BULK_EQUAL.search(combined) or XRF_XNA.search(combined) or COMBINED_XNA.search(combined)
    if match:
        evidence_text = _context(combined, match)
        lower = evidence_text.lower()
        xrf = bool(re.search(r"\bXRF\s+analysis\b", composition_text or "", re.I))
        combined_phases = "combined" in lower or "two alunite phases" in lower
        multiple_or_assumption_review = combined_phases or "each alunite phase" in lower
        return {
            "measured_Na_fraction": float(match.group("na")),
            "measured_K_fraction": None,
            "measurement_method": "XRF" if xrf else "bulk_compositional_analysis_method_not_specified",
            "evidence_class": "textual_measured_bulk_XNa",
            "evidence_scope": "combined_multiple_alunite_phases" if combined_phases else "bulk_single_alunite_phase_assumption",
            "multiphase_alunite_scope": multiple_or_assumption_review,
            "specimen_group": _specimen_group(name, sample_id),
            "evidence_text": evidence_text,
            "source_is_entry_label_only": False,
            "structured_oxide_table_implied": False,
        }
    return {
        "measured_Na_fraction": None,
        "measured_K_fraction": None,
        "measurement_method": None,
        "evidence_class": "no_explicit_textual_measurement_detected",
        "evidence_scope": None,
        "multiphase_alunite_scope": None,
        "specimen_group": _specimen_group(name, sample_id),
        "evidence_text": None,
        "source_is_entry_label_only": None,
        "structured_oxide_table_implied": False,
    }


def evidence_rows(measured):
    rows = []
    for row in measured:
        evidence = row.get("measured_composition") or {}
        if evidence.get("measured_Na_fraction") is None:
            continue
        rows.append({
            "name": row["name"],
            "sample_id": row["sample_id"],
            "sensor": row["sensor"],
            "quality": row["quality"],
            "mtype": row["mtype"],
            "file": row["file"],
            "record_sha256": row["record_sha256"],
            "metadata_sha256": row["metadata_sha256"],
            "has_structured_oxide_table": row["has_measured_chemistry_table"],
            "measured_composition": evidence,
            **evidence,
        })
    return rows


def evidence_summary(measured):
    rows = evidence_rows(measured)
    return {
        "records": len(rows),
        "name_groups": len({row["name"] for row in rows}),
        "specimen_groups": len({row["specimen_group"] for row in rows}),
        "names": sorted({row["name"] for row in rows}),
        "methods": dict(sorted(__import__("collections").Counter(row["measurement_method"] for row in rows).items())),
        "multiphase_alunite_records": sum(bool(row["multiphase_alunite_scope"]) for row in rows),
        "independent_chemical_measurements_implied_by_record_count": False,
        "structured_oxide_tables_added": 0,
    }


def _qualified(measurement, parameter):
    if parameter == "raw_center_nm":
        ok = measurement.get("raw_reliable") and not measurement.get("raw_edge_pinned")
    else:
        ok = measurement.get("reliable") and not measurement.get("edge_pinned")
    if parameter == "CR_depth":
        ok = ok and measurement.get("signal_qualified")
    return measurement.get(parameter) if ok else None


def _model(model_id, rows, band, parameter, subset):
    points = []
    for row in rows:
        value = _qualified(row["measurements"][band], parameter)
        evidence = row["measured_composition"]
        if value is not None:
            points.append((row, float(value)))
    base = {
        "model_id": model_id,
        "band_key": band,
        "parameter": parameter,
        "response": "measured_Na_mole_fraction",
        "subset": subset,
        "n": len(points),
        "entries": [row["name"] for row, value in points],
        "record_files": [row["file"] for row, value in points],
        "specimen_groups": [row["measured_composition"]["specimen_group"] for row, value in points],
        "measurement_methods": sorted({row["measured_composition"]["measurement_method"] for row, value in points}),
        "sensors": sorted({row["sensor"] for row, value in points}),
        "measurement_types": sorted({row["mtype"] for row, value in points}),
        "multiphase_record_count": sum(bool(row["measured_composition"]["multiphase_alunite_scope"]) for row, value in points),
        "textual_measurement_not_preparation_label": True,
        "independent_external_validation": False,
        "automatic_composition_inversion_allowed": False,
        "scientific_status": "candidate_not_promoted",
        "writeback_eligible": False,
    }
    groups = [row["measured_composition"]["specimen_group"] for row, value in points]
    if len(points) < 3 or len(set(groups)) < 3:
        return {**base, "state": "not_identifiable_insufficient_points_or_specimen_groups"}
    X = np.asarray([[value, 1.0] for row, value in points], dtype=float)
    y = np.asarray([row["measured_composition"]["measured_Na_fraction"] for row, value in points], dtype=float)
    if len(np.unique(X[:, 0])) < 2:
        return {**base, "state": "not_identifiable_constant_predictor"}
    evaluated = evaluate_model(X, y, groups=groups, bootstrap_reps=5000, seed=20261221)
    return {
        **base,
        "state": evaluated["fit"]["state"],
        "observed_values": y.tolist(),
        "predictor_values": X[:, 0].tolist(),
        **evaluated,
        "validation_grouping": "all_records_of_a_shared_specimen_stay_in_the_same_fold",
        "record_count_is_not_independent_chemical_sample_size": True,
    }


def _one_per_specimen(rows, band, parameter):
    """Deterministic high-resolution sensitivity subset without group overweighting."""
    priority = {"ASDNG": 0, "NIC4": 1, "ASDFR": 2, "BECK": 3}
    selected = {}
    for row in rows:
        if _qualified(row["measurements"][band], parameter) is None:
            continue
        group = row["measured_composition"]["specimen_group"]
        key = (priority.get(row["sensor"], 9), row["quality"], row["file"])
        if group not in selected or key < selected[group][0]:
            selected[group] = (key, row)
    return [value[1] for value in selected.values()]


def build_models(measured):
    """Build all measured-Na candidates without pooling synthetic labels."""
    rows = evidence_rows(measured)
    # Attach measurements after evidence_rows projection.
    by_file = {row["file"]: row for row in measured}
    rows = [{**row, "measurements": by_file[row["file"]]["measurements"]} for row in rows]
    models = []
    for band in ("OH_1.47", "alunite_1.77", "alunite_2.32"):
        for parameter in ("raw_center_nm", "CR_center_nm"):
            models.append(_model(f"measured_Na_all_{band}_{parameter}", rows, band, parameter, "all_textual_measured_Na"))
            one_per_group = _one_per_specimen(rows, band, parameter)
            model = _model(f"measured_Na_one_per_specimen_{band}_{parameter}", one_per_group, band, parameter, "one_record_per_specimen_high_resolution_priority")
            model["record_selection_rule"] = "qualified_ASDNG_then_NIC4_then_ASDFR_then_BECK; deterministic quality/file tie-break"
            models.append(model)
        aa = [row for row in rows if row["measurement_method"] == "atomic_absorption_analysis"]
        models.append(_model(f"measured_Na_atomic_absorption_{band}_raw_center_nm", aa, band, "raw_center_nm", "atomic_absorption_only"))
        for mtype in sorted({row["mtype"] for row in rows}):
            subset = [row for row in rows if row["mtype"] == mtype]
            models.append(_model(f"measured_Na_{mtype}_{band}_CR_depth", subset, band, "CR_depth", f"mtype_{mtype}_only"))
    return models
