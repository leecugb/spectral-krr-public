#!/usr/bin/env python3
"""Knowledge-guided spectral parsing: unified entry point.

Pipeline (KNOWLEDGE_INFERENCE_FRAMEWORK.md):
  observation -> hypothesis (free detection) -> mechanism inference ->
  measurement verification (CR geometry, noise, cross-curve) ->
  knowledge constraints (CRAMM rules + mechanism topics) ->
  conclusion with confidence and a full inference chain per band.

Usage:
  python3 -I knowledge_guided_parse.py --record R.txt --axis A.txt [--out report.json]
  python3 -I knowledge_guided_parse.py --xy two_column.txt [--out report.json]

Every assignment remains a candidate with evidence; expert adjudication is
required before library writeback (separate confirmed workflow).
"""
import argparse, json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "skills/spectral-features"))
import analyze as A
import cramm_rules

# mechanism topics reused from the audit knowledge base
try:
    import mechanism_audit as MA
    KNOWLEDGE_TOPICS = MA.KNOWLEDGE_TOPICS
    KNOWLEDGE_DOCS = MA.KNOWLEDGE_DOCS
except Exception:
    KNOWLEDGE_TOPICS, KNOWLEDGE_DOCS = [], []

try:
    import semantic_layer as SL
except Exception:
    SL = None


def confidence(band):
    """Current two-dimension evidence label (depth and final geometry status).

    Cross-curve consistency and independent review are deliberately reported
    as unevaluated elsewhere; this function is not a five-dimension calibrated
    confidence algebra.
    """
    depth = band["depth"]
    if band["status"] == "noise_level":
        return "not_supported_or_noise"
    if band["status"] == "edge_artifact_candidate":
        return "unresolved"
    if depth >= 0.02 and band["status"] == "ok":
        return "candidate_supported"
    if band["status"] in ("shoulder_candidate",) or depth < 0.02:
        return "candidate_weak"
    return "candidate"


def parse(x, y, use_semantic=True, *, sensor=None, measurement=None, target_record="input",
          exclude_entry=None, fingerprint_policies=None):
    import checked_spectrum_query as CQ
    report = A.analyze(x, y)
    bands = report["bands"]
    cramm = cramm_rules.match_rules(bands)[:5] if (cramm_rules.CRAMM_DATA / "rf.json").is_file() else []
    parsed = []
    for b in bands:
        entry = {
            "band": {"center": b["center"], "raw_band_pos": b.get("raw_band_pos"),
                     "endpoints": b["endpoints"], "depth": b["depth"], "width": b["width"],
                     "type": b["type"], "status": b["status"],
                     "window_sensitive": b.get("window_sensitive")},
            "inference_chain": {
                "observation": f"CR minimum at {b['center']:.4f} µm within [{b['endpoints'][0]:.3f},{b['endpoints'][1]:.3f}]",
                "hypothesis": b["type"] + " detected by " + ("anchored mode" if b.get("requested_center") else "free detection (maxima-bracketed)"),
                "mechanism_inference": b.get("mechanism_candidates") or [],
                "verification": {
                    "depth": b["depth"], "depth_floor_3sigma": report["input_qa"]["depth_floor_3sigma"],
                    "raw_at_endpoint": b.get("raw_at_endpoint"), "cr_at_endpoint": (b.get("status") == "edge_artifact_candidate"),
                    "narrowing": b.get("narrowing"),
                },
                "confidence": confidence(b),
                "unevaluated_dimensions": ["cross_curve_consistency", "independent_second_review"],
            },
            "modifier_candidates": b.get("modifier_candidates"),
            "computed_semantic": b.get("computed_semantic"),
            "fingerprint_points": (b.get("fingerprint") or {}).get("point_count"),
        }
        # semantic knowledge association for the band's mechanism text
        if SL is not None and use_semantic and KNOWLEDGE_DOCS:
            try:
                hits = SL.retrieve(b.get("computed_semantic") or "", KNOWLEDGE_DOCS, top_k=1)
                if hits and hits[0]["score"] >= 0.4:
                    entry["inference_chain"]["knowledge_link"] = {"topic": KNOWLEDGE_TOPICS[hits[0]["index"]],
                                                                  "score": hits[0]["score"]}
            except Exception:
                pass
        parsed.append(entry)
    # attach rule candidates to the report-level conclusion
    conclusion = {
        "n_bands": len(parsed),
        "cramm_candidates": cramm,
        "confidence_distribution": {},
        "notes": [
            "All assignments are candidates with evidence; not final mineral identifications.",
            "Geometry recomputed from the input spectrum; no expert text is required for this parse.",
        ],
    }
    for p in parsed:
        c = p["inference_chain"]["confidence"]
        conclusion["confidence_distribution"][c] = conclusion["confidence_distribution"].get(c, 0) + 1
    checked = CQ.query(x, y, bands, sensor=sensor, measurement=measurement, target_record=target_record,
                       exclude_entry=exclude_entry, policies=fingerprint_policies)
    conclusion["checked_reference_summary"] = CQ.summary(checked)
    return {"input_qa": report["input_qa"], "detection": report["detection"],
            "checked_reference_query": checked,
            "bands": parsed, "conclusion": conclusion,
            "trend_regions": report.get("trend_regions"), "peaks": report.get("peaks")}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--record")
    ap.add_argument("--axis")
    ap.add_argument("--xy")
    ap.add_argument("--out")
    ap.add_argument("--no-semantic", action="store_true")
    ap.add_argument("--exclude-entry")
    ap.add_argument("--sensor")
    ap.add_argument("--measurement")
    ap.add_argument("--fingerprint-policies", type=Path)
    args = ap.parse_args()
    if args.xy:
        vals = A.numeric_values(args.xy, first_column_only=False)
        x, y = vals[0::2], vals[1::2]
    else:
        x = A.numeric_values(args.axis)
        y = A.numeric_values(args.record)
    result = parse(x, y, use_semantic=not args.no_semantic, sensor=args.sensor,
                   measurement=args.measurement, target_record=Path(args.xy or args.record).name,
                   exclude_entry=args.exclude_entry, fingerprint_policies=(
                       json.loads(args.fingerprint_policies.read_bytes()) if args.fingerprint_policies else None))
    if args.out:
        Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print("written:", args.out)
    print(json.dumps({"bands": len(result["bands"]),
                      "confidence": result["conclusion"]["confidence_distribution"],
                      "checked_references": result["conclusion"]["checked_reference_summary"],
                      "cramm": [(c["rule"], c["weighted_score"]) for c in result["conclusion"]["cramm_candidates"]]},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
