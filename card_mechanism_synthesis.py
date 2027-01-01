#!/usr/bin/env python3
"""Rebuild each parse card as a source-bounded, cross-sentence mechanism model.

This is a read-only semantic synthesis pass, not a new expert adjudication.  It
keeps source sentences and feature identities unchanged, attaches prior AI
reviews only when their source text still matches exactly, and never writes a
generated mechanism to the main library.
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
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
import implicit_reasoning as IMF

SCHEMA = "card-mechanism-synthesis/1.0"
OUT_NAME = "card-mechanism-synthesis-v3"

FACETS = {
    "overall_spectrum": re.compile(r"\b(?:overall spectrum|spectrum (?:is|was|appears|looks|has|have|displays|shows|exhibits)|spectra (?:are|were|appear|look|display|show|exhibit)|typical for)\b", re.I),
    "water_hydroxyl_structure": re.compile(r"\b(?:water|hydroxyl|hydrated|hydration|H2O|OH)\b", re.I),
    "electronic_iron_state": re.compile(r"\b(?:ferric|ferrous|iron|Fe\s*2\+?|Fe\s*3\+?|charge.transfer|crystal.field)\b", re.I),
    "composition_substitution": re.compile(r"\b(?:composition|solid.solution|substitut|Na/K|Na and K|octahedral|forsterite|Fo\d+)\b", re.I),
    "formation_temperature": re.compile(r"\b(?:formation|crystalli[sz]ation|temperature|thermal|synthesis|synthetic)\b", re.I),
    "mixture_superposition": re.compile(r"\b(?:mixture|mixed|coexist|overlap|superimpos|coating|coated|contaminat|unaltered)\b", re.I),
    "grain_size_scattering": re.compile(r"\b(?:grain|particle|grain.size|scattering|scatter|opaque)\b", re.I),
    "peak_edge_continuum_shape": re.compile(r"\b(?:peak|edge|fall.?off|drop.?off|shoulder|continuum|reflectance.maximum|inflection)\b", re.I),
    "saturation": re.compile(r"\bsaturat", re.I),
    "measurement_artifact_resolution": re.compile(r"\b(?:artifact|noise|instrument|resolution|sampling|calibrat|atmospher|detector|splice)\b", re.I),
    "absence_or_detection_limit": re.compile(r"\b(?:lack|lacks|lacking|absence|absent|no evidence|not detectable|undetect|detection.limit|difficult to detect)\b", re.I),
    "alteration_process": re.compile(r"\b(?:alteration|altered|weathering|weathered|oxidation|oxidized|serpentini[sz]ation|carbonatization|hydrothermal)\b", re.I),
}

# This is a compact scientific restatement of the expert-given Serpentine model,
# not a raw session transcript and not a new main-library assertion.
CURATED_MODELS = {
    "Serpentine HS8": {
        "model_id": "serpentine_serpentinization_with_possible_carbonation",
        "source_basis": "User expert clarification on 2026-12-21, grounded in S01-S05; Clark (1999) §3.1.2 for the shared charge-transfer blue-edge mechanism; endpoint-linear CR peak protocol confirmed on 2026-12-29",
        "integrated_model": "含角闪石的超基性原岩经水热蛇纹石化后，蛇纹石主导整体光谱；铁组分可由蚀变矿物继承，也可能部分保存在少量未蚀变角闪石中；含CO2流体参与时可能叠加碳酸盐化并形成少量菱镁矿。073蓝端下降与006的Fe2+电荷转移吸收边共享Clark电荷转移紫外中心—可见光翼机制候选，但具体Fe价态和离子对不能由峰形唯一确定。",
        "diagnostic_model": "UV–NIR整体谱形与1.4 µm及长波OH/含水结构带支持蛇纹石主体；约0.7和1.0 µm弱带提供Fe3+/Fe2+及其赋存状态线索；约4.0 µm弱吸收仅作菱镁矿化辅助候选；约0.5 µm反射峰是蓝端陡降与长波侧Fe3+宽吸收共同塑形的表观局部极大值。F008使用当前指纹端点直线连续统和最高CR点定义反射峰中心；蓝端下降与006共享电荷转移吸收翼机制，另一侧的Fe3+近红外带条件不与006的F008饱和吸收混同。",
        "diagnostic_combination": ["S01", "S02", "S03", "S04", "S05"],
        "mechanism_links": [
            {"from": ["S03"], "to": ["S05"], "type": "iron_band_and_apparent_peak_coupling", "basis": "expert_given_combined_effect", "support_effect": "mechanistic_coherence"},
            {"from": ["S03", "S05"], "to": ["F008"], "type": "ferric_NIR_band_and_blue_falloff_shape_visible_peak", "basis": "source_sentence_S05_and_user_geometry_confirmation", "support_effect": "mechanistic_coherence"},
            {"from": ["Clark_charge_transfer_UV_center_visible_wing"], "to": ["F008"], "type": "shared_charge_transfer_wing_forms_blue_absorption_edge", "basis": "Clark_1999_section_3.1.2_and_user_adjudication_2026-12-29", "support_effect": "mechanistic_coherence"},
            {"from": ["S01", "S04"], "to": ["S02"], "type": "serpentinization_with_possible_carbonation", "basis": "expert_given_genetic_model", "support_effect": "mechanistic_coherence"},
        ],
        "unresolved": [
            "原生铁继承与残留角闪石贡献仍需独立物相证据区分。",
            "菱镁矿化及CO2参与是成因候选；当前4.0 µm完整NIC4复算未形成合格强证据。",
            "弱铁带不能单独定量反演Fe3+/Fe2+比例或氧化还原环境。",
        ],
    },
    "Chlorite+Muscovite CU93-65A": {
        "model_id": "chlorite_fe_saturation_charge_transfer_peak",
        "source_basis": "Clark (1999), Principles of Spectroscopy §3.1.2 Charge Transfer Absorptions; user expert application to current F008/F009 on 2026-12-29",
        "integrated_model": "F009的局部反射峰由F008的饱和吸收与Fe2+电荷转移吸收共同塑形；后者吸收中心通常位于紫外，吸收翼延伸进入可见光区。F009峰位不是电荷转移吸收中心。006的电荷转移吸收边与073的蓝端下降共享Clark UV中心—可见光翼机制，但另一侧吸收条件及具体价态结论保持区分。",
        "diagnostic_model": "F008作为饱和吸收机制输入，Fe2+电荷转移紫外中心/可见光翼作为另一机制输入，共同连接到F009的端点直线连续统CR向上峰形；F008不是F009的父子组分，机制链接不构成独立物相或成因证明。与073共享的是电荷转移吸收边机制，不是F008饱和吸收条件或Fe价态证明。",
        "diagnostic_combination": ["F008", "F009"],
        "mechanism_links": [
            {"from": ["F008", "Clark_charge_transfer_UV_center_visible_wing"], "to": ["F009"], "type": "shared_Clark_charge_transfer_edge_and_F008_saturation_shape_F009_peak", "basis": "Clark_1999_section_3.1.2_and_expert_given_user_2026-12-29", "support_effect": "mechanistic_coherence"}
        ],
        "unresolved": [
            "吸收饱和、Fe2+电荷转移贡献及其相对强度仍需独立物理证据；吸收饱和不等于探测器饱和。",
            "F009峰位本身不唯一确认Fe2+、绿泥石身份或唯一成因过程。",
        ],
    },
    "Kaol+Musc_intimate CU93-5C": {
        "model_id": "kaolinite_muscovite_slope_break_superposition",
        "source_basis": "Current S01/S02, user expert clarification on 2026-12-27 and raw slope-break/superposition clarification on 2026-12-30",
        "integrated_model": "F004与F005为高岭石肩部吸收，分别叠加在2.2与1.4 µm复合主带上。2.17和1.40 µm的raw坡折是吸收带叠加的直接光谱形态依据；1.387和2.159 µm局部CR极值仅为辅助形态。白云母增强复合主带，使高岭石肩部相对强度降低并产生halloysite-like外观，但不证明埃洛石身份或结构结晶度。",
        "diagnostic_model": "以母带区间、raw坡折点、左右坡率及翼窗敏感性为主证据，局部CR极值和相对深度为辅助证据。F004连接现有F001的2.2 µm复合主带；F005只连接同记录1.413 µm母带几何，不虚构1.4 µm父带UID。坡折直接支持叠加形态，具体矿物归属仍由专家模型和伴生带约束。",
        "diagnostic_combination": ["F001", "F002", "F003", "F004", "F005"],
        "mechanism_links": [
            {"from": ["F001"], "to": ["F004"], "type": "raw_slope_break_direct_morphology_of_absorption_band_superposition", "basis": "user_expert_adjudication_2026-12-30", "support_effect": "mechanistic_coherence"},
            {"from": ["same_record_1.413um_composite_main"], "to": ["F005"], "type": "raw_slope_break_direct_morphology_of_absorption_band_superposition", "basis": "user_expert_adjudication_2026-12-30_without_new_parent_uid", "support_effect": "mechanistic_coherence"},
            {"from": ["muscovite_superimposed_composite_main"], "to": ["F004", "F005"], "type": "composite_main_strengthening_weakens_relative_kaolinite_shoulder_appearance", "basis": "user_expert_model_2026-12-27", "support_effect": "mechanistic_coherence"}
        ],
        "unresolved": [
            "绝对肩强削弱量需要纯相或混合系列参照；坡折不提供唯一物相或结晶度确认。",
            "1.4 µm母带尚无独立UID，禁止把2.2 µm F001复用为其父带。",
            "F003仍保持provisional，原生弱支持不自动改变卡片状态。",
        ],
    },
    "Illite IMt-1": {
        "model_id": "illite_imt1_fe_rich_model",
        "source_basis": "User expert clarification on 2026-12-20; illite_fe_rich.py expert_model()",
        "integrated_model": "IMt-1是富Fe伊利石。2.21 µm为长移的Al–OH主带／复合带，2.26 µm Fe–OH带嵌套于其长波侧形成肩部；0.73和1.10 µm附近为强Fe2+吸收，0.56至0.35 µm为陡降吸收边，0.56 µm附近反射峰与两侧饱和吸收的专家机制候选相连。",
        "diagnostic_model": "必须以主带长移、Fe–OH嵌套肩、Fe2+强带、短波吸收边和反射峰的联合结构支持富Fe伊利石模型；肩的嵌套是预期几何而非重复错误，任何单带都不足以独立证明Fe占位或富Fe成分。",
        "diagnostic_combination": ["F006", "F003", "F001", "F002", "F004", "edge_0.56_0.35"],
        "mechanism_links": [
            {"from": ["F006"], "to": ["F003"], "type": "parent_nested_long_side_FeOH_shoulder", "basis": "expert_given", "support_effect": "mechanistic_coherence"},
            {"from": ["F001", "F002", "edge_0.56_0.35"], "to": ["F004"], "type": "Fe_bands_edge_and_saturation_flanked_peak_candidate", "basis": "expert_given", "support_effect": "mechanistic_coherence"},
        ],
        "unresolved": ["Fe价态、位点占据、绝对成分和饱和机制仍需独立结构及测量证据。"],
    },
    "Chalcedony CU91-6A": {
        "model_id": "chalcedony_opal_overlap_shoulder",
        "source_basis": "User expert clarification on 2026-12-20; chalcedony_opal.py",
        "integrated_model": "Chalcedony的OH一级倍频母带位于1.4211 µm；opal的相应带位更长，两者共存时opal带可叠加在Chalcedony母带长波侧形成肩部。",
        "diagnostic_model": "先确认母带，再评价长波肩的相对位置、嵌套几何和显著性。本案例肩不显著只支持opal低含量或低于可靠检测限的候选，不能推出物理不存在或绝对含量。",
        "diagnostic_combination": ["F001", "F002"],
        "mechanism_links": [{"from": ["F001"], "to": ["F002"], "type": "coexisting_phase_long_side_overlap_shoulder", "basis": "expert_given", "support_effect": "mechanistic_coherence"}],
        "unresolved": ["肩显著性、opal/cristobalite竞争归属和检测限仍需同记录参照与独立物相证据。"],
    },
    "Alunite+Dickite  MV99-6-26b": {
        "model_id": "alunite_dickite_truncated_doublet_shoulder",
        "source_basis": "Current card structure F003.truncated_by_uid=F005 and user expert adjudication on 2026-12-29",
        "integrated_model": "明矾石1.45 µm双带的短波成员被地开石1.4 µm双带的长波成员截切，形成F008肩部形态；明矾石长波成员保持完整。F005是地开石双带，F003通过truncated_by_uid=F005指向截切者。",
        "diagnostic_model": "F003为被截切的明矾石双带，F005为地开石截切者，F008为截切肩部几何载体。三者是关系链接而非父子组分或独立证据；F008不构成独立反射峰，也不证明被截切成员物理不存在。",
        "diagnostic_combination": ["F003", "F005", "F008"],
        "mechanism_links": [
            {"from": ["F005"], "to": ["F003"], "type": "dickite_long_member_truncates_alunite_short_member", "basis": "current_card_truncated_by_uid_and_user_adjudication", "support_effect": "mechanistic_coherence"},
            {"from": ["F003", "F005"], "to": ["F008"], "type": "truncation_produces_local_CR_shoulder_morphology", "basis": "expert_given_user_2026-12-29", "support_effect": "mechanistic_coherence"}
        ],
        "unresolved": ["截切前后成员归属、相对强度和几何显著性仍需同记录raw/CR约束；F008不唯一确认矿物身份或截切机制。"],
    },
    "Goethite MPCMA2-C M-Crsgrad2": {
        "model_id": "layered_transmission_goethite",
        "source_basis": "User expert clarification in the project interaction history; expert_rules.json layered_transmission_goethite",
        "integrated_model": "Goethite覆层在约0.3–1.4 µm区域遮蔽并主导光谱；在约1.4–2.5 µm区域可逐渐变得透明，使下伏jarosite等物相的特征显现。",
        "diagnostic_model": "应按区域分别解释覆层主导、透射边和下伏矿物吸收，不能把短波遮蔽写成下伏物相物理不存在。2.265 µm为正确带位，原语料2.65 µm为已明确指出的笔误。",
        "diagnostic_combination": ["regional_masking", "transmission_edge", "underlying_2.265um"],
        "mechanism_links": [{"from": ["goethite_coating"], "to": ["underlying_jarosite"], "type": "wavelength_dependent_masking_and_transmission", "basis": "expert_given", "support_effect": "mechanistic_coherence"}],
        "unresolved": ["覆层厚度、透射边行为和独立物相证据仍需联合约束。"],
    },
}

EXPERT_RULE_ATTACHMENTS = {
    "Illite IMt-1": ["illite_imt1_fe_rich_model", "mica_octahedral_Al_band_position"],
    "Chalcedony CU91-6A": ["chalcedony_opal_overlap_shoulder"],
    "Goethite MPCMA2-C M-Crsgrad2": ["layered_transmission_goethite"],
    "Jarosite GDS732 K 200CSyn6hr": ["jarosite_hydronium_fe_defect_coupling"],
    "MedHi Al-muscovite +others CU91-252D": ["mica_octahedral_Al_band_position"],
    "Medlow Al-muscovite CU91-250A": ["mica_octahedral_Al_band_position"],
    "Muscovite CU98-8H low-Al + quartz": ["mica_octahedral_Al_band_position"],
    "Chlorite+Muscovite CU93-65A": ["mica_octahedral_Al_band_position"],
    "Illite CU00-5B Hi-Al+Quartz": ["mica_octahedral_Al_band_position", "resolution_limited_identifiability"],
    "Alunite0.73K+.27Na CU91-217D": ["alunite_na_k_position_temperature_depth"],
}


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sentence_facets(text):
    facets = [name for name, pattern in FACETS.items() if pattern.search(text)]
    if (
        "overall_spectrum" not in facets
        and re.search(r"\b(?:UV|NIR|ultra\s*violet)\b", text, re.I)
        and re.search(r"\bspectr(?:um|a)\b", text, re.I)
        and not re.search(r"spectral purity", text, re.I)
    ):
        facets.append("overall_spectrum")
    return facets


def load_prior_reviews():
    base = ROOT / "reports" / "implicit-candidate-review-v1"
    first_path = base / "reviews.json"
    first = json.loads(first_path.read_text(encoding="utf-8")) if first_path.is_file() else []
    second = []
    for relative in ("p1_second_review/p1_reviews.json", "p2_second_review/reviews.json", "p3_second_review/reviews.json"):
        path = base / relative
        if path.is_file():
            rows = json.loads(path.read_text(encoding="utf-8"))
            second.extend(dict(row, review_file=relative) for row in rows)
    first_by_id = {row["candidate_id"]: row for row in first}
    second_by_id = {}
    for row in second:
        old = second_by_id.get(row["candidate_id"])
        if old and old != row:
            raise ValueError(f"conflicting second reviews: {row['candidate_id']}")
        second_by_id[row["candidate_id"]] = row
    return first_by_id, second_by_id


def prior_review(candidate, source_text, first_by_id, second_by_id):
    """Prior reviews are reusable only for the identical immutable sentence."""
    if not candidate:
        return None
    cid = candidate["candidate_id"]
    first = first_by_id.get(cid)
    second = second_by_id.get(cid)
    for row in (first, second):
        if row and row.get("source_text") not in (None, source_text):
            return {"status": "source_mismatch_prior_review_not_attached", "candidate_id": cid}
    if not first and not second:
        return None
    return {
        "status": "AI_review_context_only_not_expert_gold",
        "candidate_id": cid,
        "first_disposition": (first or {}).get("effective_disposition_after_correction"),
        "second_disposition": (second or {}).get("second_disposition"),
        "residual_priority": (second or {}).get("residual_priority"),
        "scientific_assessment": (second or {}).get("scientific_assessment"),
        "required_next_evidence": (second or {}).get("required_next_evidence") or [],
        "independent_expert_validation": False,
        "writeback_eligible": False,
    }


def feature_record(feature):
    source = feature.get("source") or {}
    vector = feature.get("vector") or {}
    return {
        "uid": feature.get("uid"),
        "feature_type": feature.get("feature_type"),
        "wavelength": feature.get("wavelength"),
        "interval": feature.get("interval"),
        "polarity": feature.get("polarity"),
        "status": feature.get("status"),
        "sentence_ids": list(feature.get("sentence_ids") or []),
        "semantic": feature.get("semantic"),
        "computed_semantic": feature.get("computed_semantic"),
        "attributions": list(feature.get("attributions") or []),
        "modifiers": list(feature.get("modifiers") or []),
        "source": {key: source.get(key) for key in ("record", "sensor", "measurement", "wavelength_range")},
        "vector": {key: vector.get(key) for key in (
            "method", "center", "band_pos", "cr_band_pos", "raw_band_pos", "depth", "cr_depth", "width",
            "full_left", "full_right", "raw_at_endpoint", "cr_at_endpoint", "peak_pos", "prominence",
            "linear_slope", "start", "end",
        ) if key in vector},
        "identity_rule": "(entry,uid), never wavelength alone",
        "writeback_eligible": False,
    }


def cross_sentence_links(sentences):
    links = []
    overall = [row["sentence_id"] for row in sentences if "overall_spectrum" in row["facets"]]
    local = [row["sentence_id"] for row in sentences if row["observation_kind"] and row["sentence_id"] not in overall]
    if overall and local:
        links.append({
            "type": "overall_shape_plus_local_features_joint_diagnostic_candidate",
            "overall_sentence_ids": overall,
            "local_sentence_ids": local,
            "sufficiency_proven": False,
        })
    iron = [row["sentence_id"] for row in sentences if "electronic_iron_state" in row["facets"]]
    for row in sentences:
        if "peak_edge_continuum_shape" not in row["facets"]:
            continue
        text = row["source_text"]
        explicit = bool(re.search(r"combined effect|due to|caused by|results? from", text, re.I))
        if iron and explicit and re.search(r"ferric|ferrous|iron|Fe\s*3", text, re.I):
            links.append({
                "type": "electronic_band_blue_falloff_apparent_peak_candidate",
                "iron_sentence_ids": iron,
                "peak_sentence_id": row["sentence_id"],
                "basis": "explicit_source_mechanism_text",
                "mechanism_independently_proven": False,
            })
    phase_map = collections.defaultdict(list)
    for row in sentences:
        for phase in row["phase_candidates"]:
            phase_map[phase].append(row["sentence_id"])
    for phase, sids in sorted(phase_map.items()):
        if len(set(sids)) > 1:
            links.append({
                "type": "same_card_shared_phase_context",
                "phase_candidate": phase,
                "sentence_ids": sorted(set(sids)),
                "independent_observations_assumed": False,
            })
    return links


def build_card(sample, vocabulary, first_by_id, second_by_id):
    features = sample.get("features") or []
    by_uid = {feature["uid"]: feature for feature in features}
    if len(by_uid) != len(features):
        raise ValueError(f"duplicate feature uid in {sample['entry']}")
    sentences = []
    mechanism_candidates = []
    for sentence in sample.get("sentences") or []:
        text = sentence["text"]
        candidate = IMF.build_candidate(sample, sentence, vocabulary)
        explicit_features = [f["uid"] for f in features if sentence["id"] in (f.get("sentence_ids") or [])]
        parent_candidates = (candidate or {}).get("parent_candidates") or []
        is_citation = bool(IMF.CITATION.search(text.strip()))
        for parent in parent_candidates:
            if parent["uid"] not in by_uid:
                raise ValueError(f"unknown parent uid {parent['uid']} in {sample['entry']}:{sentence['id']}")
        row = {
            "sentence_id": sentence["id"],
            "source_text": text,
            "source_section": sentence.get("source_section"),
            "observation_kind": IMF.observation_kind(text),
            "observation_state": IMF.observation_state(text),
            "facets": [] if is_citation else sentence_facets(text),
            "is_citation": is_citation,
            "explicit_feature_uids": explicit_features,
            "candidate_parent_uids": [p["uid"] for p in parent_candidates if p["match_basis"] != "same_sentence_present_feature"],
            "candidate_parent_matches": parent_candidates,
            "phase_candidates": (candidate or {}).get("phase_candidates") or [],
            "hypothesis_type": (candidate or {}).get("hypothesis_type"),
            "candidate_id": (candidate or {}).get("candidate_id"),
            "prior_AI_review": prior_review(candidate, text, first_by_id, second_by_id),
            "H_state": "not_independently_evaluated",
        }
        sentences.append(row)
        if candidate:
            mechanism_candidates.append({
                "candidate_id": candidate["candidate_id"],
                "sentence_id": sentence["id"],
                "source_text": text,
                "observation_kind": candidate["observation_kind"],
                "observation_state": candidate["observation_state"],
                "hypothesis_type": candidate["hypothesis_type"],
                "phase_candidates": candidate["phase_candidates"],
                "parent_candidates": candidate["parent_candidates"],
                "existing_rule_links": candidate["existing_rule_links"],
                "missing_links": candidate["missing_links"],
                "counterfactual_obligations": candidate["counterfactual_obligations"],
                "review_status": "candidate_requires_expert_confirmation",
                "H_state": "not_independently_evaluated",
                "writeback_eligible": False,
            })
    curated = CURATED_MODELS.get(sample["entry"])
    rule_attachments = list(EXPERT_RULE_ATTACHMENTS.get(sample["entry"] or "", []))
    facet_ids = sorted({facet for row in sentences for facet in row["facets"]})
    process_sentences = [row["sentence_id"] for row in sentences if "alteration_process" in row["facets"] or "formation_temperature" in row["facets"]]
    status = "expert_given_integrated_model_attached" if curated else (
        "expert_rule_attachment_plus_source_candidate" if rule_attachments and mechanism_candidates else
        "expert_rule_attachment_observation_inventory" if rule_attachments else
        "source_bounded_integrated_candidate" if mechanism_candidates else "observation_inventory_only_no_mechanism_inferred"
    )
    return {
        "schema": SCHEMA,
        "entry": sample["entry"],
        "groups": list(sample.get("groups") or []),
        "synthesis_status": status,
        "model_scope": "whole_card_cross_sentence_candidate_not_feature_by_feature_verdict",
        "source_sentences": sentences,
        "feature_ledger": [feature_record(feature) for feature in features],
        "mechanism_candidates": mechanism_candidates,
        "cross_sentence_links": cross_sentence_links(sentences),
        "logic_pattern_ids": facet_ids,
        "explicit_process_sentence_ids": process_sentences,
        "expert_given_integrated_model": curated,
        "existing_expert_rule_ids": rule_attachments,
        "diagnostic_combination": {
            "sentence_ids": [row["sentence_id"] for row in sentences if not row["is_citation"]],
            "joint_consideration_required": True,
            "joint_sufficiency_proven": False,
            "single_feature_unique_phase_attribution_allowed": False,
        },
        "unresolved_boundaries": [
            "B observation and H attribution remain separate.",
            "Non-detection, noise-level geometry, missing coverage and physical absence remain distinct.",
            "Band depth is not abundance; band position is not automatically composition or formation temperature.",
            "Same-card co-occurrence is not independent replication or causal proof.",
        ],
        "scientific_expert_reanalysis_completed": False,
        "independent_expert_validation": False,
        "writeback_eligible": False,
    }


def build_library(library):
    vocabulary = IMF.phase_vocabulary(library)
    first_by_id, second_by_id = load_prior_reviews()
    cards = [build_card(sample, vocabulary, first_by_id, second_by_id) for sample in library["samples"]]
    return cards


def validate(cards, library):
    errors = []
    source_samples = {sample["entry"]: sample for sample in library["samples"]}
    if len(cards) != len(source_samples):
        errors.append("sample_count_mismatch")
    sentence_count = 0
    feature_count = 0
    for card in cards:
        sample = source_samples.get(card["entry"])
        if not sample:
            errors.append(f"unknown_card:{card['entry']}")
            continue
        expected_sentences = {row["id"]: row["text"] for row in sample.get("sentences") or []}
        actual_sentences = {row["sentence_id"]: row["source_text"] for row in card["source_sentences"]}
        if actual_sentences != expected_sentences:
            errors.append(f"source_sentence_mismatch:{card['entry']}")
        expected_uids = [row["uid"] for row in sample.get("features") or []]
        actual_uids = [row["uid"] for row in card["feature_ledger"]]
        if actual_uids != expected_uids:
            errors.append(f"feature_identity_mismatch:{card['entry']}")
        sentence_count += len(actual_sentences)
        feature_count += len(actual_uids)
        if card["writeback_eligible"] or card["independent_expert_validation"]:
            errors.append(f"invalid_validation_boundary:{card['entry']}")
    return {
        "status": "PASS" if not errors else "FAIL",
        "errors": errors,
        "cards": len(cards),
        "sentences_preserved_exactly": sentence_count,
        "feature_identities_preserved": feature_count,
        "scientific_expert_reanalysis_completed": False,
        "boundary": "PASS means lossless structural synthesis only, not scientific approval.",
    }


def render_card(card):
    lines = [
        f"# {card['entry']}", "",
        "> 逐卡跨句机制综合候选。除明确标记的专家给定模型外，本文件不是新的专家裁定；不得自动写回主库。", "",
        f"- 状态：`{card['synthesis_status']}`",
        f"- 卡片语境：{'; '.join(card['groups']) or '未给出'}",
        f"- 已有专家规则附件：{'; '.join(card['existing_expert_rule_ids']) or '无'}",
        f"- 逻辑类型：{'; '.join(card['logic_pattern_ids']) or '未识别'}", "",
        "## 1. 整体机制与组合诊断", "",
    ]
    curated = card.get("expert_given_integrated_model")
    if curated:
        lines += [
            f"**来源**：{curated['source_basis']}", "",
            f"**机制／成因模型**：{curated['integrated_model']}", "",
            f"**组合诊断**：{curated['diagnostic_model']}", "",
            "**仍未解决**：",
            *[f"- {item}" for item in curated["unresolved"]], "",
        ]
    elif card["mechanism_candidates"]:
        lines += [
            "本卡含有观测到解释的候选关系。应按整张卡联合审查，不把任何单条弱带、肩、峰或否定句独立升级为唯一物相或成因结论。", "",
        ]
    else:
        lines += ["当前只重建观测和既有归属，未从文本之外补造成因机制。", ""]
    if card["cross_sentence_links"]:
        lines += ["### 跨句关系", ""]
        for link in card["cross_sentence_links"]:
            lines.append(f"- `{link['type']}`：{json.dumps(link, ensure_ascii=False)}")
        lines.append("")
    lines += ["## 2. 原句重解析", ""]
    for row in card["source_sentences"]:
        lines += [
            f"### {row['sentence_id']}", "",
            f"> {row['source_text']}", "",
            f"- B类型：`{row['observation_kind'] or 'untyped'}`；状态：`{row['observation_state']}`",
            f"- 机制侧面：{'; '.join(row['facets']) or '未识别'}",
            f"- 显式特征：{', '.join(row['explicit_feature_uids']) or '无'}；候选父特征：{', '.join(row['candidate_parent_uids']) or '无'}",
            f"- H类型：`{row['hypothesis_type'] or '无自动候选'}`；物相候选：{', '.join(row['phase_candidates']) or '无'}",
        ]
        prior = row.get("prior_AI_review")
        if prior and prior.get("second_disposition"):
            lines += [
                f"- 既往AI复核（非专家金标准）：`{prior['second_disposition']}`",
                f"- 既往AI科学评估：{prior.get('scientific_assessment') or '未给出'}",
            ]
        lines.append("")
    lines += ["## 3. 特征证据台账", ""]
    if card["feature_ledger"]:
        lines += ["| UID | 类型 | 波长/µm | 状态 | 显式句锚点 | 既有归属候选 |", "|---|---|---:|---|---|---|"]
        for feature in card["feature_ledger"]:
            lines.append(
                f"| {feature['uid']} | {feature['feature_type']} | {feature['wavelength']} | {feature['status']} | "
                f"{', '.join(feature['sentence_ids']) or '—'} | {', '.join(feature['attributions']) or '—'} |"
            )
        lines.append("")
    else:
        lines += ["本卡当前没有显式特征对象；这不等于光谱无结构。", ""]
    lines += [
        "## 4. 解释边界", "",
        *[f"- {item}" for item in card["unresolved_boundaries"]], "",
        "本轮完成的是可追溯的候选结构重建，不代表该卡已完成新的独立专家科学复核。", "",
    ]
    return "\n".join(lines)


def write_outputs(cards, library, library_path, adjudications_path, out):
    out.mkdir(parents=True, exist_ok=False)
    cards_dir = out / "cards"
    cards_dir.mkdir()
    for index, card in enumerate(cards, 1):
        (cards_dir / f"{index:03d}.md").write_text(render_card(card), encoding="utf-8", newline="\n")
    with (out / "cards.jsonl").open("w", encoding="utf-8", newline="\n") as handle:
        for card in cards:
            handle.write(json.dumps(card, ensure_ascii=False) + "\n")
    validation = validate(cards, library)
    summary = {
        "schema": SCHEMA,
        "library_revision": library["version_control"]["revision"],
        "library_sha256_at_start": sha256(library_path),
        "adjudications_sha256_at_start": sha256(adjudications_path),
        "cards": len(cards),
        "sentences": sum(len(card["source_sentences"]) for card in cards),
        "features": sum(len(card["feature_ledger"]) for card in cards),
        "synthesis_states": dict(sorted(collections.Counter(card["synthesis_status"] for card in cards).items())),
        "mechanism_candidates": sum(len(card["mechanism_candidates"]) for card in cards),
        "logic_pattern_card_counts": dict(sorted(collections.Counter(
            facet for card in cards for facet in card["logic_pattern_ids"]
        ).items())),
        "prior_AI_reviews_attached": sum(
            bool(row.get("prior_AI_review") and row["prior_AI_review"].get("second_disposition"))
            for card in cards for row in card["source_sentences"]
        ),
        "expert_given_integrated_models": sum(bool(card.get("expert_given_integrated_model")) for card in cards),
        "expert_rule_attached_cards": sum(bool(card.get("existing_expert_rule_ids")) for card in cards),
        "scientific_expert_reanalysis_completed": False,
        "independent_expert_validation": False,
        "writeback_eligible_objects": 0,
        "main_library_modified": False,
        "validation": validation,
    }
    summary["library_sha256_at_end"] = sha256(library_path)
    summary["adjudications_sha256_at_end"] = sha256(adjudications_path)
    if summary["library_sha256_at_start"] != summary["library_sha256_at_end"]:
        raise RuntimeError("main library changed during synthesis; do not call this output a single frozen-input pass")
    if summary["adjudications_sha256_at_start"] != summary["adjudications_sha256_at_end"]:
        raise RuntimeError("adjudication history changed during synthesis")
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    (out / "validation.json").write_text(json.dumps(validation, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    with (out / "review_queue.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        fields = ["entry", "synthesis_status", "sentence_count", "feature_count", "mechanism_candidate_count", "logic_pattern_ids", "expert_confirmation_required"]
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for card in cards:
            writer.writerow({
                "entry": card["entry"], "synthesis_status": card["synthesis_status"],
                "sentence_count": len(card["source_sentences"]), "feature_count": len(card["feature_ledger"]),
                "mechanism_candidate_count": len(card["mechanism_candidates"]),
                "logic_pattern_ids": ";".join(card["logic_pattern_ids"]), "expert_confirmation_required": True,
            })
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, default=ROOT / "sample_parse_library.json")
    parser.add_argument("--adjudications", type=Path, default=ROOT / "expert_adjudications.json")
    parser.add_argument("--out", type=Path, default=ROOT / "reports" / OUT_NAME)
    args = parser.parse_args()
    library = json.loads(args.library.read_text(encoding="utf-8"))
    cards = build_library(library)
    summary = write_outputs(cards, library, args.library, args.adjudications, args.out.resolve())
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
