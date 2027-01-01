#!/usr/bin/env python3
"""Corpus-consistency audit: verify that feature records faithfully reflect the
expert sentences they are anchored to (band position, attribution, modifiers,
tone), and flag diagnostic sentences left unparsed.

Checks (per feature, using its anchored sentences + full card corpus):
  C1 position support    : quoted wavelength must appear in an anchored sentence
  C2 attribution support : attribution tags must be supported by corpus wording
  C3 modifier fidelity   : modifiers present without corpus wording (or omitted)
  C4 tone preservation   : tentative/suggestive sentences must not become assertive
  C5 negation conflict   : absence statements must not anchor present bands
  C6 coverage            : band-diagnostic sentences with no anchored features

Output: corpus_consistency_report.json + human-readable summary. Read-only.
"""
import json, re, sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

NUM_WL = re.compile(r"(\d+(?:\.\d+)?)\s*(?:µm|microns?|um|µ)\b", re.I)
TENTATIVE = re.compile(r"\bcould\b|\bpossibly\b|\bpossibility\b|\bmay\b|\bmight\b|\bprobably\b|suggest", re.I)
NEGATION = re.compile(r"no evidence|not evident|no .*absorption|absence of", re.I)

ATTR_ALIASES = {
    "co3": r"carbonate|calcite|dolomite|co3|magnesite",
    "structural_water": r"water|hydrat|h2o",
    "water-related": r"water|hydrat",
    "mg-oh": r"mgoh|mg-oh|magnesium|trioctahedral",
    "si-oh": r"sioh|si-oh|silanol|silicon",
    "oh-bearing": r"hydroxyl|\boh\b|water",
    "iron-oxide": r"iron|fe[- ]oxide|hematite|goethite|magnetite",
    "cu2+": r"copper|\bcu\b|cu2",
    "al-rich": r"al-rich|aluminum|aluminium|\bal\b",
    "Na-jarosite": r"jarosite|na[- ]jarosite|sodium",
    "K-jarosite": r"jarosite|k[- ]jarosite|potassium",
    "Jarosite": r"jarosite", "Chlorite": r"chlorite", "Alunite_NH4": r"alunite|ammonium|nh4",
    "Uvarovite": r"uvarovite|garnet", "Richterite": r"richterite|amphibole",
    "Fe": r"\bfe\b|iron|ferrous|ferric|fe2|fe3",
    "Fe2+": r"fe2|fe\+2|ferrous|fe-related|iron",
    "Fe3+": r"fe3|fe\+3|ferric|fe-related|iron",
    "fe+2": r"fe\+2|fe2|ferrous|fe-related|iron",
    "fe": r"\bfe\b|iron|ferrous|ferric|fe2|fe3|fe\+",
    "fe-related": r"fe|iron", "Fe": r"\bfe\b|iron", "Fe2+": r"fe2|fe\+2|ferrous", "Fe3+": r"fe3|fe\+3|ferric",
    "fe+2": r"fe\+2|fe2|ferrous",
    "water": r"water|hydrat|h2o", "adsorbed_water": r"water|adsorbed",
    "oh": r"\boh\b|hydroxyl", "hydroxyl-bearing": r"hydroxyl|\boh\b",
    "c-h": r"c-h|c–h|c-h stretch|ch stretch|hydrocarbon",
    "ree": r"\bree\b|lanthanide|rare earth|lanthanum|cerium|neodymium|praseodymium|gadolinium",
    "kaolinite": r"kaolin", "kaolin_group": r"kaolin",
    "organic": r"organic|cellulose|lignin|wood|grass|vegetation",
    "alteration": r"alter",
}


def attr_pattern(tag):
    if tag in ATTR_ALIASES:
        return ATTR_ALIASES[tag]
    base = re.escape(tag.lower().replace("_", " ")).replace(r"\-", "[- ]")
    return base


def modifier_words(text):
    t = text.lower()
    found = set()
    for word in ("weak", "strong", "broad", "narrow", "sharp", "doublet", "triplet", "saturated", "complex", "intense", "deep"):
        if re.search(r"\b" + word + r"\b", t):
            found.add(word)
    return found


def sentence_numbers(text):
    """Numbers in a wavelength-bearing sentence. Includes shared-unit lists
    ('0.43, 0.92, and 1.47 microns') and bare numbers near wavelength wording;
    excludes years and percentages. Long-wave (NIC4) values up to 250 µm."""
    if not NUM_WL.search(text):
        return []
    out = []
    for m in re.finditer(r"(?<![\w.])(\d+(?:\.\d+)?)(?![\w])", text):
        token = m.group(1)
        if re.fullmatch(r"(18|19|20)\d\d", token):
            continue
        if text[m.end():m.end() + 1] == "%":
            continue
        v = float(token)
        if 0.1 <= v <= 250:
            out.append(v)
    return out


