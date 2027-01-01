#!/usr/bin/env python3
"""Generate auditable counterfactual obligations from implicit expert reasoning.

The system formalization detects observation-to-H statements and exposes the
links that must not remain implicit: parent feature, relative band order,
coexistence/overlap geometry, detection limits, competing phases and reference
controls.  It does not infer those missing facts and never writes a rule.
"""
import argparse
import collections
import csv
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import alunite_reasoning as AR
import alunite_temperature as AT
import chalcedony_opal as CO

CITATION = re.compile(r"^(?:see\b|references?\b|published by\b)|^[A-Z][A-Za-z\-]+,\s*(?:[A-Z]\.\s*)+.*(?:18|19|20)\d\d", re.I)
INFERENCE = re.compile(r"indicat|suggest|imply|due to|because|\bmay\b|\bmight\b|probably|could|characteristic|attributable|caused by|results? from|related to", re.I)
NUM_WL = re.compile(r"(\d+(?:\.\d+)?)\s*(?:µm|microns?|um|µ)\b", re.I)
GENERIC_PHASE_WORDS = {
    "group", "and", "or", "other", "others", "unassigned", "sample", "samples", "phase", "phases", "mineral", "minerals",
    "with", "white", "blue", "red", "black", "oil", "wtc", "hydrated", "coated", "cedar", "plastic", "concrete",
    "oxide", "oxides", "fresh", "field", "raw", "expanded", "synthetic", "syn", "high", "low", "fine", "coarse", "powder", "pigment",
}


def observation_kind(text):
    if re.search(r"shoulder", text, re.I):
        return "shoulder"
    if re.search(r"\bratio\b|\bratios\b|\bratioed\b", text, re.I):
        return "ratio"
    if re.search(r"\bedge\b|red edge|transmission edge|dropoff|falloff", text, re.I):
        return "edge"
    if re.search(r"slope|trend|monotonic|upturn|downturn", text, re.I):
        return "trend"
    if re.search(r"depth|intens|stronger|weaker|\bweak\b|\bstrong\b", text, re.I):
        return "depth_or_intensity"
    if re.search(r"position|shift|wavelength|center|centre", text, re.I):
        return "band_position"
    if re.search(r"band|absorption|reflectance|spectrum", text, re.I):
        return "band_or_spectrum"
    return None


def observation_state(text):
    if re.search(r"not significant|insignificant|\bweak\b|noise|below.*threshold", text, re.I):
        return "not_significant_or_weak"
    if re.search(r"lack(?:s|ing)?|no evidence|no\s+(?:\w+\s+){0,2}evidence|not detectable|no detectable|does not contain detectable|\bno\s+(?:\w+\s+){0,2}bands?\b|\bno\s+(?:\w+\s+){0,2}absorptions?\b", text, re.I):
        return "not_detected_or_below_detection"
    return "present_or_described"


def hypothesis_type(text):
    if re.search(r"detectable amounts?|detectable|\bcontent\b|\babundance\b|trace levels|trace amounts", text, re.I) and re.search(r"lack|no |not |weak|detect", text, re.I):
        return "low_content_or_below_reliable_detection_candidate"
    if re.search(r"no evidence|does not contain|not contain|absence|lacks?", text, re.I):
        return "phase_non_detection_or_absence_candidate"
    if re.search(r"temperature|formation|crystalli[sz]ation", text, re.I):
        return "temperature_or_formation_candidate"
    if re.search(r"composition|Na and K|Na/K|substitut|solid solution", text, re.I):
        return "composition_or_substitution_candidate"
    return "phase_or_mechanism_attribution_candidate"


def phase_vocabulary(library):
    """Use controlled feature attributions, not arbitrary words in group names."""
    words = set()
    for sample in library["samples"]:
        for feature in sample.get("features") or []:
            for attribution in feature.get("attributions") or []:
                value = str(attribution).strip().lower().replace("_", " ")
                if (
                    2 < len(value) <= 40
                    and value not in GENERIC_PHASE_WORDS
                    and not re.search(r"micron|depth|continuum|absorption|band at|CR minimum", value, re.I)
                ):
                    words.add(value)
    # Explicit corpus phases not necessarily present in a sample's own features.
    words.update({
        "opal", "cristobalite", "chalcedony", "jarosite", "goethite", "muscovite", "alunite",
        "kaolinite", "montmorillonite", "nontronite", "illite", "amphibole", "talc", "serpentine",
        "water", "hydroxyl", "magnetite", "pyrite", "hematite", "quartz",
    })
    return sorted(words)


def phases_in_text(text, vocabulary):
    lower = text.lower()
    return [
        phase for phase in vocabulary
        if re.search(r"(?<![a-z])" + re.escape(phase) + r"(?![a-z])", lower)
    ]


