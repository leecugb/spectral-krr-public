#!/usr/bin/env python3
"""Mechanism-aware corpus audit: parse every card's expert sentences, recompute
spectral geometry, and verify the learned domain knowledge (Clark 1999 + mica
rules + adjudication lessons) against the measured spectra.

Output is a SEPARATE enhancement library (JSON) + summary report. The main
library is never modified; writeback remains a separate confirmed workflow.

Run from package root:
  python3 -I mechanism_audit.py --only 343_Phlogopite_HS23.html ...
  python3 -I mechanism_audit.py            # all cards
"""
import argparse, json, math, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "card_audit"))
sys.path.insert(0, str(ROOT / "skills/spectral-features"))
import analyze as A  # noqa: E402
import spectral_inference as SI  # noqa: E402

SEMANTIC = None
try:
    import semantic_layer as SL  # optional Nemotron-backed semantic layer
    SEMANTIC = SL
except Exception:
    SEMANTIC = None

CARD_DIR = ROOT / "sample_parse_cards_20261022/sample_parse_cards"
CENTER_TOL = 0.02

KNOWLEDGE_TOPICS = [
    "crystal_field_composition_shift", "charge_transfer_uv_wing", "water_hydroxyl_1.4_1.9_rule",
    "mica_AlOH_vs_MgOH_structure", "grain_size_scattering_saturation", "intimate_mixture_dark_dominance",
    "coating_transmission_edge", "interference_ringing_artifact", "carbonate_v3_v4_doublet",
    "CH_organics_2.3_confusion", "band_depth_abundance_grain_size", "sloping_continuum_band_shift",
]
KNOWLEDGE_DOCS = [
    "Crystal field splitting depends on valence, coordination and site symmetry; the same Fe2+ ion gives different band positions in different minerals, and the olivine 1 µm band shifts with Fo composition.",
    "Charge transfer absorptions are hundreds to thousands of times stronger than crystal field transitions, centered in the ultraviolet with wings extending into the visible, causing the red color of iron oxides.",
    "The 1.4 µm band is the first overtone of the OH stretch and the 1.9 µm band is the combination of H-O-H bend with OH stretch; 1.4 present with 1.9 absent indicates hydroxyl only, not water.",
    "In trioctahedral mica the MgOH bending mode dominates the combination bands near 2.325 and 2.385 µm, while dioctahedral mica shows the AlOH combination near 2.2 µm.",
    "Reflectance decreases as grain size increases in the VNIR with multiple scattering, and band depth first increases then decreases with grain size due to band saturation.",
    "In an intimate mixture the darker component dominates because photons are absorbed when they encounter a dark grain; in an areal mixture the brighter component dominates.",
    "A coating is a scattering and transmitting layer whose optical thickness varies with wavelength; past the transmission edge the underlying mineral becomes visible and dominates.",
    "Repeated internal reflections between mica flakes cause ringing interference bands, an optical artifact that is not a true mineral absorption.",
    "Carbonate CO3 modes v3 and v4 often appear as a doublet; calcite and dolomite are distinguished by continuum-removed band shapes near 2.3 µm.",
    "Organic C-H stretch fundamental is near 3.4 µm, first overtone near 1.7 µm and combination near 2.3 µm, which can be confused with OH and carbonate absorptions at low spectral resolution.",
    "Band depth is related to absorber abundance and grain size; adding a second mineral decreases the first mineral's band depth.",
    "A sloping continuum causes an apparent shift of the reflectance minimum, so the CR band position differs from the raw minimum.",
]

CITATION = re.compile(r"^[A-Z][a-zA-Z\-]+,\s*([A-Z]\.\s*)+.*,\s*(18|19|20)\d\d\s*,")
NUM_WL = re.compile(r"(\d+(?:\.\d+)?)\s*(?:µm|microns?|um|µ)\b", re.I)