def audit_sample(sample):
    sentences = sample["sentences"]
    by_id = {s["id"]: s["text"] for s in sentences}
    corpus = " ".join(s["text"] for s in sentences).lower()
    issues = []
    for f in sample["features"]:
        uid = f["uid"]
        anchors = f.get("sentence_ids") or []
        anchor_texts = [by_id[a] for a in anchors if a in by_id]
        anchor_blob = " ".join(anchor_texts).lower()
        wl = f.get("wavelength")
        ftype = f.get("feature_type")
        # C1 position support (band/peak with a quoted center)
        if isinstance(wl, (int, float)) and ftype in ("band", "peak") and anchor_texts:
            nums = [n for t in anchor_texts for n in sentence_numbers(t)]
            corpus_nums = [n for s in sentences for n in sentence_numbers(s["text"])]
            if nums and not any(abs(n - wl) <= 0.02 for n in nums):
                if any(abs(n - wl) <= 0.02 for n in corpus_nums):
                    issues.append({"check": "C1_position_supported_elsewhere", "uid": uid, "wavelength": wl, "severity": "low"})
                else:
                    in_region = False
                    for s in sentences:
                        for rm in re.finditer(r"(\d+(?:\.\d+)?)\s*(?:to|–|—|-)\s*(\d+(?:\.\d+)?)\s*(?:µm|microns?|um|µ)", s["text"], re.I):
                            lo, hi = float(rm.group(1)), float(rm.group(2))
                            if min(lo, hi) - 0.001 <= wl <= max(lo, hi) + 0.001:
                                in_region = True
                    if in_region:
                        issues.append({"check": "C1_position_region_refined", "uid": uid, "wavelength": wl, "severity": "info"})
                    else:
                        issues.append({"check": "C1_position_unsupported_globally", "uid": uid, "wavelength": wl,
                                       "sentence_numbers": nums, "severity": "high"})
            if not nums:
                if any(abs(n - wl) <= 0.02 for n in corpus_nums):
                    issues.append({"check": "C1_position_supported_elsewhere", "uid": uid, "wavelength": wl, "severity": "low"})
                else:
                    issues.append({"check": "C1_no_number_anywhere", "uid": uid, "wavelength": wl,
                                   "anchors": anchors, "severity": "medium"})
        # C2 attribution support
        for tag in f.get("attributions") or []:
            pat = attr_pattern(tag)
            in_anchor = bool(re.search(pat, anchor_blob, re.I))
            in_corpus = bool(re.search(pat, corpus, re.I))
            if not in_corpus:
                issues.append({"check": "C2_attribution_unsupported", "uid": uid, "tag": tag, "severity": "high"})
            elif not in_anchor:
                issues.append({"check": "C2_attribution_not_in_anchor", "uid": uid, "tag": tag, "severity": "low"})
        # C3 modifier fidelity
        corpus_mods = modifier_words(anchor_blob)
        for m in f.get("modifiers") or []:
            if m in ("weak", "strong", "broad", "narrow", "sharp", "doublet", "triplet", "saturated", "complex", "intense", "deep") and m not in corpus_mods:
                issues.append({"check": "C3_modifier_unsupported", "uid": uid, "modifier": m, "severity": "medium"})
        for m in corpus_mods - set(f.get("modifiers") or []):
            issues.append({"check": "C3_modifier_omitted", "uid": uid, "modifier": m, "severity": "low"})
        # C4 tone preservation
        if anchor_texts and any(TENTATIVE.search(t) for t in anchor_texts):
            sem = f.get("semantic") or ""
            if not re.search(r"suggest|may|might|could|possibly|probably|uncertain|tentative|candidate|may indicate", sem, re.I):
                issues.append({"check": "C4_tone_lost", "uid": uid, "severity": "medium"})
        # C5 negation conflict
        if anchor_texts and any(NEGATION.search(t) for t in anchor_texts) and f.get("polarity") == "present":
            issues.append({"check": "C5_negation_anchors_present_band", "uid": uid, "severity": "high"})
    # C6 coverage: diagnostic sentences with numbers but no anchored features
    anchored_ids = {a for f in sample["features"] for a in (f.get("sentence_ids") or [])}
    for s in sentences:
        nums = sentence_numbers(s["text"])
        if nums and re.search(r"band|feature|absorption|peak|shoulder|edge", s["text"], re.I) and s["id"] not in anchored_ids:
            issues.append({"check": "C6_diagnostic_sentence_unparsed", "sentence": s["id"], "numbers": nums,
                           "text": s["text"][:150], "severity": "info"})
    return issues


def main():
    lib = json.loads((ROOT / "sample_parse_library.json").read_text(encoding="utf-8"))
    out = []
    counts = Counter()
    for sample in lib["samples"]:
        issues = audit_sample(sample)
        for issue in issues:
            issue["entry"] = sample["entry"]
            counts[(issue["check"], issue["severity"])] += 1
        if issues:
            out.append({"entry": sample["entry"], "issues": issues})
    Path(ROOT / "corpus_consistency_report.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("samples with issues:", len(out), "/", len(lib["samples"]))
    for (check, sev), n in sorted(counts.items()):
        print(f"  {check:38} {sev:7} {n}")
    print("total issues:", sum(counts.values()))
    print("written corpus_consistency_report.json")


if __name__ == "__main__":
    main()