def parent_candidates(sample, sentence):
    text = sentence["text"]
    sid = sentence["id"]
    wavelengths = [float(value) for value in NUM_WL.findall(text)]
    features = sample.get("features") or []
    parents = []
    is_shoulder = bool(re.search(r"shoulder", text, re.I))
    kind = observation_kind(text)
    for feature in features:
        if feature.get("polarity") == "absent" or feature.get("feature_type") == "ratio":
            continue
        if kind in {"shoulder", "depth_or_intensity"} and feature.get("feature_type") in {"edge", "transmission_edge", "inflection", "peak"}:
            continue
        if is_shoulder and "shoulder" in (feature.get("semantic") or "").lower():
            continue
        wavelength = feature.get("wavelength")
        basis = None
        if sid in (feature.get("sentence_ids") or []):
            basis = "same_sentence_present_feature"
        elif isinstance(wavelength, (int, float)) and any(abs(wavelength - target) <= 1e-4 for target in wavelengths):
            basis = "same_wavelength_present_feature_candidate"
        if basis:
            parents.append({"uid": feature["uid"], "wavelength_um": wavelength, "feature_type": feature.get("feature_type"), "match_basis": basis})
    if re.search(r"\bratio\b|\bratios\b|\bratioed\b", text, re.I):
        for feature in features:
            if feature.get("feature_type") != "ratio":
                continue
            for part in (feature.get("spectral_fingerprint") or {}).get("parts") or []:
                source_uid = part.get("source_uid")
                component = next((item for item in features if item.get("uid") == source_uid and item.get("feature_type") == "band"), None)
                if component:
                    parents.append({
                        "uid": component["uid"], "wavelength_um": component.get("wavelength"),
                        "feature_type": component.get("feature_type"),
                        "match_basis": "ratio_component_parent_candidate_not_ratio_self",
                    })
    unique = {}
    for parent in parents:
        unique[(parent["uid"], parent["match_basis"])] = parent
    return list(unique.values())


def existing_rules(entry, text, kind, hypothesis):
    links = []
    if entry == CO.ENTRY and kind == "shoulder":
        links.append(CO.RULE_ID)
    if entry in AR.SUPPORTED_ENTRIES and hypothesis in {"temperature_or_formation_candidate", "composition_or_substitution_candidate"}:
        links.append(AR.RULE_ID)
    if entry in AT.TEMPERATURE_SERIES and hypothesis == "temperature_or_formation_candidate":
        links.append(AT.RULE_ID)
    if re.search(r"1\.4", text) and re.search(r"1\.9", text) and re.search(r"water|hydroxyl|\bOH\b", text, re.I):
        links.append("water_hydroxyl_pair")
    return list(dict.fromkeys(links))


def counterfactual_obligations(kind, state):
    obligations = [
        {"id": "expected_feature_location", "question": "若目标物相或机制成立，预期在哪个波长／区域出现什么可观测特征？", "required_evidence": "same_band_identity_and_target_region"},
        {"id": "coexistence_geometry", "question": "共存时特征是独立带、重叠肩、区域主导变化还是连续统变化？", "required_evidence": "coexistence_overlap_or_mixture_model"},
        {"id": "detection_meaning", "question": "未检出或不显著分别意味着物理不存在、低含量、检测限不足还是分辨率不可识别？", "required_evidence": "noise_resolution_and_detection_limit_calibration"},
        {"id": "competing_explanations", "question": "还有哪些物相、仪器或几何机制可以产生或不产生相同观察？", "required_evidence": "competing_phase_and_artifact_review"},
        {"id": "reference_controls", "question": "同库或外部是否存在可复算的阳性、阴性和窗口敏感性对照？", "required_evidence": "positive_negative_and_sensitivity_controls"},
    ]
    if kind == "shoulder":
        obligations.insert(0, {"id": "parent_and_band_order", "question": "肩部依附于哪个母带，目标物相带位相对母带向长波还是短波移动？", "required_evidence": "parent_uid_and_relative_band_order"})
    return obligations


