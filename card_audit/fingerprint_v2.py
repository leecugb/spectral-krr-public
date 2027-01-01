#!/usr/bin/env python3
"""Case-informed fingerprint extraction v2 (derived/read-only candidate).

v1 raw points remain authoritative and unchanged. v2 adds type-appropriate,
recomputable evidence without re-deriving or moving human-adjudicated endpoints:
- band/peak: endpoint-linear continuum, CR points and existing geometry functions
- edge: transition geometry, never a band-depth surrogate
- ratio: persistent component UIDs, then measured depths from those same parts
- unresolved/region/other types: raw evidence only, no invented scalar geometry
"""
import argparse
import collections
import hashlib
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from B033_geometry import band_geometry, edge_transition_geometry, peak_geometry_endpoint_cr
from build_feature_fingerprints import canonical, make_part
from visual_semantics import composite_structure, single_band_structure

ALGORITHM = "endpoint_bounded_measured_v2"


def _geometry_center(feature, left, right):
    vector = feature.get("vector") or {}
    center = feature.get("wavelength")
    if not isinstance(center, (int, float)) or isinstance(center, bool) or not math.isfinite(center):
        center = vector.get("center")
    if not isinstance(center, (int, float)) or isinstance(center, bool) or not math.isfinite(center):
        center = (left + right) / 2
    return center


def _cr_profile(x, y, left, right):
    """Return sample indices, continuum and CR arrays on the exact snapped endpoints."""
    li = min(range(len(x)), key=lambda i: abs(x[i] - left))
    ri = min(range(len(x)), key=lambda i: abs(x[i] - right))
    if li > ri:
        li, ri = ri, li
    indices, continuum, cr = [], [], []
    for i in range(li, ri + 1):
        value = y[i]
        if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value) or value <= -1e30:
            continue
        indices.append(i)
        fraction = (x[i] - x[li]) / max(x[ri] - x[li], 1e-12)
        base = y[li] + fraction * (y[ri] - y[li])
        if not math.isfinite(base) or base <= 0:
            raise ValueError("non-positive continuum")
        continuum.append(base)
        cr.append(value / base)
    return indices, continuum, cr


def make_part_v2(feature, card, role="interval", source_uid=None, sample_features=None, allow_declared_interval=False):
    """Build a v2 part while preserving every v1 field and raw point exactly."""
    base, error = make_part(feature, card, role=role, source_uid=source_uid, allow_declared_interval=allow_declared_interval)
    if error:
        return None, error
    part = dict(base)
    part["algorithm"] = ALGORITHM
    kind = feature.get("feature_type")
    if kind == "peak":
        legacy_fallback = part.get("endpoint_source") == "half_width"
        part["interval_provisional"] = legacy_fallback
        if legacy_fallback:
            part["interval_note"] = "legacy half-height flanks used as a fallback; not a human-approved full fingerprint interval"
    status = feature.get("status")
    if kind in {"band", "peak"} and status in {"ok", "excluded_sample"}:
        curve = card["spectra"][part["curve"]]
        x, y = curve["x"], curve["y"]
        center = _geometry_center(feature, part["left"], part["right"])
        if kind == "band":
            try:
                geometry = band_geometry(x, y, center, part["left"], part["right"])
            except ValueError as error:
                part["geometry_status"] = "unresolved"
                part["geometry_error"] = str(error)
                geometry = None
        else:
            try:
                geometry = peak_geometry_endpoint_cr(x, y, center, part["left"], part["right"])
            except ValueError as error:
                part["geometry_status"] = "unresolved"
                part["geometry_error"] = str(error)
                geometry = None
        if geometry is None:
            part.pop("sha256", None)
            part["sha256"] = hashlib.sha256(canonical(part).encode("utf-8")).hexdigest()
            return part, None
        indices, continuum, cr = _cr_profile(x, y, part["left"], part["right"])
        part["geometry"] = geometry
        part["cr_points"] = [[x[i], value] for i, value in zip(indices, cr)]
        part["cr_definition"] = "reflectance/linear_endpoint_continuum"
        if kind == "band":
            part["band_structure"] = single_band_structure(feature, part, geometry)
        part["geometry_status"] = "reference_only" if status == "excluded_sample" else "measured"
    elif kind in {"edge", "transmission_edge", "inflection"} and status in {"ok", "excluded_sample"}:
        curve = card["spectra"][part["curve"]]
        center = _geometry_center(feature, part["left"], part["right"])
        try:
            part["geometry"] = edge_transition_geometry(curve["x"], curve["y"], center, part["left"], part["right"])
        except ValueError as error:
            part["geometry_status"] = "unresolved"
            part["geometry_error"] = str(error)
        else:
            part["geometry_status"] = "reference_only" if status == "excluded_sample" else "measured"
    else:
        part["geometry_status"] = "not_applicable" if kind not in {"band", "peak", "edge", "transmission_edge", "inflection"} else "unresolved"
        if kind == "feature_region" and sample_features is not None:
            part["composite_structure"] = composite_structure(feature, sample_features)
    part.pop("sha256", None)
    part["sha256"] = hashlib.sha256(canonical(part).encode("utf-8")).hexdigest()
    return part, None