def sentence_profile(text):
    """Four-axis sentence profile: class / tone / reference / context (v2)."""
    t = text.lower()
    stripped = text.strip()
    if CITATION.match(stripped) or re.match(r"^(see|references|published by|from)\b", stripped, re.I) or (re.search(r"\b(18|19|20)\d\d\b", stripped) and re.search(r"\b[A-Z][a-z]+,\s*[A-Z]\.", stripped) and len(stripped) > 200 and "µm" not in stripped and "micron" not in t):
        cls = "citation"
    elif re.search(r"no evidence|not evident|no .*absorption|absence", t):
        cls = "absence_statement"
    elif re.search(r"difficult to (?:obtain|detect|resolve)|cannot be discerned|hard to detect|not detectable|unreliable|ringing|interference|reliable spectrum", t):
        cls = "reliability_context"
    elif re.search(r"grain size|particle size|coarse|fine |finer|coarser|4b sample|slab|powder", t):
        cls = "measurement_context"
    elif re.search(r"as a result|because|due to the (?:trioctahedral|dioctahedral)|structure|substitut|replaced|solid solution|dominates|dominated by|dominant", t):
        cls = "mechanism_explanation"
    elif re.search(r"downslop|falls? off|decreas|increas|upturn|downturn|flat|slope|red edge|transmission edge|transparent", t):
        cls = "trend_or_edge"
    elif re.search(r"generalized absorption|broad absorption by|general absorption", t):
        cls = "generalized_attribution"
    elif NUM_WL.search(text) and re.search(r"band|feature|absorption|peak|shoulder|edge", t):
        cls = "band_diagnostic"
    elif re.search(r"typical for|predominately|predominantly|due to|contribute|attributable|is dominated|are dominated|presence of|contain|consist|composed", t):
        cls = "attribution_statement"
    else:
        cls = "other"
    if cls == "citation":
        tone = "reference"
    elif re.search(r"no evidence|not evident", t):
        tone = "negative"
    elif re.search(r"could|possibly|possibility|may |might|probably|uncertain", t):
        tone = "tentative"
    elif re.search(r"suggest", t):
        tone = "suggestive"
    else:
        tone = "assertive"
    reference = "relative_comparison" if re.search(r"other micas|other minerals|compared to|similar to|same as|above|previous sample|latter|former", t) else "absolute"
    return {"class": cls, "tone": tone, "reference": reference}


def curve_cr_min(x, y, L, R, exclude_endpoint=False):
    iL, iR = 0, len(x) - 1
    for i in range(len(x)):
        if x[i] < L:
            iL = i
        if x[i] <= R:
            iR = i
    if iR - iL < 2:
        return None
    span = x[iR] - x[iL]
    if not span:
        return None
    continuum = A.upper_continuum(x[iL:iR + 1], y[iL:iR + 1])
    best, bi = 1e9, -1
    for offset, i in enumerate(range(iL, iR + 1)):
        c = continuum[offset]
        cr = y[i] / c if c else 1e9
        if cr < best:
            best, bi = cr, i
    out = {"pos": x[bi], "depth": 1 - best, "cr_at_endpoint": bi in (iL, iR)}
    if exclude_endpoint and out["cr_at_endpoint"]:
        return None
    return out