def build_candidate(sample, sentence, vocabulary):
    text = sentence["text"]
    kind = observation_kind(text)
    if CITATION.search(text.strip()) or not kind or not INFERENCE.search(text):
        return None
    state = observation_state(text)
    hypothesis = hypothesis_type(text)
    phases = phases_in_text(text, vocabulary)
    parents = parent_candidates(sample, sentence)
    links = existing_rules(sample["entry"], text, kind, hypothesis)
    missing = []
    if not parents and kind in {"shoulder", "depth_or_intensity", "band_position"}:
        missing.append("parent_feature")
    if kind == "shoulder" and not re.search(r"longer|shorter|long wavelength|short wavelength", text, re.I):
        missing.append("relative_band_order")
    if not re.search(r"coexist|overlap|superimpos|mixture|mixed|coating", text, re.I):
        missing.append("coexistence_overlap_model")
    if state in {"not_significant_or_weak", "not_detected_or_below_detection"}:
        missing.append("detection_limit_calibration")
    missing.append("independent_phase_evidence")
    if CO.RULE_ID in links:
        missing = [value for value in missing if value not in {"parent_feature", "relative_band_order", "coexistence_overlap_model"}]
    candidate_id = "IRC_" + hashlib.sha256(json.dumps([sample["entry"], sentence["id"], kind, hypothesis], ensure_ascii=False).encode("utf-8")).hexdigest()[:16]
    return {
        "candidate_id": candidate_id,
        "entry": sample["entry"],
        "sentence_id": sentence["id"],
        "source_text": text,
        "observation_kind": kind,
        "observation_state": state,
        "hypothesis_type": hypothesis,
        "phase_candidates": phases,
        "parent_candidates": parents,
        "existing_rule_links": links,
        "missing_links": list(dict.fromkeys(missing)),
        "counterfactual_obligations": counterfactual_obligations(kind, state),
        "band_order_inferred_from_controls": False,
        "coexistence_model_inferred_from_controls": False,
        "implementation_state": "linked_executable_rule_candidate_output_not_revalidated" if links else "implicit_relation_candidate_pending_expert_confirmation",
        "review_status": "pending_expert_confirmation",
        "H_state": "not_independently_evaluated",
        "independent_expert_validation": False,
        "writeback_eligible": False,
    }


def build_control_profiles(library, vocabulary):
    """Precompute sentence and sample phase sets once for deterministic matching."""
    profiles = []
    for sample in library["samples"]:
        sample_text = " ".join(sentence.get("text") or "" for sentence in sample.get("sentences") or [])
        sample_phases = set(phases_in_text(sample_text, vocabulary))
        for sentence in sample.get("sentences") or []:
            features = [
                {"uid": feature["uid"], "wavelength_um": feature.get("wavelength"), "feature_type": feature.get("feature_type")}
                for feature in sample.get("features") or []
                if sentence["id"] in (feature.get("sentence_ids") or []) and feature.get("polarity") != "absent"
            ]
            profiles.append({
                "entry": sample["entry"],
                "sentence_id": sentence["id"],
                "source_text": sentence["text"],
                "is_citation": bool(CITATION.search(sentence["text"].strip())),
                "observation_kind": observation_kind(sentence["text"]),
                "observation_state": observation_state(sentence["text"]),
                "phases": set(phases_in_text(sentence["text"], vocabulary)),
                "sample_phases": sample_phases,
                "features": features,
            })
    return profiles


def positive_controls(candidate, profiles):
    if not candidate["phase_candidates"]:
        return []
    controls = []
    target_phases = set(candidate["phase_candidates"])
    candidate_wavelengths = [float(value) for value in NUM_WL.findall(candidate["source_text"])]
    for profile in profiles:
        if profile["entry"] == candidate["entry"] or profile["is_citation"]:
            continue
        if profile["observation_kind"] != candidate["observation_kind"]:
            continue
        if profile["observation_state"] != "present_or_described":
            continue
        control_wavelengths = [float(value) for value in NUM_WL.findall(profile["source_text"])]
        wavelength_offset = None
        if candidate_wavelengths and control_wavelengths:
            wavelength_offset = min(abs(a - b) for a in candidate_wavelengths for b in control_wavelengths)
            # Working candidate-control tolerance, not a physical constant.
            if wavelength_offset > 0.05:
                continue
        shared = target_phases & profile["phases"]
        phase_match_basis = "same_sentence_phase"
        if not shared:
            shared = target_phases & profile["sample_phases"]
            phase_match_basis = "same_sample_context_phase_candidate"
        if not shared or not profile["features"]:
            continue
        controls.append({
            "entry": profile["entry"], "sentence_id": profile["sentence_id"], "shared_phase_candidates": sorted(shared),
            "phase_match_basis": phase_match_basis,
            "minimum_wavelength_offset_um": wavelength_offset,
            "wavelength_tolerance_um": 0.05 if wavelength_offset is not None else None,
            "spectral_region_match": True if wavelength_offset is not None else "not_numeric_evaluated",
            "features": profile["features"], "source_text": profile["source_text"],
            "control_type": "positive_reference_candidate_not_gold",
        })
    return controls