def _components_by_uid(sample_features):
    return {feature["uid"]: feature for feature in sample_features}


def ratio_components(feature, sample_features):
    """Resolve ratio components by persistent UID before any wavelength fallback."""
    by_uid = _components_by_uid(sample_features)
    existing = (feature.get("spectral_fingerprint") or {}).get("parts") or []
    ordered = []
    for role in ("depth_a", "depth_b"):
        part = next((p for p in existing if p.get("role") == role and p.get("source_uid") in by_uid), None)
        if part:
            ordered.append(by_uid[part["source_uid"]])
    if len(ordered) == 2:
        return ordered
    vector = feature.get("vector") or {}
    component_uids = vector.get("component_uids") or feature.get("component_uids") or []
    if len(component_uids) == 2 and all(uid in by_uid for uid in component_uids):
        return [by_uid[uid] for uid in component_uids]
    pair = vector.get("pair") or feature.get("interval") or []
    if len(pair) != 2:
        return []
    bands = [f for f in sample_features if f.get("feature_type") == "band" and isinstance(f.get("wavelength"), (int, float))]
    components = []
    for target in pair:
        matches = [f for f in bands if f["wavelength"] == target]
        if len(matches) != 1:
            return []
        components.append(matches[0])
    return components


def build_feature_fingerprint_v2(feature, sample_features, card):
    if feature.get("feature_type") == "ratio":
        components = ratio_components(feature, sample_features)
        if len(components) != 2:
            return {"status": "unavailable", "reason": "missing_ratio_components", "source_card_sha256": card["sha256"], "parts": []}
        parts = []
        depths = []
        for component, role in zip(components, ("depth_a", "depth_b")):
            part, error = make_part_v2(component, card, role=role, source_uid=component["uid"])
            if error:
                return {"status": "unavailable", "reason": "component_" + error, "source_card_sha256": card["sha256"], "parts": []}
            geometry = part.get("geometry") or {}
            if not isinstance(geometry.get("cr_depth"), (int, float)):
                return {"status": "unavailable", "reason": "component_geometry_unresolved", "source_card_sha256": card["sha256"], "parts": []}
            parts.append(part)
            depths.append(geometry["cr_depth"])
        if depths[0] == 0:
            return {"status": "unavailable", "reason": "zero_ratio_denominator", "source_card_sha256": card["sha256"], "parts": []}
        measurement = {"method": "band_depth_ratio", "component_uids": [c["uid"] for c in components],
                       "depth_a": depths[0], "depth_b": depths[1], "ratio_measured": depths[1] / depths[0]}
        return {"status": "recorded", "reason": None, "source_card_sha256": card["sha256"], "parts": parts, "measurement": measurement}
    existing_parts = (feature.get("spectral_fingerprint") or {}).get("parts") or []
    allow_declared = (feature.get("feature_type") == "feature_region" and len(existing_parts) == 1
                      and existing_parts[0].get("endpoint_source") == "declared_interval")
    part, error = make_part_v2(feature, card, sample_features=sample_features, allow_declared_interval=allow_declared)
    if error:
        return {"status": "unavailable", "reason": error, "source_card_sha256": card["sha256"], "parts": []}
    return {"status": "recorded", "reason": None, "source_card_sha256": card["sha256"], "parts": [part]}


