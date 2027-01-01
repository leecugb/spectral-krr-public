#!/usr/bin/env python3
"""Validation and schema construction for user-created, provisional features."""
import copy
from datetime import datetime
import math

from taxonomy_support import validate_taxonomy, with_attribution


ALLOWED_NEW_FEATURE_KEYS = {
    "uid", "feature_type", "wavelength", "interval", "curve", "semantic",
    "sentence_ids", "created_at", "status",
    "attributions", "attribution_modes", "origin_classes", "clark_origin_classes", "independent_scalar_approved", "reason",
}


def _nearest(x, value):
    return min(range(len(x)), key=lambda index: abs(x[index] - value))


def _finite_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def create_new_features(records, sample, spectra):
    """Return (features, handles, uids), or reject the complete creation batch.

    Existing UIDs are never accepted. New UIDs are sequential from the current
    sample maximum, making client/server creation deterministic and preventing
    an insert operation from silently replacing an existing feature.
    """
    if records in (None, []):
        return [], {}, []
    if not isinstance(records, list) or any(not isinstance(record, dict) for record in records):
        raise ValueError("new_features must be a list of objects")
    numbers = [int(feature["uid"][1:]) for feature in (sample["features"] + sample.get("deleted_features", []))
               if isinstance(feature.get("uid"), str) and feature["uid"].startswith("F") and feature["uid"][1:].isdigit()]
    next_number = max(numbers, default=0) + 1
    sentence_ids = {sentence["id"] for sentence in sample.get("sentences", [])}
    features, handles, uids = [], {}, []
    for offset, record in enumerate(records):
        if set(record) - ALLOWED_NEW_FEATURE_KEYS:
            raise ValueError("unsupported fields in new feature record")
        uid = f"F{next_number + offset:03d}"
        if record.get("uid") != uid:
            raise ValueError(f"new feature UID must be {uid}")
        feature_type = record.get("feature_type")
        if feature_type not in {"band", "feature_region", "peak"}:
            raise ValueError("new rows currently support only native band or feature_region or peak types")
        status = record.get("status")
        if status not in {"geometry_unresolved", "ok"}:
            raise ValueError("user-created features require geometry_unresolved or officially validated ok status")
        curve_index = record.get("curve")
        if not isinstance(curve_index, int) or isinstance(curve_index, bool) or not 0 <= curve_index < len(spectra):
            raise ValueError(f"invalid new-feature curve on {uid}")
        curve = spectra[curve_index]
        if not curve.get("record"):
            raise ValueError(f"new feature requires an official reference record on {uid}")
        x = curve.get("x") or []
        if len(x) < 2:
            raise ValueError(f"new feature curve has insufficient samples on {uid}")
        interval = record.get("interval")
        if not isinstance(interval, list) or len(interval) != 2 or not all(_finite_number(value) for value in interval):
            raise ValueError(f"new feature requires finite [L,R] endpoints on {uid}")
        left, right = interval
        if not left < right or left < x[0] or right > x[-1] or _nearest(x, left) >= _nearest(x, right):
            raise ValueError(f"invalid new-feature endpoint interval on {uid}")
        wavelength = record.get("wavelength")
        if feature_type == "band" and not _finite_number(wavelength):
            raise ValueError(f"new band requires a finite center on {uid}")
        if wavelength is not None and (not _finite_number(wavelength) or not left < wavelength < right):
            raise ValueError(f"new feature center must lie strictly inside its endpoints on {uid}")
        semantic = record.get("semantic")
        if not isinstance(semantic, str) or not semantic.strip():
            raise ValueError(f"new feature semantic is required on {uid}")
        semantic = semantic.strip()
        if "[attribution:" in semantic:
            raise ValueError("new feature attribution requires structured taxonomy fields")
        raw_modes = record.get("attribution_modes")
        if raw_modes is None:
            raw_modes = ["and"] if record.get("attributions") else []
        taxonomy = validate_taxonomy(record.get("attributions") or [], raw_modes, record.get("origin_classes") or [], record.get("clark_origin_classes") or [])
        semantic = with_attribution(semantic, taxonomy["attributions"])
        linked_sentences = record.get("sentence_ids") or []
        if not isinstance(linked_sentences, list) or any(not isinstance(value, str) for value in linked_sentences):
            raise ValueError(f"new feature sentence_ids must be a list on {uid}")
        if len(set(linked_sentences)) != len(linked_sentences) or any(value not in sentence_ids for value in linked_sentences):
            raise ValueError(f"new feature contains unknown or duplicate sentence IDs on {uid}")
        created_at = record.get("created_at")
        if not isinstance(created_at, str):
            raise ValueError(f"new feature created_at is required on {uid}")
        try:
            datetime.fromisoformat(created_at.replace("Z", "+00:00"))
        except ValueError as error:
            raise ValueError(f"invalid new-feature created_at on {uid}") from error
        group = (sample.get("groups") or [""])[0]
        domain_center = wavelength if wavelength is not None else (left + right) / 2
        source = {
            "record": curve["record"],
            "meta_html": curve.get("meta_html") or curve["record"].replace(".txt", ".html"),
            "sensor": curve.get("sensor"),
            "measurement": curve.get("measurement"),
            "wavelength_range": [x[0], x[-1]],
        }
        feature = {
            "entry": sample["entry"],
            "uid": uid,
            "group": group,
            "groups": copy.deepcopy(sample.get("groups") or []),
            "wavelength": wavelength,
            "feature_type": feature_type,
            "spectral_domain": "swir" if domain_center >= 1.0 else "uv_vnir",
            "value_kind": "discrete" if feature_type in {"band", "peak"} else "range_interval",
            "role": "position" if feature_type in {"band", "peak"} else "range",
            "polarity": "present",
            "modifiers": [],
            "interval": [left, right] if feature_type == "feature_region" else None,
            "attributions": [],
            "attribution_modes": [],
            "shift_notes": [],
            "exclusions": [],
            "shape_notes": [],
            "origin_classes": [],
            "sentence_ids": copy.deepcopy(linked_sentences),
            "mention_ids": [],
            "status": status,
            "reason": "user_created; official geometry validated" if status == "ok" else "user_created provisional feature; independent geometry requires adjudication",
            "source": source,
            "vector": {},
            "modifier_scores": {},
            "semantic": semantic,
            "computed_semantic": "geometry_unresolved",
            "creation": {"source": "user_created", "created_at": created_at, "status": "official_geometry_validated" if status == "ok" else "provisional"},
            **taxonomy,
        }
        handle = {
            "curve": curve_index,
            "L": left,
            "R": right,
            "wl": wavelength if wavelength is not None else (left + right) / 2,
            "draggable": True,
            "status": status,
            "user_created": True,
        }
        if "reason" in record:
            if not isinstance(record["reason"], str):
                raise ValueError(f"reason must be a string on {uid}")
            feature["reason"] = record["reason"]
        if "independent_scalar_approved" in record:
            if not isinstance(record["independent_scalar_approved"], bool):
                raise ValueError(f"independent_scalar_approved must be boolean on {uid}")
            feature["independent_scalar_approved"] = record["independent_scalar_approved"]
        features.append(feature)
        handles[uid] = handle
        uids.append(uid)
    return features, handles, uids


