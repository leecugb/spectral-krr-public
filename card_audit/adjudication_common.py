#!/usr/bin/env python3
"""Shared identity, baseline, and provenance helpers for expert adjudication."""
import copy
import hashlib
import json
import math
import re


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def export_payload_sha256(payload):
    """Canonical server-side digest of an exported verdict payload.

    The client-supplied ``original_export_sha256`` field is excluded so a caller
    can never steer duplicate-export detection by varying that claim.
    """
    data = copy.deepcopy(payload)
    if isinstance(data, dict):
        data.pop("original_export_sha256", None)
    return hashlib.sha256(canonical(data).encode("utf-8")).hexdigest()


def js_json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def json_variable(text, name):
    marker = "var " + name + " = "
    start = text.find(marker)
    if start < 0:
        raise ValueError(f"missing card variable: {name}")
    value, _ = json.JSONDecoder().raw_decode(text[start + len(marker):])
    return value


def drop_json_variable(text, name):
    marker = "var " + name + " = "
    start = text.find(marker)
    if start < 0:
        return text
    _, end = json.JSONDecoder().raw_decode(text[start + len(marker):])
    stop = start + len(marker) + end
    if text[stop:stop + 1] != ";":
        raise ValueError(f"card variable has no terminating semicolon: {name}")
    stop += 1
    if text[stop:stop + 1] == "\n":
        stop += 1
    return text[:start] + text[stop:]


def sample_sha256(sample):
    return hashlib.sha256(canonical(sample).encode("utf-8")).hexdigest()


def card_payload_sha256(text):
    payload = {
        "spectra": json_variable(text, "SPECTRA"),
        "handles": json_variable(text, "HANDLES"),
        "bounds": json_variable(text, "BOUNDS"),
        "rows": re.findall(r'<tr data-fk="[^"]+"[^>]*>.*?</tr>', text, re.S),
        "sentences": re.findall(r'<div class="sent"[^>]*>.*?</div>', text, re.S),
    }
    return hashlib.sha256(canonical(payload).encode("utf-8")).hexdigest()


def ensure_feature_region_handles(sample, handles, spectra):
    """Derive missing region endpoints from recorded single-part fingerprints.

    Existing handles are never changed. Multi-part regions stay unresolved because
    choosing one curve or merging components would be a new scientific decision.
    """
    created = []
    for feature in sample.get("features", []):
        uid = feature["uid"]
        if feature.get("feature_type") != "feature_region" or feature.get("polarity") != "present" or uid in handles:
            continue
        fingerprint = feature.get("spectral_fingerprint") or {}
        parts = fingerprint.get("parts") or []
        if fingerprint.get("status") != "recorded" or len(parts) != 1:
            continue
        part = parts[0]
        curve_index = part.get("curve")
        left, right = part.get("left"), part.get("right")
        if (not isinstance(curve_index, int) or isinstance(curve_index, bool)
                or not 0 <= curve_index < len(spectra)):
            continue
        curve = spectra[curve_index]
        if part.get("sensor") != curve.get("sensor"):
            continue
        x = curve.get("x") or []
        if (not isinstance(left, (int, float)) or isinstance(left, bool)
                or not isinstance(right, (int, float)) or isinstance(right, bool)
                or not math.isfinite(left) or not math.isfinite(right) or not left < right):
            continue
        if len(x) < 2:
            continue
        if left < x[0]:
            if x[0] - left > 1e-5:
                continue
            left = x[0]
        if right > x[-1]:
            if right - x[-1] > 1e-5:
                continue
            right = x[-1]
        left_index = min(range(len(x)), key=lambda index: abs(x[index] - left))
        right_index = min(range(len(x)), key=lambda index: abs(x[index] - right))
        if left_index >= right_index:
            continue
        handles[uid] = {"curve": curve_index, "L": left, "R": right,
                        "draggable": feature.get("status") not in {"no_spectrum_coverage", "excluded_sample"},
                        "status": feature["status"], "derived_from_fingerprint": True}
        created.append(uid)
    return created


