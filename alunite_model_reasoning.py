#!/usr/bin/env python3
"""Attach frozen alunite candidate models to typed reasoning without promotion.

The attachment is deliberately compact and read-only.  It exposes evidence type,
model identifiability and grouped validation to each relevant card while leaving
spectral evaluation.state and H_state unchanged.
"""
from functools import lru_cache
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
V3 = ROOT / "reports" / "alunite-fixed-endpoint-v3"
V4 = ROOT / "reports" / "alunite-fixed-endpoint-v4"
USER = ROOT / "reports" / "alunite-user-table-model-v2"

ENTRY_TO_SAMPLE = {
    "Alunite GDS82 Na82": "GDS82",
    "Alunite GDS83 Na63": "GDS83",
    "Alunite GDS84 Na03": "GDS84",
    "Alunite GDS95 Na Syn (150C)": "GDS95",
    "Alunite GDS96 K  Syn (250C)": "GDS96",
    "Alunite GDS97 K Syn (150C)": "GDS97",
    "Alunite RES-2 K Syn (450C) RES-2": "RES-2",
    "Alunite RES-3 Na Syn (450C)": "RES-3",
    "Alunite RES-4 Na Syn (300C)": "RES-4",
    "Alunite RES-9 Summitv (400C)": "RES-9",
    "Alunite RES10 NA56% Syn 450C": "RES10",
    "Alunite RES12 NA78% Syn 450C": "RES12",
    "Alunite0.35K+.65Na CU91-217H": "CU91-217H",
    "Alunite0.66K+.34Na CU91-217A": "CU91-217A",
    "Alunite0.73K+.27Na CU91-217D": "CU91-217D",
}


def _read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _inputs():
    return {
        "measured_evidence": _read(V4 / "measured_composition_evidence.json"),
        "measured_models": _read(V4 / "measured_composition_candidates.json"),
        "user_records": _read(USER / "user_table_records.json"),
        "user_models": _read(USER / "user_table_candidates.json"),
        "label_models": _read(V3 / "composition_candidates.json"),
        "temperature": _read(V3 / "temperature_observations.json"),
    }


def _summary(row):
    return {
        "model_id": row["model_id"],
        "band_key": row["band_key"],
        "parameter": row["parameter"],
        "subset": row.get("subset"),
        "state": row.get("state"),
        "evidence_types": row.get("evidence_types", []),
        "n": row.get("n"),
        "specimen_groups": row.get("specimen_groups", []),
        "fit_state": (row.get("fit") or {}).get("state"),
        "R2": (row.get("fit") or {}).get("r2"),
        "fit_RMSE": (row.get("fit") or {}).get("rmse"),
        "LOO_RMSE": (row.get("loo") or {}).get("rmse"),
        "group_holdout_RMSE": (row.get("leave_groups_out") or {}).get("rmse"),
        "independent_external_validation": False,
        "automatic_composition_inversion_allowed": False,
        "writeback_eligible": False,
    }


def candidate_context(entry):
    """Return only model evidence relevant to one current parse-card entry."""
    sample_id = ENTRY_TO_SAMPLE.get(entry)
    if sample_id is None:
        return None
    data = _inputs()
    user_records = [row for row in data["user_records"] if row["sample_id"] == sample_id]
    measured_records = [row for row in data["measured_evidence"] if row["sample_id"] == sample_id]
    user_groups = {row["specimen_group"] for row in user_records}
    measured_groups = {row["specimen_group"] for row in measured_records}
    models = []
    for row in data["user_models"]:
        if row["parameter"] == "raw_center_nm" and "one_per_group" in row["model_id"] and user_groups.intersection(row.get("specimen_groups", [])):
            models.append(_summary(row))
    for row in data["measured_models"]:
        if row["parameter"] == "raw_center_nm" and "one_per_specimen" in row["model_id"] and measured_groups.intersection(row.get("specimen_groups", [])):
            models.append(_summary(row))
    if sample_id in {"RES-2", "RES10", "RES12", "RES-3"}:
        for row in data["label_models"]:
            if row["parameter"] == "raw_center_nm":
                models.append(_summary(row))
    temperature = [
        {
            "band_key": row["band_key"],
            "endmember": row["endmember"],
            "temperature_labels_C": row["temperature_labels_C"],
            "CR_depth": row["values"],
            "qualified_count": row["qualified_count"],
            "observed_direction": row["observed_direction"],
            "independent_temperature_validation": False,
        }
        for row in data["temperature"]
        if row["parameter"] == "CR_depth" and sample_id in row["entries"]
    ]
    if not user_records and not measured_records and not models and not temperature:
        return None
    evidence_types = sorted({
        row["evidence_type"] for row in user_records
    } | {
        row["evidence_class"] for row in measured_records
    })
    return {
        "schema": "alunite-candidate-model-attachment/1.0",
        "entry": entry,
        "sample_id": sample_id,
        "evidence_types": evidence_types,
        "shared_specimen_or_chemistry_groups": sorted(user_groups | measured_groups),
        "multiphase_review": any(row["multiphase_alunite_scope"] for row in measured_records) or any(row["multiphase_review"] for row in user_records),
        "candidate_models": models,
        "temperature_observations": temperature,
        "source_reports": [
            "reports/alunite-fixed-endpoint-v3",
            "reports/alunite-fixed-endpoint-v4",
            "reports/alunite-user-table-model-v2",
        ],
        "scientific_status": "candidate_not_promoted",
        "model_attachment_changes_evaluation_state": False,
        "model_attachment_changes_H_state": False,
        "automatic_Na_or_temperature_inversion_allowed": False,
        "independent_external_validation": False,
        "writeback_eligible": False,
    }