def shared_endpoint_links(sample_features, card):
    """Derived adjacency between resolved bands; never creates a composite parent."""
    parts = {}
    for feature in sample_features:
        if feature.get("feature_type") != "band" or feature.get("status") != "ok":
            continue
        part, error = make_part_v2(feature, card)
        if not error and (part.get("band_structure") or {}).get("resolved"):
            parts[feature["uid"]] = part
    ordered = sorted(parts.items(), key=lambda item: item[1]["geometry"]["cr_band_pos"])
    links = []
    for (uid_a, a), (uid_b, b) in zip(ordered, ordered[1:]):
        if abs(a["right"] - b["left"]) > 1e-9:
            continue
        curve = card["spectra"][a["curve"]]
        x, y = curve["x"], curve["y"]
        index = min(range(len(x)), key=lambda i: abs(x[i] - a["right"]))
        local_max = (index == 0 or y[index - 1] <= y[index] + 1e-4) and (index == len(y) - 1 or y[index + 1] <= y[index] + 1e-4)
        links.append({"left_uid": uid_a, "right_uid": uid_b, "shared_wavelength": a["right"],
                      "left_cr_center": a["geometry"]["cr_band_pos"], "right_cr_center": b["geometry"]["cr_band_pos"],
                      "shared_raw_reflectance": y[index], "shared_is_local_max": local_max,
                      "morphology": "resolved_doublet" if local_max else "shared_boundary",
                      "parent_created": False})
    return links


def _card_for(entry, root, status):
    card_name = next((item["card"] for item in status["cards"] if item["entry"] == entry), None)
    if not card_name:
        return None
    path = root / "sample_parse_cards_20261022" / "sample_parse_cards" / card_name
    if not path.is_file():
        return None
    from adjudication_common import json_variable
    text = path.read_text(encoding="utf-8")
    return {"sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "spectra": json_variable(text, "SPECTRA"), "handles": json_variable(text, "HANDLES")}


def preview(root, output):
    library = json.loads((root / "sample_parse_library.json").read_text(encoding="utf-8"))
    status = json.loads((Path(__file__).resolve().parent / "semantic_reaudit_v2" / "status.json").read_text(encoding="utf-8"))
    counts = collections.Counter()
    ratio_deltas = []
    raw_mismatches = []
    examples = {}
    shared_link_total = 0
    for sample in library["samples"]:
        card = _card_for(sample["entry"], root, status)
        if card is None:
            counts["card_missing"] += 1
            continue
        sample_links = shared_endpoint_links(sample.get("features", []), card)
        shared_link_total += len(sample_links)
        for feature in sample.get("features", []):
            fingerprint = build_feature_fingerprint_v2(feature, sample["features"], card)
            counts[fingerprint["status"]] += 1
            if fingerprint["status"] != "recorded":
                continue
            for old, new in zip((feature.get("spectral_fingerprint") or {}).get("parts") or [], fingerprint["parts"]):
                if old.get("points") != new.get("points") or old.get("left") != new.get("left") or old.get("right") != new.get("right"):
                    raw_mismatches.append({"entry": sample["entry"], "uid": feature["uid"]})
            if feature.get("feature_type") == "ratio":
                old_ratio = (feature.get("vector") or {}).get("ratio_measured")
                new_ratio = fingerprint["measurement"]["ratio_measured"]
                if isinstance(old_ratio, (int, float)):
                    ratio_deltas.append(abs(new_ratio - old_ratio))
            if sample["entry"] in {"BHVO-2F+4%_Chloroform", "Goethite_Thin_Film WS222", "Cadmium_orange#1 (dk) GDS781", "Vermiculite GDS911 expanded", "Cadmium_yellow_#6 med GDS788", "Epidote GDS301 75-150um"}:
                examples.setdefault(sample["entry"], {})[feature["uid"]] = {
                    "type": feature.get("feature_type"), "status": fingerprint["status"],
                    "parts": [{"left": p["left"], "right": p["right"], "point_count": p["point_count"],
                               "cr_points": len(p.get("cr_points") or []), "geometry_status": p.get("geometry_status"),
                               "source_uid": p.get("source_uid")} for p in fingerprint["parts"]],
                    **({"measurement": fingerprint["measurement"]} if "measurement" in fingerprint else {}),
                }
        if sample["entry"] == "Epidote GDS301 75-150um":
            examples.setdefault(sample["entry"], {})["_shared_endpoint_links"] = sample_links
    report = {"algorithm": ALGORITHM, "features": sum(counts.values()), "status": dict(counts),
              "raw_point_or_endpoint_mismatches": len(raw_mismatches), "raw_mismatch_examples": raw_mismatches[:10],
              "ratio_recomputed": len(ratio_deltas), "ratio_max_abs_delta": max(ratio_deltas, default=None),
              "shared_endpoint_links": shared_link_total,
              "examples": examples, "production_write": False}
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "examples"}, ensure_ascii=True, indent=2))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parents[1] / "reports" / "fingerprint_v2_preview.json")
    args = parser.parse_args()
    preview(args.root.resolve(), args.output)


if __name__ == "__main__":
    main()
