#!/usr/bin/env python3
"""CRAMM rule-matching layer for the spectral-features analyzer.

Uses optional external CRAMM data (set the CRAMM_DATA environment variable;
otherwise the local cramm_data directory is used).
For each detected band, rule candidates are scored by weighted feature matches;
these are CANDIDATES with evidence, never final assignments.

Also provides reference-spectrum replay (rf77_splib07_1nm.npz) to verify band
positions against rule-marked absorption windows (cross-project consistency).
"""
import json
import os
import sys
from pathlib import Path

import numpy as np

# Optional external extension. Set CRAMM_DATA to a local directory containing
# rf.json and rf77_splib07_1nm.npz; these files are not required for the core
# sentence-evidence replay in inference_reproduction.py.
CRAMM_DATA = Path(os.environ.get("CRAMM_DATA", str(Path(__file__).resolve().parent / "cramm_data"))).expanduser()
CENTER_TOL = 0.02


def load_rules(path=None):
    source = Path(path) if path else CRAMM_DATA / "rf.json"
    if not source.is_file():
        raise FileNotFoundError(f"CRAMM rules not found at {source}; set CRAMM_DATA or call load_rules(path=...)")
    data = json.loads(source.read_text(encoding="utf-8"))
    return data["rf"]


def rule_windows(rule):
    """Absorption windows [L2,R1] and weights for a rule's diagnostic features."""
    out = []
    for feat in rule.get("diagnostic_features", []):
        ep = feat.get("continuum_endpoints")
        if ep and len(ep) == 4:
            out.append({"window": (ep[1], ep[2]), "full": tuple(ep), "weight": feat.get("feature_weight", 0.0)})
    return out


def match_rules(bands, rules=None, tol=CENTER_TOL):
    """Score each CRAMM rule against detected bands (weighted window matches).

    bands: analyzer output list with center/depth/endpoints.
    Returns ranked candidate list with evidence.
    """
    if rules is None:
        rules = load_rules()
    centers = [b["center"] for b in bands if b.get("status") in ("ok", "shoulder_candidate")]
    results = []
    for name, rule in rules.items():
        windows = rule_windows(rule)
        if not windows:
            continue
        total_weight = sum(w["weight"] for w in windows) or 1.0
        matched = []
        score = 0.0
        for w in windows:
            hit = next((c for c in centers if w["window"][0] - tol <= c <= w["window"][1] + tol), None)
            if hit is not None:
                matched.append({"window": w["window"], "band_center": hit, "weight": w["weight"]})
                score += w["weight"]
        if matched:
            coverage = score / total_weight
            missing = [w["window"] for w in windows if w["window"] not in {m["window"] for m in matched}]
            results.append({"rule": name, "weighted_score": round(coverage, 4),
                            "score_semantics": "weighted_window_coverage_not_posterior",
                            "matched_features": matched, "n_matched": len(matched),
                            "n_rule_features": len(windows),
                            "unmatched_windows": missing,
                            "candidate_state": "all_windows_matched_pending_full_rule_fit" if not missing else "partial_window_candidate",
                            "evaluation_scope": "center_window_overlap_only",
                            "negative_features_evaluated": False,
                            "depth_ratio_constraint_evaluated": False,
                            "continuum_fit_and_depth_evaluated": False,
                            "mineral_attribution_accuracy_established": False,
                            "min_weighted_fit_rule": (rule.get("weighted_constraints") or {}).get("min_weighted_fit")})
    results.sort(key=lambda r: -r["weighted_score"])
    return results


def replay_reference_spectra(analyze_fn=None, out_path=None):
    """Replay the 77 CRAMM reference spectra: detected band positions vs rule
    absorption windows (per-rule hit rate). npz loaded with allow_pickle=False."""
    if analyze_fn is None:
        sys.path.insert(0, str(Path(__file__).resolve().parent / "skills/spectral-features"))
        import analyze as A
        analyze_fn = A.analyze
    data = np.load(CRAMM_DATA / "rf77_splib07_1nm.npz", allow_pickle=False)
    grid = data["grid"]
    spectra = data["spectra"]
    labels = [str(v) for v in data["label"]]
    rule_names = [str(v) for v in data["rule"]]
    rules = load_rules()
    rows = []
    for i, label in enumerate(labels):
        rule_name = rule_names[i]
        x = [float(v) for v in grid]
        y = [float(v) for v in spectra[i]]
        try:
            rep = analyze_fn(x, y)
            centers = [b["center"] for b in rep["bands"] if b["status"] == "ok"]
        except Exception:
            centers = []
        rule = rules.get(rule_name)
        windows = rule_windows(rule) if rule else []
        hits = sum(1 for w in windows if any(abs(c - (w["window"][0] + w["window"][1]) / 2) <= (w["window"][1] - w["window"][0]) / 2 + CENTER_TOL for c in centers))
        rows.append({"rule": rule_name, "sample": label, "n_rule_windows": len(windows), "n_detected": len(centers),
                     "windows_hit": hits, "coverage": round(hits / len(windows), 3) if windows else None,
                     "evaluation_scope": "free_detector_centers_vs_rule_windows_only",
                     "full_mica_classifier_executed": False,
                     "mineral_attribution_accuracy_established": False})
    if out_path:
        Path(out_path).write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    return rows


if __name__ == "__main__":
    rows = replay_reference_spectra(out_path=str(Path(__file__).resolve().parent / "cramm_reference_replay.json"))
    valid = [r for r in rows if r["n_rule_windows"]]
    full = sum(1 for r in valid if r["windows_hit"] == r["n_rule_windows"])
    print(f"reference spectra: {len(rows)} | rules with windows: {len(valid)}")
    print(f"fully covered rules: {full}/{len(valid)}")
    cov = [r["coverage"] for r in valid]
    print(f"mean window coverage: {sum(cov)/len(cov):.3f}")
    for r in valid[:12]:
        print(f"  {r['rule'][:32]:32} windows={r['n_rule_windows']} hit={r['windows_hit']} detected={r['n_detected']}")