def ensure_peak_handles(sample, handles, spectra):
    """Derive missing editable peak endpoints from one recorded fingerprint part."""
    created = []
    for feature in sample.get("features", []):
        uid = feature["uid"]
        if feature.get("feature_type") != "peak" or feature.get("status") != "ok" or uid in handles or feature.get("fingerprint_available") is False:
            continue
        fingerprint = feature.get("spectral_fingerprint") or {}
        parts = fingerprint.get("parts") or []
        if fingerprint.get("status") != "recorded" or len(parts) != 1:
            continue
        part = parts[0]
        curve_index = part.get("curve")
        left, right = part.get("left"), part.get("right")
        if (not isinstance(curve_index, int) or isinstance(curve_index, bool) or not 0 <= curve_index < len(spectra)):
            continue
        curve = spectra[curve_index]
        x = curve.get("x") or []
        if part.get("sensor") != curve.get("sensor") or len(x) < 2:
            continue
        if (not isinstance(left, (int, float)) or isinstance(left, bool) or not isinstance(right, (int, float)) or isinstance(right, bool)
                or not math.isfinite(left) or not math.isfinite(right) or not left < right):
            continue
        if left < x[0]:
            if x[0] - left > 1e-5:
                continue
            left = x[0]
        if right > x[-1]:
            if right - x[-1] > 1e-5:
                continue
            right = x[-1]
        left_index = min(range(len(x)), key=lambda index: abs(x[index] - left))
        right_index = min(range(len(x)), key=lambda index: abs(x[index] - right))
        if left_index >= right_index:
            continue
        vector = feature.get("vector") or {}
        center = feature.get("wavelength") if isinstance(feature.get("wavelength"), (int, float)) else vector.get("center")
        if not isinstance(center, (int, float)) or not math.isfinite(center):
            center = (left + right) / 2
        handle = {"curve": curve_index, "L": left, "R": right, "wl": center, "draggable": True, "status": "ok", "derived_from_fingerprint": True}
        if isinstance(vector.get("peak_pos"), (int, float)) and math.isfinite(vector["peak_pos"]):
            handle["bp"] = vector["peak_pos"]
        handles[uid] = handle
        created.append(uid)
    return created


def ensure_edge_handles(sample, handles, spectra):
    """Derive missing editable edge endpoints from one recorded fingerprint part."""
    created = []
    for feature in sample.get("features", []):
        uid = feature["uid"]
        if feature.get("feature_type") not in {"edge", "transmission_edge", "inflection"} or feature.get("status") != "ok" or uid in handles or feature.get("fingerprint_available") is False:
            continue
        fingerprint = feature.get("spectral_fingerprint") or {}
        parts = fingerprint.get("parts") or []
        if fingerprint.get("status") != "recorded" or len(parts) != 1:
            continue
        part = parts[0]
        curve_index = part.get("curve")
        left, right = part.get("left"), part.get("right")
        if (not isinstance(curve_index, int) or isinstance(curve_index, bool) or not 0 <= curve_index < len(spectra)):
            continue
        curve = spectra[curve_index]
        x = curve.get("x") or []
        if part.get("sensor") != curve.get("sensor") or len(x) < 2:
            continue
        if (not isinstance(left, (int, float)) or isinstance(left, bool) or not isinstance(right, (int, float)) or isinstance(right, bool)
                or not math.isfinite(left) or not math.isfinite(right) or not left < right):
            continue
        if left < x[0]:
            if x[0] - left > 1e-5:
                continue
            left = x[0]
        if right > x[-1]:
            if right - x[-1] > 1e-5:
                continue
            right = x[-1]
        left_index = min(range(len(x)), key=lambda index: abs(x[index] - left))
        right_index = min(range(len(x)), key=lambda index: abs(x[index] - right))
        if left_index >= right_index:
            continue
        vector = feature.get("vector") or {}
        center = feature.get("wavelength") if isinstance(feature.get("wavelength"), (int, float)) else vector.get("center")
        if not isinstance(center, (int, float)) or not math.isfinite(center):
            center = (left + right) / 2
        handles[uid] = {"curve": curve_index, "L": left, "R": right, "wl": center, "draggable": True, "status": "ok", "derived_from_fingerprint": True}
        created.append(uid)
    return created


