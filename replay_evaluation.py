#!/usr/bin/env python3
"""Replay evaluation of the spectral-features analyzer against the adjudicated
library (sample_parse_library.json) as ground truth.

Per card: run free detection, match expert-accepted bands (status=ok, band type,
with stored vector endpoints), and measure recall / position error / interval IoU
(wide window AND half-depth alternative) / false-candidate rate.
Anchored mode is evaluated separately using the expert-quoted center.

Read-only; no library changes. Train/validation split by stable entry hash so
parameter tuning can be validated out-of-sample.
"""
import json, re, sys
from collections import Counter
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "skills/spectral-features"))
import analyze as A

CARD_DIR = ROOT / "sample_parse_cards_20261022/sample_parse_cards"
TOL = 0.02


def iou(a, b):
    lo = max(a[0], b[0]); hi = min(a[1], b[1])
    inter = max(0.0, hi - lo)
    union = max(a[1], b[1]) - min(a[0], b[0])
    return inter / union if union > 0 else 0.0


def main():
    lib = json.loads((ROOT / "sample_parse_library.json").read_text(encoding="utf-8"))
    smap = {s["entry"]: s for s in lib["samples"]}
    records = []
    ALL_CANDIDATES = {}
    ALL_EXPERTS = {}
    for card in sorted(CARD_DIR.glob("*.html")):
        if card.name == "index.html":
            continue
        text = card.read_text(encoding="utf-8")
        m = re.search(r'data-sample="([^"]+)"', text)
        if not m:
            continue
        sample = smap.get(m.group(1))
        if not sample:
            continue
        handles_m = re.search(r"HANDLES\s*=\s*(\{.*?\});", text, re.S)
        spectra_m = re.search(r"SPECTRA\s*=\s*(\[.*?\]);\s*\n", text, re.S)
        if not handles_m or not spectra_m:
            continue
        handles = json.loads(handles_m.group(1))
        spectra = json.loads(spectra_m.group(1))
        experts = []
        for f in sample["features"]:
            v = f.get("vector") or {}
            if f.get("feature_type") == "band" and f.get("status") == "ok" and isinstance(f.get("wavelength"), (int, float)):
                h = handles.get(f["uid"])
                L = v.get("full_left") or (h or {}).get("L")
                R = v.get("full_right") or (h or {}).get("R")
                if isinstance(L, (int, float)) and isinstance(R, (int, float)) and L < R:
                    experts.append({"uid": f["uid"], "center": f["wavelength"], "interval": (L, R),
                                    "depth": v.get("depth"), "modifiers": f.get("modifiers") or [],
                                    "band_pos": v.get("band_pos")})
        if not experts or not spectra:
            continue
        base = next((c for c in spectra if c.get("sensor") == "ASDFR"), spectra[0])
        if not base.get("x"):
            continue
        candidates = []
        for curve in spectra:
            if not curve.get("x") or not curve.get("y"):
                continue
            try:
                rep = A.analyze([float(v) for v in curve["x"]], [float(v) for v in curve["y"]], float(__import__("os").environ.get("REPLAY_MIN_PROM", "0.003")))
                candidates.extend(rep["bands"])
            except Exception:
                continue
        # deduplicate candidates by center across sensors
        candidates.sort(key=lambda b: b["center"])
        deduped = []
        for b in candidates:
            if deduped and abs(b["center"] - deduped[-1]["center"]) <= 0.01:
                if b["depth"] > deduped[-1]["depth"]:
                    deduped[-1] = b
                continue
            deduped.append(b)
        candidates = deduped
        ALL_CANDIDATES[sample["entry"]] = [b["center"] for b in candidates]
        ALL_EXPERTS[sample["entry"]] = [(ex["center"], ex.get("band_pos") if isinstance(ex.get("band_pos"), (int, float)) else ex["center"]) for ex in experts]
        for ex in experts:
            if not (base["x"][0] - 0.01 <= ex["center"] <= base["x"][-1] + 0.01):
                continue
            hit = None
            best_err = None
            for b in candidates:
                errs = [abs(b["center"] - ex["center"])]
                if isinstance(ex.get("band_pos"), (int, float)):
                    errs.append(abs(b["center"] - ex["band_pos"]))
                err = min(errs)
                if err <= TOL and (best_err is None or err < best_err):
                    hit = b; best_err = err
            rec = {"entry": sample["entry"], "uid": ex["uid"], "center": ex["center"],
                   "expert_interval": ex["interval"], "detected": hit is not None,
                   "modifiers": ex["modifiers"],
                   "split": "validation" if (int(__import__("hashlib").sha256(sample["entry"].encode()).hexdigest(), 16) % 5 == 0) else "train"}
            if hit:
                rec["cand_center"] = hit["center"]
                rec["pos_error"] = hit["center"] - ex["center"]
                rec["iou_wide"] = iou(hit["endpoints"], ex["interval"])
                alt = hit.get("alternative_geometry")
                if alt and "three_quarter_depth" in alt:
                    rec["iou_quarter"] = iou(alt["three_quarter_depth"]["endpoints"], ex["interval"])
                    rec["iou_narrow"] = iou(alt["half_depth"]["endpoints"], ex["interval"]) if "half_depth" in alt else None
                else:
                    rec["iou_quarter"] = None
                    rec["iou_narrow"] = iou(alt["endpoints"], ex["interval"]) if alt else None
                rec["cand_depth"] = hit["depth"]
                rec["expert_depth"] = ex["depth"]
                rec["cand_status"] = hit["status"]
                rec["cand_width"] = hit["endpoints"][1] - hit["endpoints"][0]
                rec["expert_width"] = ex["interval"][1] - ex["interval"][0]
                rec["width_ratio"] = rec["cand_width"] / rec["expert_width"] if rec["expert_width"] else None
            records.append(rec)
    Path(ROOT / "replay_evaluation.json").write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")

    det = [r for r in records if r["detected"]]
    # precision: candidate centers with no expert band (dual-track) within TOL
    fp = 0
    total_cand = 0
    for entry, centers in ALL_CANDIDATES.items():
        experts = ALL_EXPERTS.get(entry, [])
        for c in centers:
            total_cand += 1
            if not any(min(abs(c - w), abs(c - bp)) <= TOL for w, bp in experts):
                fp += 1
    print(f"candidate precision: {total_cand - fp}/{total_cand} = {(total_cand-fp)/max(1,total_cand):.3f} (false candidates: {fp})")
    print(f"expert bands evaluated: {len(records)} | detected: {len(det)} | recall: {len(det)/max(1,len(records)):.3f}")
    if det:
        pe = [abs(r["pos_error"]) for r in det]
        print(f"position error median={np.median(pe):.4f} p90={np.quantile(pe,0.9):.4f}")
        iw = [r["iou_wide"] for r in det]
        print(f"IoU wide: median={np.median(iw):.3f} mean={np.mean(iw):.3f}")
        inarrow = [r["iou_narrow"] for r in det if r["iou_narrow"] is not None]
        iq = [r["iou_quarter"] for r in det if r.get("iou_quarter") is not None]
    if iq:
        print(f"IoU three-quarter-depth (n={len(iq)}): median={np.median(iq):.3f} mean={np.mean(iq):.3f}")
    if inarrow:
            print(f"IoU narrow (when alternative exists, n={len(inarrow)}): median={np.median(inarrow):.3f} mean={np.mean(inarrow):.3f}")
            better = sum(1 for r in det if r.get("iou_narrow") is not None and r["iou_narrow"] > r["iou_wide"])
            print(f"narrow better than wide in {better}/{len(inarrow)} cases")
    for mod in ("weak", "strong", "broad"):
        sub = [r for r in records if mod in r["modifiers"]]
        if sub:
            print(f"  modifier {mod}: n={len(sub)} recall={sum(r['detected'] for r in sub)/len(sub):.3f}")
    for split in ("train", "validation"):
        sub = [r for r in records if r["split"] == split]
        if sub:
            print(f"  split {split}: n={len(sub)} recall={sum(r['detected'] for r in sub)/len(sub):.3f}")
    print("written replay_evaluation.json")


if __name__ == "__main__":
    main()