def analyze_card(card_path, sample):
    text = card_path.read_text(encoding="utf-8")
    spectra = json.loads(re.search(r"SPECTRA\s*=\s*(\[.*?\]);\s*\n", text, re.S).group(1))
    handles = json.loads(re.search(r"HANDLES\s*=\s*(\{.*?\});", text, re.S).group(1))
    curves = []
    for c in spectra:
        if c.get("x") and c.get("y"):
            curves.append({"record": c.get("record"), "sensor": c.get("sensor"),
                           "x": [float(v) for v in c["x"]], "y": [float(v) for v in c["y"]]})
    result = {"entry": sample["entry"], "groups": sample.get("groups"),
              "sentences": [], "features": [], "mechanism_checks": [],
              "unmodeled_candidates": [], "cross_curve": []}

    # 1) sentence profiles + tentative/negative verification
    for sent in sample["sentences"]:
        prof = sentence_profile(sent["text"])
        prof.update({"id": sent["id"], "source_section": sent.get("source_section", "SPECTROSCOPIC_DISCUSSION"), "text": sent["text"]})
        result["sentences"].append(prof)
        result.setdefault("_sentence_texts", []).append(sent["text"])
        if prof["class"] in ("absence_statement",) or (prof["tone"] in ("tentative", "suggestive") and prof["class"] == "band_diagnostic"):
            is_range_sentence = bool(re.search(r"\bto\b|\bbetween\b|–|—| from ", sent["text"], re.I))
            for match in NUM_WL.finditer(sent["text"]):
                wl = float(match.group(1))
                if not 0.35 <= wl <= 2.5:
                    continue
                if is_range_sentence:
                    result["mechanism_checks"].append({"rule": "range_reference_skipped", "sentence": sent["id"],
                                                       "wavelength": wl, "note": "区间/趋势句的端点不作带位验证"})
                    continue
                depths = []
                for c in curves:
                    if c["x"][0] > wl - 0.03 or c["x"][-1] < wl + 0.03:
                        continue
                    x, y = A.clean(c["x"], c["y"])
                    sigma = A.noise_sigma(y)
                    floor = max(0.003, 3 * sigma / (sorted(y)[len(y) // 2] or 1.0))
                    b = A.anchored_band(x, y, wl, floor)
                    depths.append({"record": c["record"], "depth": round(b["depth"], 5),
                                   "status": b["status"], "band_pos": round(b["center"], 4)})
                if depths:
                    evidence = SI.summarize_curve_evidence(depths)
                    worst = evidence["raw_depth"]
                    result["mechanism_checks"].append({
                        "rule": "tentative_or_absence_verification", "sentence": sent["id"], "wavelength": wl,
                        "max_depth": worst, "curves": depths,
                        "conclusion": evidence["raw_conclusion"],
                        "quality_filtered": evidence})

    # 2) water vs hydroxyl rule (1.4 vs 1.9)
    has_oh_text = any(re.search(r"hydroxyl|\boh\b", s["text"], re.I) for s in sample["sentences"])
    has_water_text = any(re.search(r"\bwater\b", s["text"], re.I) for s in sample["sentences"])
    if has_oh_text or has_water_text:
        probe = {}
        for label, wl in (("1.4um", 1.4), ("1.9um", 1.9)):
            depths = []
            for c in curves:
                if c["x"][0] > wl - 0.06 or c["x"][-1] < wl + 0.06:
                    continue
                g = curve_cr_min(c["x"], c["y"], wl - 0.05, wl + 0.05, exclude_endpoint=True)
                if g:
                    depths.append(g["depth"])
            probe[label] = round(max(depths), 4) if depths else None
        result["mechanism_checks"].append({"rule": "water_vs_hydroxyl_1.4_1.9", "text_water": has_water_text,
                                           "text_hydroxyl": has_oh_text, "measured": probe})

    # 3) mica structure rule (AlOH 2.2 vs MgOH 2.325/2.385)
    group_text = " ".join(sample.get("groups") or []) + " " + sample["entry"]
    if re.search(r"muscovite|phlogopite|biotite|illite|mica|sericite|paragonite|lepidolite|glauconite|chlorite|trioctahedral|dioctahedral", group_text, re.I):
        positions = []
        for f in sample["features"]:
            if f.get("feature_type") == "band" and isinstance(f.get("wavelength"), (int, float)) and 2.0 < f["wavelength"] < 2.5:
                positions.append(f["wavelength"])
        if positions:
            struct = ("trioctahedral_MgOH" if any(2.28 < w < 2.42 for w in positions) and not any(2.18 < w < 2.24 for w in positions)
                      else "dioctahedral_AlOH" if any(2.18 < w < 2.24 for w in positions) else "mixed_or_indeterminate")
            result["mechanism_checks"].append({"rule": "mica_structure_from_combination_band",
                                               "band_positions_2.0_2.5": sorted(positions), "inferred_structure": struct,
                                               "window_hits": SI.mica_window_hits(positions),
                                               "abduction_caveat": "带位缺失不等于不存在（弱带可漏检）；溯因为或然最佳解释，结构判定须结合其他证据"})

    # 4) feature geometry verification + cross-curve consistency
    for f in sample["features"]:
        uid = f["uid"]
        h = handles.get(uid)
        if not h or h.get("curve") is None or h["curve"] >= len(curves):
            continue
        c = curves[h["curve"]]
        g = curve_cr_min(c["x"], c["y"], h["L"], h["R"])
        if not g:
            continue
        v = f.get("vector") or {}
        stored_pos = v.get("band_pos")
        entry = {"uid": uid, "recomputed_pos": round(g["pos"], 4), "recomputed_depth": round(g["depth"], 4),
                 "stored_pos": stored_pos, "geometry_match": (stored_pos is None or abs(stored_pos - g["pos"]) <= 0.0025), "position_delta": (round(g["pos"] - stored_pos, 4) if stored_pos is not None else None)}
        result["features"].append(entry)
        positions = [g["pos"]]
        for c2 in curves:
            if c2 is c or c2["x"][0] > h["L"] or c2["x"][-1] < h["R"]:
                continue
            g2 = curve_cr_min(c2["x"], c2["y"], h["L"], h["R"])
            if g2 and g2["depth"] > 0.002:
                positions.append(g2["pos"])
        if len(positions) > 1:
            result["cross_curve"].append({"uid": uid, "min": round(min(positions), 4), "max": round(max(positions), 4),
                                          "n_curves": len(positions), "sensitive": (max(positions) - min(positions)) > CENTER_TOL,
                                           "interpretation": "configuration_dependent_physical_drift_candidate"})

    # 5) unmodeled strong candidates via free detection on first ASDFR curve
    if curves:
        base = next((c for c in curves if c["sensor"] == "ASDFR"), curves[0])
        try:
            rep = A.analyze(list(base["x"]), list(base["y"]))
            modeled = [f.get("wavelength") for f in sample["features"] if isinstance(f.get("wavelength"), (int, float))]
            for b in rep["bands"]:
                if b["status"] != "ok" or b["depth"] < 0.02:
                    continue
                if not any(abs(b["center"] - w) <= CENTER_TOL for w in modeled):
                    result["unmodeled_candidates"].append({"center": round(b["center"], 4), "depth": round(b["depth"], 4),
                                                           "endpoints": [round(v, 4) for v in b["endpoints"]],
                                                           "mechanism_candidates": b["mechanism_candidates"]})
        except Exception as error:
            result["free_detection_error"] = str(error)
    if SEMANTIC is not None and result["_sentence_texts"]:
        try:
            texts = result["_sentence_texts"]
            sem = SEMANTIC.classify_sentences(texts)
            for prof, s2 in zip(result["sentences"], sem):
                prof["semantic_class"] = s2["class"]
                prof["semantic_score"] = s2["score"]
                if s2["class"] != prof["class"] and s2["score"] >= 0.45 and prof["class"] != "absence_statement":
                    prof["class_disagreement"] = True
        except Exception as error:
            result["semantic_error"] = str(error)
        try:
            kb_docs = KNOWLEDGE_DOCS
            kb_vecs = SEMANTIC.embed_texts(kb_docs)
            diag = [s for s in result["sentences"] if s["class"] in ("band_diagnostic", "mechanism_explanation", "attribution_statement")]
            if diag:
                qv = SEMANTIC.embed_texts([s["text"] for s in diag])
                sim = SEMANTIC.cosine_matrix(qv, kb_vecs)
                for sent, row in zip(diag, sim):
                    best = int(row.argmax())
                    if float(row[best]) >= 0.45:
                        sent["knowledge_link"] = {"score": round(float(row[best]), 4), "topic": KNOWLEDGE_TOPICS[best]}
        except Exception as error:
            result["knowledge_link_error"] = str(error)
    result.pop("_sentence_texts", None)
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--out", default=str(ROOT / "mechanism_audit_library.json"))
    args = ap.parse_args()
    library = json.loads((ROOT / "sample_parse_library.json").read_text(encoding="utf-8"))
    samples = {re.sub(r"[^A-Za-z0-9]+", "_", s["entry"]): s for s in library["samples"]}
    cards = sorted(CARD_DIR.glob("*.html"))
    results = []
    for card in cards:
        if card.name == "index.html":
            continue
        if args.only and card.name not in args.only:
            continue
        text = card.read_text(encoding="utf-8")
        m = re.search(r'data-sample="([^"]+)"', text)
        if not m:
            continue
        sample = next((s for s in library["samples"] if s["entry"] == m.group(1)), None)
        if sample is None:
            continue
        try:
            results.append(analyze_card(card, sample))
            print(f"[ok] {card.name}: checks={len(results[-1]['mechanism_checks'])} candidates={len(results[-1]['unmodeled_candidates'])}", flush=True)
        except Exception as error:
            print(f"[error] {card.name}: {error}", flush=True)
            results.append({"entry": m.group(1), "error": str(error)})
    Path(args.out).write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nwrote {args.out}: {len(results)} cards")


if __name__ == "__main__":
    main()