def ensure_other_interval_handles(sample, handles, spectra):
    """Derive handles for remaining non-ratio types with one recorded interval part."""
    created = []
    for feature in sample.get("features", []):
        uid = feature["uid"]
        if feature.get("feature_type") in {"band", "feature_region", "peak", "edge", "transmission_edge", "inflection", "ratio"} or uid in handles:
            continue
        if feature.get("fingerprint_available") is False:
            continue
        fingerprint = feature.get("spectral_fingerprint") or {}
        parts = fingerprint.get("parts") or []
        if fingerprint.get("status") != "recorded" or len(parts) != 1:
            continue
        part = parts[0]
        curve_index = part.get("curve")
        left, right = part.get("left"), part.get("right")
        if not isinstance(curve_index, int) or isinstance(curve_index, bool) or not 0 <= curve_index < len(spectra):
            continue
        curve = spectra[curve_index]
        x = curve.get("x") or []
        if part.get("sensor") != curve.get("sensor") or len(x) < 2:
            continue
        if (not isinstance(left, (int, float)) or isinstance(left, bool) or not isinstance(right, (int, float)) or isinstance(right, bool)
                or not math.isfinite(left) or not math.isfinite(right) or not left < right):
            continue
        if left < x[0]:
            if x[0] - left > 1e-5:
                continue
            left = x[0]
        if right > x[-1]:
            if right - x[-1] > 1e-5:
                continue
            right = x[-1]
        left_index = min(range(len(x)), key=lambda index: abs(x[index] - left))
        right_index = min(range(len(x)), key=lambda index: abs(x[index] - right))
        if left_index >= right_index:
            continue
        center = feature.get("wavelength")
        if not isinstance(center, (int, float)) or not math.isfinite(center):
            center = (left + right) / 2
        status = feature.get("status") or "geometry_unresolved"
        handles[uid] = {"curve": curve_index, "L": left, "R": right, "wl": center,
                        "draggable": status not in {"no_spectrum_coverage", "excluded_sample"},
                        "status": status, "derived_from_fingerprint": True}
        created.append(uid)
    return created


def endpoint_capabilities(sample, handles):
    features = {feature["uid"]: feature for feature in sample["features"]}
    capabilities = {}
    for uid, handle in handles.items():
        feature = features.get(uid)
        editable = False
        reason = "missing_feature"
        if feature is None:
            pass
        elif handle.get("draggable") is not True:
            reason = "fixed_endpoint"
        elif feature.get("status") == "no_spectrum_coverage":
            reason = "no_usable_spectrum"
        elif feature.get("status") == "excluded_sample":
            if feature.get("feature_type") == "band" and handle.get("draggable") is True and (feature.get("spectral_fingerprint") or {}).get("status") == "recorded":
                editable, reason = True, "excluded_sample_reference_only"
            else:
                reason = "excluded_sample_requires_reference_review"
        elif feature.get("polarity") != "present":
            reason = "absence_or_negative_geometry_requires_structured_review"
        else:
            vector = feature.get("vector") or {}
            method = vector.get("method")
            if feature.get("feature_type") == "band":
                if feature.get("geometry_profile") == "raw_slope_break_absorption_superposition_v1":
                    editable, reason = False, "adjudicated_slope_break_superposition_not_generic_band_edit"
                elif feature.get("status") == "ok" and method == "endpoint_windows":
                    editable, reason = True, ""
                elif feature.get("status") == "geometry_unresolved" and not vector:
                    editable, reason = True, "provisional_geometry"
                else:
                    reason = "unsupported_band_geometry:" + str(method)
            elif feature.get("feature_type") == "peak":
                if feature.get("geometry_profile") in {"fingerprint_truncated_CR_shoulder_morphology_v1", "fingerprint_endpoint_linear_CR_shoulder_morphology_v1"}:
                    editable, reason = False, "adjudicated_shoulder_morphology_not_generic_peak_edit"
                elif feature.get("status") == "ok" and method == "peak":
                    editable, reason = True, ""
                elif feature.get("status") == "geometry_unresolved" and not vector:
                    editable, reason = True, "provisional_geometry"
                else:
                    reason = "unsupported_peak_geometry:" + str(method)
            elif feature.get("feature_type") in {"edge", "transmission_edge", "inflection"}:
                if feature.get("status") == "ok" and method == "edge_transition":
                    editable, reason = True, ""
                elif feature.get("status") == "geometry_unresolved" and not vector:
                    editable, reason = True, "provisional_geometry"
                else:
                    reason = "unsupported_edge_geometry:" + str(method)
            elif feature.get("feature_type") == "feature_region":
                fingerprint = feature.get("spectral_fingerprint") or {}
                if fingerprint.get("status") != "recorded" or not fingerprint.get("parts"):
                    reason = "missing_recorded_fingerprint"
                elif feature.get("status") in {"ok", "geometry_unresolved"}:
                    editable = True
                    reason = "provisional_geometry" if feature.get("status") == "geometry_unresolved" else ""
            elif feature.get("feature_type") in {"upturn", "downturn", "flat_region", "saturation", "reflectance_feature"}:
                fingerprint = feature.get("spectral_fingerprint") or {}
                if fingerprint.get("status") != "recorded" or len(fingerprint.get("parts") or []) != 1:
                    reason = "missing_recorded_fingerprint"
                elif feature.get("status") in {"ok", "geometry_unresolved"}:
                    editable = True
                    reason = "provisional_geometry" if feature.get("status") == "geometry_unresolved" else ""
            else:
                reason = "unsupported_feature_type:" + str(feature.get("feature_type"))
        capabilities[uid] = {"editable": editable, "reason": reason}
    return capabilities


