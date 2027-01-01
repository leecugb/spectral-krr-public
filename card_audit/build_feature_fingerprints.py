#!/usr/bin/env python3
"""Build endpoint-bounded measured-spectrum fingerprints for every feature."""
import argparse
import collections
import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

CARD_DIR = Path("sample_parse_cards_20261022") / "sample_parse_cards"


def sha_file(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def nearest(values, target):
    lo, hi = 0, len(values) - 1
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if values[mid] < target:
            lo = mid
        else:
            hi = mid
    return hi if values[hi] - target < target - values[lo] else lo


def load_cards(root):
    cards = {}
    for path in (root / CARD_DIR).glob("[0-9][0-9][0-9]_*.html"):
        text = path.read_text(encoding="utf-8")
        entry = re.search(r'<body data-sample="([^"]+)"', text).group(1)
        cards[entry] = {
            "path": path,
            "sha256": sha_file(path),
            "spectra": json.loads(re.search(r"var SPECTRA = (\[.*?\]);", text, re.S).group(1)),
            "handles": json.loads(re.search(r"var HANDLES = (\{.*?\});", text, re.S).group(1)),
        }
    if len(cards) != 415:
        raise ValueError(f"expected 415 cards, found {len(cards)}")
    return cards


def interval_endpoints(feature, handle, allow_declared_interval=False):
    vector = feature.get("vector") or {}
    kind = feature["feature_type"]
    if handle:
        return handle["L"], handle["R"], handle["curve"], "handle"
    if kind in {"band", "feature_region"}:
        if isinstance(vector.get("full_left"), (int, float)) and isinstance(vector.get("full_right"), (int, float)):
            return vector["full_left"], vector["full_right"], None, "full_interval"
    if kind == "feature_region" and isinstance(vector.get("start"), (int, float)) and isinstance(vector.get("end"), (int, float)):
        return vector["start"], vector["end"], None, "start_end"
    if kind in {"edge", "inflection"} and isinstance(vector.get("edge_start"), (int, float)) and isinstance(vector.get("edge_end"), (int, float)):
        return vector["edge_start"], vector["edge_end"], None, "edge_interval"
    if kind == "peak" and isinstance(vector.get("half_left"), (int, float)) and isinstance(vector.get("half_right"), (int, float)):
        return vector["half_left"], vector["half_right"], None, "half_width"
    if kind != "ratio" and isinstance(vector.get("start"), (int, float)) and isinstance(vector.get("end"), (int, float)):
        return vector["start"], vector["end"], None, "start_end"
    if kind == "feature_region" and feature.get("value_kind") == "range_interval" and allow_declared_interval:
        interval = feature.get("interval")
        if isinstance(interval, list) and len(interval) == 2 and all(isinstance(value, (int, float)) for value in interval):
            return interval[0], interval[1], None, "declared_interval"
    return None


def choose_curve(feature, spectra, explicit_curve):
    if explicit_curve is not None:
        return explicit_curve
    source_sensor = (feature.get("source") or {}).get("sensor")
    candidates = [i for i, curve in enumerate(spectra) if not source_sensor or curve.get("sensor") == source_sensor]
    if len(candidates) == 1:
        return candidates[0]
    if len(spectra) == 1:
        return 0
    return None


def make_part(feature, card, role="interval", source_uid=None, allow_declared_interval=False):
    entry = feature["entry"]
    endpoint = interval_endpoints(feature, card["handles"].get(feature["uid"]), allow_declared_interval)
    if not endpoint:
        return None, "missing_endpoints"
    left, right, explicit_curve, endpoint_source = endpoint
    curve_index = choose_curve(feature, card["spectra"], explicit_curve)
    if curve_index is None:
        return None, "ambiguous_curve"
    curve = card["spectra"][curve_index]
    x, y = curve["x"], curve["y"]
    if not x or len(x) != len(y) or not left < right:
        return None, "invalid_interval_or_spectrum"
    li, ri = nearest(x, left), nearest(x, right)
    if li > ri:
        li, ri = ri, li
    points = [[x[i], y[i]] for i in range(li, ri + 1)]
    part = {
        "role": role,
        "source_uid": source_uid,
        "curve": curve_index,
        "sensor": curve.get("sensor"),
        "endpoint_source": endpoint_source,
        "left": left,
        "right": right,
        "index_start": li,
        "index_end": ri,
        "point_count": len(points),
        "points": points,
    }
    part["sha256"] = hashlib.sha256(canonical(part).encode("utf-8")).hexdigest()
    return part, None


def build_feature_fingerprint(feature, sample_features, card):
    if feature["feature_type"] == "ratio":
        pair = (feature.get("vector") or {}).get("pair") or feature.get("interval") or []
        components = [f for f in sample_features if f["feature_type"] == "band" and f.get("wavelength") in pair]
        if len(components) != 2:
            return {"status": "unavailable", "reason": "missing_ratio_components", "source_card_sha256": card["sha256"], "parts": []}
        components.sort(key=lambda f: pair.index(f["wavelength"]))
        parts = []
        for component, role in zip(components, ("depth_a", "depth_b")):
            part, error = make_part(component, card, role=role, source_uid=component["uid"])
            if error:
                return {"status": "unavailable", "reason": "component_" + error, "source_card_sha256": card["sha256"], "parts": []}
            parts.append(part)
        return {"status": "recorded", "reason": None, "source_card_sha256": card["sha256"], "parts": parts}
    part, error = make_part(feature, card)
    if error:
        return {"status": "unavailable", "reason": error, "source_card_sha256": card["sha256"], "parts": []}
    return {"status": "recorded", "reason": None, "source_card_sha256": card["sha256"], "parts": [part]}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--profile", choices=("v1", "v2"), default="v1", help="fingerprint extraction profile; v2 is derived/evidence-rich and opt-in")
    args = parser.parse_args()
    root = args.root
    library_path = root / "sample_parse_library.json"
    library = json.loads(library_path.read_text(encoding="utf-8"))
    cards = load_cards(root)
    stats = collections.Counter()
    by_type = collections.defaultdict(collections.Counter)
    endpoint_sources = collections.Counter()
    total_points = 0
    feature_count = sum(len(sample["features"]) for sample in library["samples"])
    builder = build_feature_fingerprint
    if args.profile == "v2":
        from fingerprint_v2 import build_feature_fingerprint_v2
        builder = build_feature_fingerprint_v2
    ratio_part_count = 0
    recorded_ratio_count = 0
    for sample in library["samples"]:
        card = cards[sample["entry"]]
        for feature in sample["features"]:
            fingerprint = builder(feature, sample["features"], card)
            feature["spectral_fingerprint"] = fingerprint
            stats[fingerprint["status"]] += 1
            by_type[feature["feature_type"]][fingerprint["status"]] += 1
            for part in fingerprint["parts"]:
                endpoint_sources[part["endpoint_source"]] += 1
                total_points += part["point_count"]
            if feature["feature_type"] == "ratio":
                ratio_part_count += len(fingerprint["parts"])
                recorded_ratio_count += fingerprint["status"] == "recorded"
    assert sum(stats.values()) == feature_count, stats
    assert ratio_part_count == 2 * recorded_ratio_count, (ratio_part_count, recorded_ratio_count)
    serialized = json.dumps(library, ensure_ascii=False, indent=1) + "\n"
    before_hash = sha_file(library_path)
    changed = serialized.encode("utf-8") != library_path.read_bytes()
    report = {
        "mode": "applied" if args.apply else "dry-run",
        "profile": args.profile,
        "features": sum(stats.values()),
        "status": dict(stats),
        "by_type": {k: dict(v) for k, v in sorted(by_type.items())},
        "endpoint_sources": dict(endpoint_sources),
        "total_points": total_points,
        "ratio_features_recorded": recorded_ratio_count,
        "ratio_parts": ratio_part_count,
        "source_card_sha256_semantics": "historical pre-fingerprint-embedding source-card snapshot; not a current-card hash",
        "library_before_sha256": before_hash,
        "library_after_sha256": hashlib.sha256(serialized.encode("utf-8")).hexdigest(),
        "library_before_bytes": library_path.stat().st_size,
        "library_after_bytes": len(serialized.encode("utf-8")),
        "changed": changed,
        "unchanged_surfaces": ["band_kb", "semantic JSON/CSV", "ledger", "card HTML", "group/index products"],
    }
    if args.apply and changed:
        library_path.write_text(serialized, encoding="utf-8", newline="")
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k not in {"by_type", "endpoint_sources"}}, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
