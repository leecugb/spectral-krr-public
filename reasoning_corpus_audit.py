#!/usr/bin/env python3
"""Enumerate every corpus sentence and extract auditable reasoning candidates.

This is a deterministic, high-recall pre-audit, not an LLM vote or an expert
adjudication.  Every sentence remains in the index.  Candidates preserve source
text, feature links, required evidence and forbidden inferences; existing rule
links never imply that the current sentence has been independently validated.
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
import inference_reproduction as IR

SPECTRAL = re.compile(r"spectrum|spectral|absorption|band|reflectance|continuum|micron|µm|wavelength|OH|Fe|water|hydroxyl", re.I)
CITATION = re.compile(r"^(?:see\b|references?\b|published by\b)|^[A-Z][A-Za-z\-]+,\s*(?:[A-Z]\.\s*)+.*(?:18|19|20)\d\d", re.I)
TENTATIVE = re.compile(r"\b(?:could|possibly|possibility|may|might|probably|uncertain|suggest|apparently)\b", re.I)
NEGATIVE = re.compile(r"no evidence|not evident|lack(?:s|ing)?(?:\s+\w+){0,4}\s+band|\bno\s+(?:\w+\s+){0,2}bands?\b|no .*absorption|absence|cannot be discerned|not detectable", re.I)
FUNCTION = re.compile(r"as a function of|depends? on|correlat|varies? with|vary with|with increasing|with decreasing|related to|linked to|tracks?|controlled by", re.I)
POSITION_FUNCTION = re.compile(r"as a function of|depends? on|correlat|varies? with|vary with|with increasing|with decreasing|controlled by|tracks?", re.I)
POSITION = re.compile(r"position|wavelength|center|centre|shift|moves?|moved|longer wavelength|shorter wavelength", re.I)
COMPOSITION = re.compile(
    r"\bNa and K\b|\bNa/K\b|\bcomposition(?:al)?\b|\bsubstitut\w*\b|\bsolid solution\b|\bFo\d+\b|"
    r"\bforsterite\b|\bfayalite\b|\bAl(?:uminum)?\b|\bFe(?:\+?2|\+?3|II|III)?\b|\bMg\b|\bCa\b|"
    r"\bK content\b|\bNa content\b|\btrace elements?\b|\brare earth\b|\bREE\b|"
    r"\bmontmorillonite\b|\bkaolinite\b|\bcalcite\b|\bclay\b|\borganics?\b|\bquartz\b|\bchlorophyll\b",
    re.I,
)
DEPTH = re.compile(r"\bdepth\b|deepen|intens|stronger|weaker|strong|weak|saturat", re.I)
TEMPERATURE = re.compile(r"formation temperatures?|crystalli[sz]ation temperatures?|\btemperatures?\b|\bheated\b|\bheating\b|\bthermal\b", re.I)
POSITION_TEMPERATURE_LINK = re.compile(
    r"(?:position|wavelength|center|centre|shift)\s+(?:\w+\s+){0,6}(?:as a function of|depends? on|varies? with|correlates? with)\s+(?:formation\s+|crystalli[sz]ation\s+)?temperature",
    re.I,
)
GRAIN = re.compile(r"grain size|particle size|coarse|coarser|fine |finer|powder|fiber size", re.I)
REFLECTANCE_LEVEL = re.compile(r"reflectance|reflectivity|scattering|opaque", re.I)
INSTRUMENT = re.compile(r"Beckman|Nicolet|FTIR|ASD(?:FR|NG|HR)?\b|spectrometer|sensor", re.I)
ABUNDANCE = re.compile(r"\babundance\b|\bconcentration\b|\bwt\s*%|\bweight percent\b|\bamount\b|\btrace levels\b|\btrace contaminants?\b|\bcomponent fraction\b", re.I)
COATING = re.compile(r"coating|coated|underlying|underlayer|transparent|transmission edge|mask|interference from|desert varnish", re.I)
MIXTURE = re.compile(r"\bmixture\b|\bmixed\b|\bareal\b|\bintimate\b|two .*phase|multiple phases|component|dominated by|dominates", re.I)
ARTIFACT = re.compile(r"ringing|interference|thin film|spectral resolution|reliable spectrum|water vapor|detector|polariz|orientation|continuum|band ratio|\bratios?\b|\bratioed\b|\bratioing\b|noise|calibrat|atmospheric", re.I)
COMPARISON = re.compile(r"compared (?:to|with)|relative to|than in sample|other samples|other micas|other minerals|similar to|same as|reference sample|latter|former|less than that|resembles", re.I)
MECHANISM = re.compile(r"due to|because|attributable|caused by|results? from|arise from|indicative of|may indicate|probably related|characteristic of|diagnostic of|suggest", re.I)
WATER_PAIR = re.compile(r"1\.4|1\.9|water|hydroxyl|\bOH\b", re.I)
MICA = re.compile(r"muscovite|phlogopite|biotite|illite|mica|sericite|paragonite|lepidolite|glauconite|trioctahedral|dioctahedral|AlOH|MgOH", re.I)


def modality(text):
    return "tentative" if TENTATIVE.search(text) else "assertive"


def sentence_role(text, candidate_count):
    if CITATION.search(text.strip()):
        return "citation_or_bibliography"
    if candidate_count:
        return "reasoning_candidate_detected"
    if SPECTRAL.search(text):
        return "spectral_observation_or_attribution_without_relation_rule_match"
    return "sample_context_or_other_no_rule_pattern_match"


def add_candidate(candidates, predicate, observable, hypothesis, review_tier, required, forbidden, patterns, strength="explicit_relation"):
    candidates.append({
        "predicate": predicate,
        "observable": observable,
        "hypothesis_scope": hypothesis,
        "review_tier": review_tier,
        "relation_strength": strength,
        "required_evidence": required,
        "forbidden_inference": forbidden,
        "match_patterns": patterns,
    })


def extract_reasoning(entry, text):
    candidates = []
    has_function = bool(FUNCTION.search(text))
    position_function = POSITION_FUNCTION.search(text)
    shift_causal = re.search(r"shift", text, re.I) and re.search(r"because|due to|caused by|with increasing|with decreasing|as a function|substitut", text, re.I)
    if POSITION.search(text) and COMPOSITION.search(text) and (position_function or shift_causal):
        add_candidate(
            candidates, "position_composition_relation", "raw_and_CR_band_position", "composition_or_substitution", "cross_sample_series_review",
            ["same_band_identity", "independent_composition_series", "instrument_matching", "raw_and_CR_positions", "independent_holdout"],
            "one_band_position_uniquely_determines_composition_or_supports_uncalibrated_extrapolation",
            ["POSITION", "COMPOSITION", "FUNCTION_OR_SHIFT"],
        )
    if POSITION.search(text) and INSTRUMENT.search(text) and (COMPARISON.search(text) or re.search(r"shift|accurate|calibrat", text, re.I)):
        add_candidate(
            candidates, "position_instrument_calibration", "raw_and_CR_position_across_instruments", "instrument_wavelength_calibration_and_sampling", "measurement_precondition_review",
            ["known_calibration_band", "instrument_axis_provenance", "spectral_sampling", "FWHM", "raw_and_CR_positions"],
            "cross_instrument_band_offset_is_directly_a_composition_or_mechanism_shift",
            ["POSITION", "INSTRUMENT", "COMPARISON_OR_ACCURACY"], "measurement_constraint",
        )
    if DEPTH.search(text) and TEMPERATURE.search(text):
        add_candidate(
            candidates, "depth_temperature_relation", "matched_geometry_band_depth", "relative_crystallization_or_formation_temperature", "controlled_comparison_review",
            ["same_band_identity", "same_instrument_and_geometry", "composition_and_phase_controls", "grain_size_and_saturation", "independent_temperature_reference"],
            "band_depth_directly_measures_absolute_temperature",
            ["DEPTH", "TEMPERATURE"], "tentative_relation" if TENTATIVE.search(text) else "explicit_relation",
        )
    if POSITION_TEMPERATURE_LINK.search(text):
        add_candidate(
            candidates, "position_temperature_relation", "raw_and_CR_band_position", "temperature_dependent_structure_or_composition", "controlled_comparison_review",
            ["temperature_series", "same_band_identity", "instrument_matching", "composition_control"],
            "band_position_is_an_absolute_temperature_meter",
            ["POSITION", "TEMPERATURE", "FUNCTION"],
        )
    if DEPTH.search(text) and GRAIN.search(text) and re.search(r"with increasing|with decreasing|because|compared|progressively|become|more |less |results?|caus|most intense|increase|decrease", text, re.I):
        add_candidate(
            candidates, "depth_grain_size_relation", "depth_intensity_or_saturation", "grain_size_scattering_and_saturation", "cross_configuration_review",
            ["grain_size_series", "same_record_geometry", "saturation_review", "composition_control"],
            "band_depth_changes_monotonically_with_grain_size_in_all_regions",
            ["DEPTH", "GRAIN"],
        )
    if REFLECTANCE_LEVEL.search(text) and GRAIN.search(text) and re.search(r"with increasing|with decreasing|because|compared|progressively|become|more |less |results?|caus|most intense|increase|decrease", text, re.I):
        add_candidate(
            candidates, "reflectance_grain_size_relation", "reflectance_level_or_scattering", "grain_size_scattering_and_opaque_behavior", "cross_configuration_review",
            ["grain_size_series", "reflectance_measurement_geometry", "instrument_matching", "composition_control"],
            "reflectance_level_is_a_unique_grain_size_or_abundance_measurement",
            ["REFLECTANCE_LEVEL", "GRAIN", "RELATION"],
        )
    if DEPTH.search(text) and ABUNDANCE.search(text) and (has_function or re.search(r"increas|decreas|deepen|stronger|weaker", text, re.I)):
        add_candidate(
            candidates, "depth_abundance_relation", "band_depth_or_relative_intensity", "abundance_or_component_dominance", "mixture_model_review",
            ["independent_abundance", "mixture_model", "same_record_geometry", "grain_size_and_saturation"],
            "single_band_depth_directly_quantifies_abundance",
            ["DEPTH", "ABUNDANCE", "RELATION"],
        )
    if WATER_PAIR.search(text) and re.search(r"1\.4", text) and re.search(r"1\.9", text) and re.search(r"water|hydroxyl|\bOH\b", text, re.I):
        add_candidate(
            candidates, "water_hydroxyl_cross_constraint", "same_record_1.4_and_1.9_bands", "water_vs_hydroxyl_phase_candidate", "same_record_cross_constraint",
            ["same_record_1.4um", "same_record_1.9um", "noise_floor", "phase_context"],
            "1.4um_band_alone_proves_molecular_water_or_noise_level_proves_physical_absence",
            ["1.4_AND_1.9", "WATER_OR_OH"], "cross_constraint",
        )
    if COATING.search(text):
        add_candidate(
            candidates, "coating_masking_scope", "region_transmission_and_band_visibility", "coating_underlayer_or_surface_masking", "physical_precondition_review",
            ["optical_thickness", "transmission_edge_behavior", "independent_phase_evidence", "region_scope"],
            "detected_band_uniquely_belongs_to_underlying_phase_or_coating_absorption_disproves_underlying_absence",
            ["COATING"], "scope_constraint",
        )
    if MIXTURE.search(text):
        add_candidate(
            candidates, "mixture_dominance_scope", "band_depth_position_and_component_dominance", "mixture_type_and_component_contributions", "mixture_model_review",
            ["mixture_type", "component_dominance", "scattering_context", "independent_phase_fraction"],
            "mixed_spectrum_has_linear_weight_fraction_interpretation_by_default",
            ["MIXTURE"], "scope_constraint",
        )
    if GRAIN.search(text) and not any(row["predicate"] == "depth_grain_size_relation" for row in candidates):
        add_candidate(
            candidates, "grain_size_measurement_scope", "cross_grain_band_position_depth_and_reliability", "measurement_configuration", "cross_configuration_review",
            ["grain_size_metadata", "cross_grain_reproduction", "instrument_matching"],
            "single_grain_record_is_configuration_independent_evidence",
            ["GRAIN"], "scope_constraint",
        )
    if ARTIFACT.search(text):
        add_candidate(
            candidates, "measurement_or_artifact_precondition", "resolution_sampling_noise_continuum_or_interference", "measurement_validity_and_artifact_control", "measurement_precondition_review",
            ["spectral_sampling", "FWHM", "SNR", "source_and_calibration", "artifact_review"],
            "underresolved_noisy_or_artifact_feature_is_a_confirmed_mineral_band",
            ["ARTIFACT"], "scope_constraint",
        )
    if NEGATIVE.search(text):
        add_candidate(
            candidates, "negative_evidence_scope", "coverage_geometry_position_and_noise", "band_or_phase_evidence_absence", "negative_evidence_review",
            ["record_coverage", "position_compatibility", "geometry_status_before_noise", "target_phase_scope"],
            "no_qualified_record_or_noise_level_equals_physical_absence",
            ["NEGATIVE"], "negative_constraint",
        )
    if COMPARISON.search(text):
        add_candidate(
            candidates, "cross_sample_comparison", "relative_position_depth_shape_or_presence", "reference_sample_or_series_comparison", "cross_sample_series_review",
            ["reference_sample_identity", "same_band_identity", "instrument_and_geometry_matching", "comparison_target"],
            "different_samples_or_records_are_directly_comparable_without_preconditions",
            ["COMPARISON"], "comparative_evidence",
        )
    if MECHANISM.search(text) and SPECTRAL.search(text):
        add_candidate(
            candidates, "mechanism_attribution_candidate", "band_set_position_depth_and_shape", "mineral_phase_or_physical_mechanism_H", "mechanism_hypothesis_review",
            ["independent_structural_evidence", "competing_explanations", "same_record_context", "physical_preconditions"],
            "spectral_similarity_or_single_band_uniquely_proves_H",
            ["MECHANISM"], "tentative_hypothesis" if TENTATIVE.search(text) else "mechanistic_explanation",
        )
    return candidates


def existing_links(entry, text, predicate):
    links = []
    lower_entry = entry.lower()
    if entry == CO.ENTRY:
        links.append(CO.RULE_ID)
    if entry in AR.SUPPORTED_ENTRIES and predicate in {"position_composition_relation", "depth_temperature_relation", "cross_sample_comparison"}:
        links.append(AR.RULE_ID)
    if entry in AT.TEMPERATURE_SERIES and predicate == "depth_temperature_relation":
        links.append(AT.RULE_ID)
    if predicate == "water_hydroxyl_cross_constraint":
        links.append("water_hydroxyl_pair")
        if re.search(r"rare earth|lanthanide|praseodymium|gadolinium|cerium|neodymium|samarium", entry + " " + text, re.I):
            links.append("water_rare_earth_competition")
    if predicate in {"depth_grain_size_relation", "reflectance_grain_size_relation"}:
        links.append("grain_size_nonmonotonic")
    if predicate == "reflectance_grain_size_relation":
        links.append("opaque_reflectance_grain_size")
    if predicate == "position_instrument_calibration":
        links.extend(["measurement_preconditions", "instrument_band_position_calibration"])
    if predicate == "depth_abundance_relation":
        links.append("depth_not_abundance")
    if predicate == "coating_masking_scope":
        links.append("coating_optical_thickness")
        if "goethite mpcma2-c" in lower_entry:
            links.append("layered_transmission_goethite")
    if predicate == "mixture_dominance_scope":
        links.append("mixture_model_required")
    if predicate == "negative_evidence_scope":
        links.append("negative_evidence")
    if predicate == "measurement_or_artifact_precondition":
        links.append("measurement_preconditions")
        if re.search(r"cannot be unambiguously assigned|cannot be done at this spectral resolution|not at any spectral resolution|at the spectral resolution|apparently lacks detectable", text, re.I):
            links.append("resolution_limited_identifiability")
        if re.search(r"ratio", text, re.I):
            links.append("ratio_artifact_control")
        if MICA.search(entry + " " + text) and re.search(r"ringing|interference", text, re.I):
            links.extend(["mica_oh_structure", "phlogopite_reliability"])
    if predicate == "mechanism_attribution_candidate" and re.search(r"jarosite", text, re.I) and re.search(r"2\.2|2\.3", text):
        links.append("jarosite_weak_combination")
    return list(dict.fromkeys(links))


def feature_projection(feature):
    vector = feature.get("vector") or {}
    return {
        "uid": feature.get("uid"),
        "feature_type": feature.get("feature_type"),
        "wavelength": feature.get("wavelength"),
        "status": feature.get("status"),
        "CR_center": vector.get("cr_band_pos") if isinstance(vector, dict) else None,
        "depth": vector.get("depth") if isinstance(vector, dict) else None,
    }


def candidate_id(entry, sentence_id, predicate):
    raw = json.dumps([entry, sentence_id, predicate], ensure_ascii=False)
    return "RC_" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def audit(library):
    sentences = []
    candidates = []
    for sample in library["samples"]:
        entry = sample["entry"]
        for sentence in sample.get("sentences") or []:
            sid = sentence["id"]
            text = sentence["text"]
            linked = [feature_projection(feature) for feature in sample.get("features") or [] if sid in (feature.get("sentence_ids") or [])]
            extracted = [] if CITATION.search(text.strip()) else extract_reasoning(entry, text)
            sentence_record = {
                "entry": entry,
                "sentence_id": sid,
                "source_section": sentence.get("source_section", "SPECTROSCOPIC_DISCUSSION"),
                "text": text,
                "text_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                "modality": modality(text),
                "role": sentence_role(text, len(extracted)),
                "linked_features": linked,
                "feature_link_state": "same_sentence_features" if linked else "sample_level_or_no_direct_feature_anchor",
                "candidate_predicates": [row["predicate"] for row in extracted],
                "candidate_count": len(extracted),
                "main_library_modified": False,
            }
            sentences.append(sentence_record)
            for extracted_row in extracted:
                links = existing_links(entry, text, extracted_row["predicate"])
                candidates.append({
                    "candidate_id": candidate_id(entry, sid, extracted_row["predicate"]),
                    "entry": entry,
                    "sentence_id": sid,
                    "source_section": sentence_record["source_section"],
                    "source_text": text,
                    "source_modality": sentence_record["modality"],
                    "linked_features": linked,
                    **extracted_row,
                    "existing_rule_links": links,
                    "implementation_state": "linked_existing_rule_current_sentence_not_revalidated" if links else "new_candidate_not_executable",
                    "review_status": "pending_expert_confirmation",
                    "independent_expert_validation": False,
                    "writeback_eligible": False,
                })
    predicate_counts = collections.Counter(row["predicate"] for row in candidates)
    role_counts = collections.Counter(row["role"] for row in sentences)
    review_tiers = collections.Counter(row["review_tier"] for row in candidates)
    modality_counts = collections.Counter(row["source_modality"] for row in candidates)
    implementation = collections.Counter(row["implementation_state"] for row in candidates)
    return {
        "sentences": sentences,
        "candidates": candidates,
        "summary": {
            "schema": "reasoning-corpus-sentence-audit/1.0",
            "library_revision": library["version_control"]["revision"],
            "scientific_content_sha256": IR.content_sha256(library),
            "samples": len(library["samples"]),
            "sentences": len(sentences),
            "features": sum(len(sample.get("features") or []) for sample in library["samples"]),
            "sentences_with_candidates": sum(bool(row["candidate_count"]) for row in sentences),
            "reasoning_candidates": len(candidates),
            "predicate_counts": dict(sorted(predicate_counts.items())),
            "sentence_roles": dict(sorted(role_counts.items())),
            "review_tiers": dict(sorted(review_tiers.items())),
            "source_modality": dict(sorted(modality_counts.items())),
            "implementation_states": dict(sorted(implementation.items())),
            "sentences_with_same_sentence_features": sum(bool(row["linked_features"]) for row in sentences),
            "sample_level_or_unanchored_sentences": sum(not bool(row["linked_features"]) for row in sentences),
            "pending_expert_confirmation": len(candidates),
            "independent_expert_validation": False,
            "writeback_eligible_objects": 0,
            "main_library_modified": False,
            "boundary": "Deterministic high-recall pre-audit of every sentence. Pattern matches are reasoning candidates, not expert-approved rules or accuracy evidence.",
        },
    }


def write_outputs(result, out):
    out.mkdir(parents=True, exist_ok=False)
    for name in ("sentences", "candidates", "summary"):
        (out / f"{name}.json").write_text(json.dumps(result[name], ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    with (out / "sentence_index.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        fields = ["entry", "sentence_id", "source_section", "role", "modality", "candidate_predicates", "linked_feature_uids", "text"]
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in result["sentences"]:
            writer.writerow({
                "entry": row["entry"], "sentence_id": row["sentence_id"], "source_section": row["source_section"],
                "role": row["role"], "modality": row["modality"],
                "candidate_predicates": ";".join(row["candidate_predicates"]),
                "linked_feature_uids": ";".join(feature["uid"] for feature in row["linked_features"]),
                "text": row["text"],
            })
    with (out / "candidate_review_queue.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        fields = ["candidate_id", "entry", "sentence_id", "predicate", "review_tier", "source_modality", "implementation_state", "existing_rule_links", "linked_feature_uids", "required_evidence", "forbidden_inference", "review_status", "source_text"]
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in result["candidates"]:
            writer.writerow({
                "candidate_id": row["candidate_id"], "entry": row["entry"], "sentence_id": row["sentence_id"],
                "predicate": row["predicate"], "review_tier": row["review_tier"], "source_modality": row["source_modality"],
                "implementation_state": row["implementation_state"], "existing_rule_links": ";".join(row["existing_rule_links"]),
                "linked_feature_uids": ";".join(feature["uid"] for feature in row["linked_features"]),
                "required_evidence": ";".join(row["required_evidence"]),
                "forbidden_inference": row["forbidden_inference"], "review_status": row["review_status"], "source_text": row["source_text"],
            })
    print(json.dumps(result["summary"], ensure_ascii=False, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, default=ROOT / "sample_parse_library.json")
    parser.add_argument("--out", type=Path, required=True, help="new output directory")
    args = parser.parse_args()
    library = json.loads(args.library.read_text(encoding="utf-8"))
    result = audit(library)
    write_outputs(result, args.out.resolve())


if __name__ == "__main__":
    main()