def review_baseline(sample, ledger_rows, card_text, source_change_id, sample_review=None, source_export_revision=None):
    if source_export_revision is None:
        try:
            source_export_revision = json_variable(card_text, "REVIEW_BASELINE").get("source_export_revision", 0)
        except (ValueError, json.JSONDecodeError):
            source_export_revision = 0
    ledger = {
        (row["entry"], row["uid"]): row
        for row in ledger_rows
        if row["entry"] == sample["entry"]
    }
    features = {}
    for feature in sample["features"]:
        row = ledger.get((sample["entry"], feature["uid"]), {})
        features[feature["uid"]] = {
            "verdict": row.get("verdict") or "pending",
            "rationale": row.get("note") or "",
        }
    review = sample_review or {}
    return {
        "source_change_id": source_change_id,
        "source_export_revision": int(source_export_revision),
        "sample_sha256": sample_sha256(sample),
        "card_payload_sha256": card_payload_sha256(card_text),
        "sample": {
            "verdict": review.get("verdict") or "pending",
            "reviewer": review.get("reviewer") or "",
            "rationale": review.get("rationale") or review.get("note") or "",
            "confidence": review.get("confidence") or "not_assessed",
            "evidence_refs": copy.deepcopy(review.get("evidence_refs") or []),
            "reviewed_at": review.get("reviewed_at") or "",
        },
        "features": features,
    }


def event_sha256(event):
    payload = {key: value for key, value in event.items() if key != "event_sha256"}
    return hashlib.sha256(canonical(payload).encode("utf-8")).hexdigest()


def validate_journal(journal):
    if journal.get("format") != 1 or not isinstance(journal.get("events"), list):
        raise ValueError("invalid expert adjudication journal")
    events = journal["events"]
    if journal.get("revision") != len(events):
        raise ValueError("journal revision does not match event count")
    previous_id = None
    previous_hash = None
    for index, event in enumerate(events, 1):
        if event.get("revision") != index or event.get("parent_event_id") != previous_id:
            raise ValueError(f"journal event chain is not contiguous at revision {index}")
        if event.get("previous_event_sha256") != previous_hash:
            raise ValueError(f"journal event parent hash mismatch at revision {index}")
        if event.get("event_sha256") != event_sha256(event):
            raise ValueError(f"journal event hash mismatch at revision {index}")
        previous_id = event.get("event_id")
        previous_hash = event.get("event_sha256")
    if journal.get("previous_event_sha256") != previous_hash:
        raise ValueError("journal head hash mismatch")
    return events[-1] if events else None