def build_feature_reasoning(sample, feature):
    sentences = {sentence["id"]: sentence for sentence in sample.get("sentences") or []}
    # The per-feature path uses no global search.  Corpus controls are generated
    # by audit(); linked executable rules may carry their own declared controls.
    candidates = []
    for sid in feature.get("sentence_ids") or []:
        if sid not in sentences:
            continue
        candidate = build_candidate(sample, sentences[sid], phase_vocabulary({"samples": [sample]}))
        if candidate:
            if CO.RULE_ID in candidate["existing_rule_links"]:
                candidate["reference_controls"] = list(CO.REFERENCE_CONTROLS)
            else:
                candidate["reference_controls"] = []
                candidate["missing_links"] = list(dict.fromkeys(candidate["missing_links"] + ["reference_controls_corpus_audit_required"]))
            candidates.append(candidate)
    return {
        "schema": "implicit-reasoning-feature-coverage/1.0",
        "entry": sample["entry"],
        "uid": feature["uid"],
        "status": "counterfactual_candidates_detected" if candidates else "no_inference_relation_detected",
        "candidates": candidates,
        "counterfactuals_are_questions_not_expert_answers": True,
        "automatic_rule_writeback": False,
        "writeback_eligible": False,
    }


def audit(library):
    vocabulary = phase_vocabulary(library)
    control_profiles = build_control_profiles(library, vocabulary)
    candidates = []
    coverage = []
    for sample in library["samples"]:
        for sentence in sample.get("sentences") or []:
            candidate = build_candidate(sample, sentence, vocabulary)
            if candidate:
                controls = positive_controls(candidate, control_profiles)
                candidate["reference_controls"] = controls
                if not controls and "reference_controls" not in candidate["missing_links"]:
                    candidate["missing_links"].append("reference_controls")
                candidates.append(candidate)
            coverage.append({
                "entry": sample["entry"], "sentence_id": sentence["id"],
                "role": "implicit_reasoning_candidate" if candidate else "no_implicit_inference_pattern_match",
                "candidate_id": candidate["candidate_id"] if candidate else "",
                "source_text": sentence["text"],
            })
    summary = {
        "schema": "implicit-reasoning-coverage/1.0",
        "library_revision": library["version_control"]["revision"],
        "samples": len(library["samples"]),
        "sentences": len(coverage),
        "candidates": len(candidates),
        "observation_kinds": dict(sorted(collections.Counter(row["observation_kind"] for row in candidates).items())),
        "hypothesis_types": dict(sorted(collections.Counter(row["hypothesis_type"] for row in candidates).items())),
        "missing_links": dict(sorted(collections.Counter(link for row in candidates for link in row["missing_links"]).items())),
        "with_parent_candidates": sum(bool(row["parent_candidates"]) for row in candidates),
        "with_reference_controls": sum(bool(row["reference_controls"]) for row in candidates),
        "linked_executable_rules": sum(bool(row["existing_rule_links"]) for row in candidates),
        "pending_expert_confirmation": len(candidates),
        "band_order_inferred_from_controls": False,
        "coexistence_model_inferred_from_controls": False,
        "independent_expert_validation": False,
        "writeback_eligible_objects": 0,
        "main_library_modified": False,
        "boundary": "Deterministic counterfactual candidate generation. Missing links remain missing; no scientific relation is inferred solely from text or controls.",
    }
    return {"candidates": candidates, "coverage": coverage, "summary": summary}


def write_outputs(result, out):
    out.mkdir(parents=True, exist_ok=False)
    for name in ("candidates", "summary"):
        (out / f"{name}.json").write_text(json.dumps(result[name], ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    with (out / "sentence_coverage.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["entry", "sentence_id", "role", "candidate_id", "source_text"])
        writer.writeheader()
        writer.writerows(result["coverage"])
    with (out / "counterfactual_queue.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        fields = ["candidate_id", "entry", "sentence_id", "observation_kind", "hypothesis_type", "phase_candidates", "parent_uids", "existing_rule_links", "missing_links", "obligation_id", "question", "required_evidence", "review_status", "source_text"]
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for candidate in result["candidates"]:
            for obligation in candidate["counterfactual_obligations"]:
                writer.writerow({
                    "candidate_id": candidate["candidate_id"], "entry": candidate["entry"], "sentence_id": candidate["sentence_id"],
                    "observation_kind": candidate["observation_kind"], "hypothesis_type": candidate["hypothesis_type"],
                    "phase_candidates": ";".join(candidate["phase_candidates"]),
                    "parent_uids": ";".join(row["uid"] for row in candidate["parent_candidates"]),
                    "existing_rule_links": ";".join(candidate["existing_rule_links"]),
                    "missing_links": ";".join(candidate["missing_links"]),
                    "obligation_id": obligation["id"], "question": obligation["question"],
                    "required_evidence": obligation["required_evidence"], "review_status": candidate["review_status"],
                    "source_text": candidate["source_text"],
                })
    print(json.dumps(result["summary"], ensure_ascii=False, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, default=ROOT / "sample_parse_library.json")
    parser.add_argument("--out", type=Path, required=True, help="new output directory")
    args = parser.parse_args()
    library = json.loads(args.library.read_text(encoding="utf-8"))
    write_outputs(audit(library), args.out.resolve())


if __name__ == "__main__":
    main()