def blank_schema_row(fields, feature):
    """Create a CSV/ledger row with no inherited scientific values or verdicts."""
    row = {field: "" for field in fields}
    scalar_fields = {
        "entry", "uid", "group", "wavelength", "spectral_domain", "feature_type",
        "value_kind", "role", "polarity", "status", "reason", "semantic",
        "computed_semantic",
    }
    for field in scalar_fields:
        if field in row:
            value = feature.get(field)
            row[field] = "" if value is None else str(value)
    source = feature.get("source") or {}
    for field in ("record", "sensor", "measurement"):
        if field in row:
            row[field] = str(source.get(field) or "")
    if "sentence_ids" in row:
        row["sentence_ids"] = ";".join(feature.get("sentence_ids") or [])
    if "expert_modifiers" in row:
        row["expert_modifiers"] = ""
    if "expert_attributions" in row:
        row["expert_attributions"] = "|".join(feature.get("attributions") or [])
    if "expert_origin_class" in row:
        row["expert_origin_class"] = "|".join(feature.get("origin_classes") or [])
    if "clark_origin_class" in row:
        row["clark_origin_class"] = "|".join(feature.get("clark_origin_classes") or [])
    if "expert_semantic" in row:
        row["expert_semantic"] = feature["semantic"]
    if "verdict" in row:
        row["verdict"] = "pending"
    return row
