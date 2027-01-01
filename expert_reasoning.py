#!/usr/bin/env python3
"""Execute expert-given spectral knowledge as scoped, read-only guards.

The registry preserves the expert/replay/literature status of each rule.  This
module supplies only the system-formalization layer: typed execution routing,
measured evidence links, reliability propagation and explicit unresolved
scopes.  It never upgrades a source proposition into a mineral or mechanism
conclusion and never writes to the reviewed library.
"""
from pathlib import Path
import re

import expert_rule_registry as ERR
import alunite_reasoning as AR
import alunite_temperature as AT
import alunite_model_reasoning as AMR
import chalcedony_opal as CO
import jarosite_defect as JD
import mica_aluminum as MA
import illite_fe_rich as IFR
import spectral_inference as SI

ROOT = Path(__file__).resolve().parent
DEFAULT_REGISTRY = ROOT / "expert_rules.json"
RELIABILITY = re.compile(
    r"difficult to (?:obtain|detect|resolve)|cannot be discerned|hard to detect|"
    r"not detectable|unreliable|ringing|interference|reliable spectrum",
    re.I,
)
SELECTIVE = re.compile(r"\b(?:important|selected|principal|main) features\b", re.I)
MICA = re.compile(
    r"muscovite|phlogopite|biotite|illite|mica|sericite|paragonite|lepidolite|"
    r"glauconite|chlorite|trioctahedral|dioctahedral",
    re.I,
)
RARE_EARTH = re.compile(r"rare earth|lanthanide|praseodymium|gadolinium|cerium|neodymium|samarium|Pr\s*2\s*O\s*3|Sm\s*2\s*O\s*3", re.I)
RESOLUTION_LIMIT = re.compile(
    r"cannot be unambiguously assigned|cannot be done at this spectral resolution|"
    r"not at any spectral resolution|at the spectral resolution|apparently lacks detectable",
    re.I,
)
OPAQUE_GRAIN_ENTRIES = frozenset({"Magnetite HS195", "Pyrite GDS483", "Pyrite HS35", "L-Cysteine SA-W326305"})
INSTRUMENT_CALIBRATION = re.compile(r"more accurate position|calibration standard|Beckman.*Nicolet|Nicolet.*Beckman", re.I)


def _feature_text(feature, packet):
    proposition = packet["source_proposition"]
    sentences = [
        item.get("text") or "" if isinstance(item, dict) else str(item)
        for item in proposition.get("source_sentences") or []
    ]
    return " ".join(sentences + [feature.get("semantic") or "", proposition.get("expert_text_immutable") or ""])


def _reliability_sentences(sample):
    return [
        {"id": sentence.get("id"), "text": sentence.get("text")}
        for sentence in sample.get("sentences") or []
        if RELIABILITY.search(sentence.get("text") or "")
    ]


def _registry_rules(registry):
    return {rule["id"]: rule for rule in registry["rules"]}


def execution_scope(sample, feature, packet, registry=None):
    """Return expert-routed execution without changing the source feature type.

    The two Renyolds turning points were historically stored as ``band``.  The
    explicit adjudication makes them saturation-edge anchors, so their new
    candidate evaluation uses edge geometry while retaining ``band_observation``
    as the immutable source-proposition type.
    """
    registry = registry or ERR.load_registry(DEFAULT_REGISTRY)
    rules = _registry_rules(registry)
    proposition = packet["source_proposition"]
    kind = proposition["type"]
    wavelength = (proposition.get("target") or {}).get("wavelength")
    entry = sample["entry"].lower()
    scope = {
        "execution_type": kind,
        "source_proposition_type": kind,
        "behavior_role": None,
        "routing_rule_id": None,
        "source_feature_type_unchanged": True,
    }
    if feature.get("geometry_profile") == "raw_slope_break_absorption_superposition_v1":
        scope.update({
            "execution_type": "raw_slope_break_absorption_superposition",
            "behavior_role": "raw_flank_slope_break_direct_morphology_of_absorption_band_superposition",
            "routing_rule_id": "card_declared_slope_break_superposition_profile",
        })
        return scope
    if feature.get("feature_type") in {"fingerprint", "fingerprint_match"}:
        scope.update({
            "execution_type": "fingerprint_match",
            "behavior_role": "stored_fingerprint_interval_resampling_and_constraint_match",
            "routing_rule_id": "stored_fingerprint_interval_protocol",
        })
        return scope
    profile = feature.get("geometry_profile")
    saved_endpoint_peak = (
        not profile and (feature.get("vector") or {}).get("geometry_model") == "endpoint_linear_continuum_cr_max"
    )
    if kind == "peak_observation" and (profile == "fingerprint_endpoint_linear_CR_peak_v1" or saved_endpoint_peak):
        scope.update({
            "execution_type": "fingerprint_endpoint_linear_CR_peak",
            "behavior_role": "CR_maximum_on_straight_line_between_raw_fingerprint_endpoints",
            "routing_rule_id": ("saved_endpoint_peak_geometry_model" if saved_endpoint_peak
                                else "card_declared_fingerprint_geometry_profile"),
        })
        return scope
    if kind == "peak_observation" and feature.get("geometry_profile") == "fingerprint_endpoint_linear_CR_shoulder_morphology_v1":
        scope.update({
            "execution_type": "fingerprint_endpoint_linear_CR_shoulder",
            "behavior_role": "local_CR_wing_morphology_not_independent_reflectance_peak_or_secondary_absorption_center",
            "routing_rule_id": "card_declared_fingerprint_geometry_profile",
        })
        return scope
    if kind == "peak_observation" and feature.get("geometry_profile") == "fingerprint_truncated_CR_shoulder_morphology_v1":
        scope.update({
            "execution_type": "fingerprint_truncated_CR_shoulder",
            "behavior_role": "doublet_member_truncation_shoulder_with_explicit_parent_and_masker",
            "routing_rule_id": "card_declared_fingerprint_geometry_profile",
        })
        return scope
    saturation = rules.get("saturation_region_renyolds", {})
    turning_points = saturation.get("turning_points_um") or []
    routing_tolerance = (saturation.get("execution_scope") or {}).get("edge_anchor_routing_tolerance_um", 0.002)
    if (
        "renyolds_tnl_sludge" in entry
        and kind == "band_observation"
        and proposition.get("polarity") != "absent"
        and isinstance(wavelength, (int, float))
        and any(abs(wavelength - value) <= routing_tolerance for value in turning_points)
    ):
        scope.update({
            "execution_type": "edge_observation",
            "behavior_role": "saturation_edge_anchor_not_independent_narrow_peak",
            "routing_rule_id": "saturation_region_renyolds",
        })
    if sample["entry"] == CO.ENTRY and feature.get("uid") == CO.FEATURE_UID and kind == "band_observation":
        scope.update({
            "execution_type": CO.EXECUTION_TYPE,
            "behavior_role": "opal_longer_OH_overtone_overlap_shoulder_not_parent_absence",
            "routing_rule_id": CO.RULE_ID,
        })
    if sample["entry"] == JD.ENTRY and feature.get("uid") == JD.FEATURE_UID and kind == "band_observation":
        scope.update({
            "execution_type": JD.EXECUTION_TYPE,
            "behavior_role": "H3O_alkali_site_candidate_long_side_of_H2O_parent_not_Fe_deficiency_proof",
            "routing_rule_id": JD.RULE_ID,
        })
    if sample["entry"] == IFR.ENTRY and feature.get("uid") == IFR.SHOULDER_UID and kind == "band_observation":
        scope.update({
            "execution_type": IFR.EXECUTION_TYPE,
            "behavior_role": "FeOH_long_side_shoulder_nested_in_2.21um_Fe_rich_illite_parent",
            "routing_rule_id": IFR.RULE_ID,
        })
    return scope


def _qualified_record(record, kind, evaluation):
    if "observation_qualified" in record:
        return bool(record["observation_qualified"])
    if kind == "band_depth_ratio":
        return bool(
            evaluation.get("ratio_range_accepted")
            and record.get("same_record_pair_usable")
        )
    if "statistics" in record:
        return bool(record.get("statistics"))
    return bool(
        record.get("status") == "ok"
        and record.get("position_compatible", True)
    )


def combine_guard_states(*states):
    flattened = []
    for state in states:
        if isinstance(state, (list, tuple, set)):
            flattened.extend(state)
        elif state:
            flattened.append(state)
    if "violated" in flattened:
        return "violated"
    if "evidence_missing" in flattened:
        return "evidence_missing"
    if "satisfied" in flattened:
        return "satisfied"
    return "not_applicable"


def evaluate_expert_context(
    sample,
    feature,
    packet,
    curves=None,
    evaluation=None,
    registry=None,
    clark_context=None,
    execution=None,
    noise_multiplier=3.0,
    center_tolerance=0.02,
):
    """Evaluate applicable expert rules and expose all remaining boundaries."""
    registry = registry or ERR.load_registry(DEFAULT_REGISTRY)
    known = _registry_rules(registry)
    evaluation = evaluation or {}
    execution = execution or execution_scope(sample, feature, packet, registry)
    proposition = packet["source_proposition"]
    kind = proposition["type"]
    execution_kind = execution.get("execution_type") or kind
    polarity = proposition.get("polarity")
    target = proposition.get("target") or {}
    wavelength = target.get("wavelength")
    text = _feature_text(feature, packet)
    sample_text = " ".join(sentence.get("text") or "" for sentence in sample.get("sentences") or [])
    entry = sample["entry"]
    entry_lower = entry.lower()
    alunite_model_context = AMR.candidate_context(entry) if "alunite" in entry_lower else None
    records = evaluation.get("records") or []
    qualified = [record for record in records if _qualified_record(record, execution_kind, evaluation)]
    reliability = _reliability_sentences(sample)
    selective = bool(SELECTIVE.search(sample_text))
    guards = []

    def add(rule_id, status, state, satisfied_evidence=None, missing_evidence=None,
            resolution_actions=None, **detail):
        rule = known[rule_id]
        missing = list(missing_evidence or [])
        if status == "evidence_missing" and missing_evidence is None:
            missing = list(rule["required_evidence"])
        guards.append({
            "rule_id": rule_id,
            "title": rule["title"],
            "source": rule["source"],
            "rule_status": rule["status"],
            "implementation_layer": "D_system_formalization_not_new_expert_endorsement",
            "forbidden_inference": rule["forbidden_inference"],
            "status": status,
            "state": state,
            "satisfied_evidence": list(satisfied_evidence or []),
            "missing_evidence": missing,
            "resolution_actions": list(resolution_actions or []),
            "writeback_eligible": False,
            **detail,
        })

    add(
        "data_first",
        "satisfied" if curves and records else "evidence_missing",
        "source_proposition_and_record_measurement_separate" if curves and records else "usable_record_measurement_missing",
        satisfied_evidence=["source_proposition", "record_axis", "computed_observation"] if curves and records else ["source_proposition"],
        missing_evidence=[] if curves and records else ["usable_record_measurement"],
        resolution_actions=[] if curves and records else ["Resolve a usable record and wavelength axis before interpreting the source proposition."],
        record_count=len(records),
        qualified_record_count=len(qualified),
        text_alone_is_not_measurement=True,
    )

    if "goethite mpcma2-c" in entry_lower:
        coating = next(
            (guard for guard in (clark_context or {}).get("guards", []) if guard["rule_id"] == "coating_optical_thickness"),
            {},
        )
        add(
            "layered_transmission_goethite",
            "evidence_missing",
            coating.get("state", "progressive_coating_scope_active_phase_evidence_incomplete"),
            missing_evidence=["transmission_edge_behavior", "independent_phase_evidence"],
            resolution_actions=["Evaluate region and transmission-edge behavior first; retain independent phase evidence as unresolved."],
            progressive=True,
            wavelength_region=(
                "below_1.5um_coating_dominant" if isinstance(wavelength, (int, float)) and wavelength < 1.5
                else "above_1.5um_underlying_visibility_allowed" if isinstance(wavelength, (int, float)) and wavelength > 1.5
                else "transition_or_target_missing"
            ),
            transmission_edge_belongs_to="goethite_coating",
            pretransition_OH_candidate_allowed=True,
            unique_phase_attribution_proven=False,
        )

    declared_record = (feature.get("source") or {}).get("record")
    region_records = [r for r in records if r.get("observation_qualified") is True and r.get("statistics")
                      and (not declared_record or r.get("record") == declared_record)]
    if "plywood gds365" in entry_lower and execution_kind in {"region_observation", "trend_observation"}:
        nonmonotonic = [
            record.get("record") for record in region_records
            if (record.get("statistics") or {}).get("nonmonotonic_structure_detected")
        ]
        add(
            "superposition_region_plywood",
            "satisfied" if region_records else "evidence_missing",
            "nonmonotonic_region_and_local_structure_separate" if nonmonotonic else (
                "region_statistics_available_nonmonotonicity_not_confirmed" if region_records else "region_statistics_missing"),
            satisfied_evidence=["region_statistics", "source_sentence"] if region_records else [],
            missing_evidence=[] if region_records else ["region_statistics"],
            nonmonotonic_records=nonmonotonic,
            measured_start_anchor_required=True,
            overall_decline_does_not_imply_monotonicity=True,
            single_band_assignment_allowed=False,
        )

    saturation_triggered = bool(re.search(r"saturat", text, re.I)) or execution.get("routing_rule_id") == "saturation_region_renyolds"
    if saturation_triggered:
        if execution.get("behavior_role") == "saturation_edge_anchor_not_independent_narrow_peak":
            saturation_state = "edge_anchor_typed_not_independent_peak" if qualified else "edge_anchor_geometry_unresolved"
            saturation_status = "satisfied" if qualified else "evidence_missing"
            missing = [] if qualified else ["qualified_edge_transition_geometry"]
        elif execution_kind in {"region_observation", "trend_observation"}:
            saturation_state = "saturated_region_observation_not_single_band" if region_records else "saturated_region_measurement_missing"
            saturation_status = "satisfied" if region_records else "evidence_missing"
            missing = [] if region_records else ["region_statistics"]
        elif execution_kind in {"peak_observation", "fingerprint_endpoint_linear_CR_peak"}:
            saturation_state = "peak_shape_only_saturation_or_reflection_mechanism_unresolved"
            saturation_status = "evidence_missing"
            missing = ["independent_reflection_mechanism_evidence"]
        else:
            saturation_state = "saturation_scope_requires_region_or_edge_review"
            saturation_status = "evidence_missing"
            missing = ["expert_scoped_region_or_edge_execution"]
        add(
            "saturation_region_renyolds",
            saturation_status,
            saturation_state,
            satisfied_evidence=["expert_scope_route"] + (["typed_behavior_observation"] if not missing else []),
            qualified_region_records=[r.get("record") for r in region_records],
            physical_saturation_proven=False,
            missing_evidence=missing,
            resolution_actions=[] if not missing else ["Preserve the saturation scope and resolve typed region/edge geometry; do not substitute an independent narrow band or peak."],
            behavior_role=execution.get("behavior_role") or "saturated_region",
            rule_application="sample_specific_edge_anchor" if execution.get("routing_rule_id") else "general_expert_saturation_region_principle",
            single_band_depth_allowed=False,
            turning_point_is_independent_peak=False,
            reflectance_peak_mechanism_adjudicated=False,
            saturation_caused_reflectance_peak_evaluated=False,
        )

    if execution_kind in {"band_observation", "band_depth_ratio", "edge_observation", "peak_observation", "fingerprint_endpoint_linear_CR_peak", CO.EXECUTION_TYPE, JD.EXECUTION_TYPE, IFR.EXECUTION_TYPE}:
        position_records = [record for record in records if "position_compatible" in record]
        mismatches = [record.get("record") for record in position_records if not record.get("position_compatible")]
        add(
            "center_tolerance_management",
            "satisfied",
            "declared_working_parameter_not_physical_constant",
            satisfied_evidence=["declared_center_tolerance", "position_compatibility_field"],
            center_tolerance_um=center_tolerance,
            default_tolerance_um=0.02,
            parameter_role="sensitivity_or_candidate_evaluation_only",
            position_mismatch_records=mismatches,
            global_relaxation_to_hide_offsets_allowed=False,
            sample_override_written_to_library=False,
        )

    if "cobalt_violet gds803" in entry_lower or (re.search(r"overlap", text, re.I) and execution_kind == "band_observation"):
        add(
            "overlap_separation_cobalt",
            "satisfied" if qualified else "evidence_missing",
            "position_compatible_shape_observation_available" if qualified else "shape_anchor_or_position_compatible_geometry_missing",
            satisfied_evidence=["position_compatibility"] if qualified else [],
            missing_evidence=[] if qualified else ["shape_anchors", "position_compatibility"],
            narrowing_priority_withdrawn=True,
            subband_split_default="off",
            wide_window_primary=True,
            identical_or_near_center_does_not_merge_evidence=True,
        )

    if "microcline hs103" in entry_lower and execution_kind == "band_observation":
        dual = [
            record.get("record") for record in records
            if record.get("raw_band_pos") is not None and record.get("band_pos") is not None
        ]
        add(
            "microcline_dual_track",
            "satisfied" if dual else "evidence_missing",
            "raw_and_CR_positions_preserved" if dual else "raw_CR_dual_track_missing",
            satisfied_evidence=["raw_and_cr_centers"] if dual else [],
            missing_evidence=[] if dual else ["raw_and_cr_centers"],
            dual_track_records=dual,
            historical_and_measured_center_normalization_allowed=False,
            source_sentence_append_only=True,
        )

    mica_scope = MICA.search(" ".join((sample.get("groups") or []) + [entry, sample_text]))
    current_mica_target = isinstance(wavelength, (int, float)) and (
        2.18 < wavelength < 2.24 or 2.28 < wavelength < 2.42
    )
    explicit_structure_text = bool(re.search(r"AlOH|MgOH|trioctahedral|dioctahedral", text, re.I))
    if mica_scope and execution_kind == "band_observation" and (current_mica_target or explicit_structure_text):
        positions = sorted(
            feature_item["wavelength"]
            for feature_item in sample.get("features") or []
            if feature_item.get("feature_type") == "band"
            and isinstance(feature_item.get("wavelength"), (int, float))
            and 2.0 < feature_item["wavelength"] < 2.5
        )
        if positions:
            hits = SI.mica_window_hits(positions)
            add(
                "mica_oh_structure",
                "evidence_missing",
                "dual_window_competing_explanations_require_review" if hits["both"] else "window_candidates_preserved_structure_not_proven",
                missing_evidence=["independent_structure_evidence", "ringing_review"] if reliability else ["independent_structure_evidence"],
                window_positions_um=positions,
                window_hits=hits,
                dual_hit_proves_mixed_structure=False,
                independent_structure_evidence_supplied=False,
                ringing_artifact_review_required=bool(reliability),
            )

    mica_al_scope = MA.scope(sample, feature)
    if mica_al_scope:
        add(
            MA.RULE_ID,
            "evidence_missing",
            "IMt1_longward_shift_consistent_with_expert_Fe_Mg_substitution_model" if entry == MA.IMT1_ENTRY
            else "expert_negative_Al_band_position_relation_directionally_supported_calibration_incomplete",
            satisfied_evidence=["same_AlOH_band_identity", "expert_Al_ordinal_label", "raw_and_CR_positions"],
            missing_evidence=["quantitative_octahedral_Al_measurements", "matched_instrument_and_geometry_calibration", "Swayze_2014_Figure_9_equation"],
            resolution_actions=["Use the ordinal negative direction only; do not estimate absolute Al until the cited calibration and matched series are validated."],
            Al_variable="octahedral_Al_not_bulk_Al2O3",
            relation_direction="higher_octahedral_Al_shorter_AlOH_wavelength",
            ordinal_label=mica_al_scope["label"],
            IMt1_in_quantitative_calibration=False,
            absolute_Al_estimate=None,
            universal_2p2um_threshold_allowed=False,
            single_band_Fe_rich_proof=False,
        )

    if reliability or selective or "phlogopite hs23" in entry_lower:
        add(
            "phlogopite_reliability",
            "evidence_missing",
            "reliability_and_selective_scope_propagated_cross_configuration_evidence_incomplete",
            missing_evidence=["cross_configuration_reproduction", "artifact_aware_weak_band_review"] if reliability else ["cross_configuration_reproduction"],
            resolution_actions=["Evaluate weak or tentative features under reliability and configuration constraints before using them as positive evidence."],
            reliability_sentences=reliability,
            reliability_modulates_all_features=True,
            selective_source_list=selective,
            selective_list_is_exhaustive=False if selective else None,
            tentative_sentence_requires_band_instantiation=False,
            independent_grain_size_trajectories_evaluated=False,
        )

    if "hematite_coatd_qtz" in entry_lower and (
        execution_kind == "edge_observation" or re.search(r"red edge|absorption edge", text, re.I)
    ):
        add(
            "red_edge_hematite",
            "satisfied" if qualified else "evidence_missing",
            "edge_transition_observation_available" if qualified else "edge_transition_geometry_unresolved",
            satisfied_evidence=["delta_reflectance", "max_slope_position"] if qualified else [],
            missing_evidence=[] if qualified else ["qualified_edge_transition_geometry"],
            behavior_role="red_edge_or_absorption_edge_not_discrete_band",
            discrete_band_depth_allowed=False,
        )

    if (entry in AR.SUPPORTED_ENTRIES or alunite_model_context is not None) and execution_kind == "band_observation":
        add(
            AR.RULE_ID,
            "evidence_missing",
            "relative_depth_observation_available_temperature_controls_missing" if entry == AR.INTERMEDIATE
            else "position_series_candidate_validated_calibration_required" if entry in AR.SERIES_ENTRIES
            else "candidate_model_evidence_available_calibration_required" if alunite_model_context is not None
            else "conditional_temperature_candidate_independent_controls_required",
            missing_evidence=["validated_composition_calibration", "independent_temperature_evidence"] + (["Al_deficiency"] if entry in {AR.INTERMEDIATE, AR.HIGH_REFERENCE} else []),
            resolution_actions=["Use matched band identities and calibrated series interpolation for composition; retain crystallization temperature as a relative tentative candidate."],
            composition_label_is_not_spectral_inference=True,
            automatic_K_Na_ratio_inference=False,
            calibration_extrapolation_allowed=False,
            relative_crystallization_temperature_candidate_only=True,
            absolute_temperature_estimate_allowed=False,
            Al_deficiency_required_for_G1_high_temperature_inference=True,
            two_phase_depth_control_required=entry in AR.SERIES_ENTRIES,
            candidate_model_context=alunite_model_context,
        )

    if entry in AT.TEMPERATURE_SERIES and execution_kind == "band_observation" and AR.band_key(feature) in {"alunite_1.77", "SO3_OH_2.17_complex"}:
        add(
            AT.RULE_ID,
            "evidence_missing",
            "temperature_series_requires_common_geometry_and_independent_holdout",
            missing_evidence=["common_continuum", "noise_and_endpoint_sensitivity", "independent_holdout"],
            resolution_actions=["Use the endmember-stratified intersection/union common-geometry replay; retain temperature as a label-bounded observation."],
            endmember=AT.TEMPERATURE_SERIES[entry]["endmember"],
            temperature_label_C=AT.TEMPERATURE_SERIES[entry]["temperature_C"],
            Na_K_pooling_allowed=False,
            temperature_prediction_allowed=False,
            common_continuum_required=True,
            independent_holdout_validation=False,
            candidate_model_context=alunite_model_context,
        )

    rare_earth_scope = RARE_EARTH.search(" ".join((sample.get("groups") or []) + [entry, sample_text]))
    rare_earth_target = (
        isinstance(wavelength, (int, float)) and (abs(wavelength - 1.4) <= 0.06 or abs(wavelength - 1.9) <= 0.06)
    ) or bool(re.search(r"1\.4|1\.9", text) and re.search(r"water|hydroxyl|\bOH\b", text, re.I))
    if rare_earth_scope and rare_earth_target and execution_kind == "band_observation":
        add(
            "water_rare_earth_competition",
            "evidence_missing",
            "water_OH_assignment_unresolved_rare_earth_electronic_alternative",
            missing_evidence=["rare_earth_electronic_band_review", "independent_phase_evidence"],
            resolution_actions=["Retain water, hydroxyl and rare-earth electronic-band alternatives on the same record; do not resolve H from the pair alone."],
            competing_explanations=["water", "hydroxyl", "rare_earth_electronic_band"],
            water_pair_support_resolves_H=False,
            independent_phase_evidence_supplied=False,
        )

    if RESOLUTION_LIMIT.search(sample_text) and execution_kind in {"band_observation", "region_observation"}:
        add(
            "resolution_limited_identifiability",
            "evidence_missing",
            "phase_identifiability_unresolved_at_declared_resolution",
            missing_evidence=["FWHM", "spectral_sampling", "reference_phase_separability"],
            resolution_actions=["Evaluate phase separability at the declared resolution; non-identifiability is neither physical absence nor unique attribution."],
            identifiability_state="unresolved_at_declared_resolution",
            physical_absence_proven=False,
            phase_attribution_proven=False,
            sample_level_scope=True,
        )

    if entry in OPAQUE_GRAIN_ENTRIES and execution_kind == "band_observation" and re.search(r"grain size|particle size|large grain|coarse|powder", sample_text, re.I):
        add(
            "opaque_reflectance_grain_size",
            "evidence_missing",
            "reflectance_level_grain_size_relation_requires_separate_measurement_track",
            missing_evidence=["grain_size_series", "reflectance_measurement_geometry", "composition_control"],
            resolution_actions=["Evaluate reflectance level separately from CR depth; do not infer unique grain size or abundance."],
            observable_scope="reflectance_level_not_CR_band_depth",
            CR_band_depth_substitution_allowed=False,
            unique_grain_size_or_abundance_proven=False,
        )

    if INSTRUMENT_CALIBRATION.search(text) and execution_kind == "band_observation":
        add(
            "instrument_band_position_calibration",
            "evidence_missing",
            "instrument_axis_calibration_required_before_composition_or_mechanism_shift",
            missing_evidence=["known_calibration_band", "instrument_axis_provenance", "spectral_sampling", "FWHM"],
            resolution_actions=["Align known calibration bands and preserve raw/CR positions before interpreting cross-instrument offsets."],
            composition_shift_inferred=False,
            mechanism_shift_inferred=False,
            dual_track_position_required=True,
        )

    if execution.get("routing_rule_id") == CO.RULE_ID:
        observation_state = evaluation.get("state")
        add(
            CO.RULE_ID,
            "evidence_missing",
            "weak_shoulder_low_opal_content_candidate_not_physical_absence" if observation_state == "shoulder_not_significant_below_threshold"
            else "shoulder_detected_opal_cristobalite_attribution_unresolved" if observation_state == "shoulder_detected_candidate_requires_review"
            else "shoulder_observation_unresolved",
            satisfied_evidence=["parent_band", "long_side_shoulder_geometry", "noise_threshold"] if observation_state in {"shoulder_not_significant_below_threshold", "shoulder_detected_candidate_requires_review"} else [],
            missing_evidence=["detection_limit_calibration", "independent_phase_evidence"],
            resolution_actions=["Evaluate the long-side shoulder relative to F001; retain low-content/below-detection H without physical absence or absolute abundance."],
            parent_uid=CO.PARENT_UID,
            side="long_wavelength",
            low_opal_content_candidate=observation_state == "shoulder_not_significant_below_threshold",
            physical_absence_proven=False,
            absolute_content_estimate=None,
            detection_limit_calibration="missing",
            cristobalite_state="not_evaluated",
            independent_phase_validation=False,
        )

    if entry == JD.ENTRY and feature.get("uid") in {JD.PARENT_UID, JD.FEATURE_UID}:
        observation_state = evaluation.get("state")
        is_parent = feature.get("uid") == JD.PARENT_UID
        shoulder_qualified = bool(qualified) if not is_parent else False
        missing = [
            "independent_Fe_site_chemistry",
            "independent_A_site_H3O_evidence",
            "controlled_drying_and_synthesis_series",
        ]
        if not is_parent and not shoulder_qualified:
            missing.append("qualified_parent_relative_1.97um_shoulder")
        add(
            JD.RULE_ID,
            "evidence_missing",
            "H2O_band_present_Fe_deficiency_protonated_OH_candidate_unconfirmed" if is_parent and qualified
            else "H2O_parent_geometry_unresolved" if is_parent
            else "H3O_shoulder_detected_alkali_site_attribution_unconfirmed" if observation_state == "shoulder_detected_candidate_requires_review"
            else "H3O_shoulder_observation_unresolved_defect_mechanism_unconfirmed",
            satisfied_evidence=(
                ["source_sentence", "qualified_1.93um_H2O_band"] if is_parent and qualified
                else ["source_sentence", "parent_relative_shoulder_geometry"] if shoulder_qualified
                else ["source_sentence"]
            ),
            missing_evidence=missing,
            resolution_actions=[
                "Keep F001 H2O/protonated-OH and F002 H3O+/alkali-site hypotheses separate.",
                "Use controlled drying, matched A-site and Fe-site synthesis series, and independent chemistry before evaluating the coupled defect mechanism.",
            ],
            respectively_mapping=JD.defect_semantics(),
            current_observation_state=observation_state,
            parent_uid=JD.PARENT_UID,
            shoulder_uid=JD.FEATURE_UID,
            H3O_for_K_is_isovalent_A_site_substitution=True,
            H3O_directly_compensates_Fe_vacancy=False,
            Fe_deficiency_proven=False,
            H3O_alkali_site_proven=False,
            coupled_charge_compensation_proven=False,
            hydronium_content_estimate=None,
            Fe_deficiency_estimate=None,
            ordinary_phase_mixture_model_implied=False,
            independent_chemical_structural_evidence="not_supplied",
        )

    if entry == IFR.ENTRY and feature.get("uid") in {IFR.PARENT_UID, IFR.SHOULDER_UID, IFR.PEAK_UID, *IFR.FE2_UIDS}:
        uid = feature.get("uid")
        observation_state = evaluation.get("state")
        missing = [
            "independent_Fe_valence_and_site_occupancy",
            "matched_Fe_Al_composition_series",
            "independent_saturation_measurement",
        ]
        if uid == IFR.SHOULDER_UID and not qualified:
            missing.append("qualified_parent_nested_FeOH_shoulder")
        add(
            IFR.RULE_ID,
            "evidence_missing",
            "FeOH_parent_nested_shoulder_geometry_available_expert_assignment_not_unique" if uid == IFR.SHOULDER_UID and qualified
            else "FeOH_parent_nested_shoulder_geometry_unresolved" if uid == IFR.SHOULDER_UID
            else "saturation_flanked_peak_expert_candidate_geometry_not_mechanism_proof" if uid == IFR.PEAK_UID
            else "strong_Fe2_broad_absorption_expert_model_local_depth_not_strength_measure" if uid in IFR.FE2_UIDS
            else "Fe_Mg_substitution_lower_octahedral_Al_longward_2.21um_parent_expert_model",
            satisfied_evidence=["expert_mechanism_model", "typed_spectral_observation"] if records else ["expert_mechanism_model"],
            missing_evidence=missing,
            resolution_actions=[
                "Preserve the F006 parent and nested F003 Fe-OH shoulder, raw/CR positions, the 0.56-to-0.35um edge and the 0.56um peak as typed evidence.",
                "Use matched composition, valence and optical-thickness/grain-size controls before inverse Fe-rich classification.",
            ],
            expert_model=IFR.expert_model(),
            current_observation_state=observation_state,
            parent_uid=IFR.PARENT_UID,
            shoulder_uid=IFR.SHOULDER_UID,
            edge_interval_um=list(IFR.EDGE_INTERVAL_UM),
            nested_overlap_is_expected=True,
            FeOH_content_estimate=None,
            Fe_valence_or_site_occupancy_proven=False,
            saturation_proven_by_peak_alone=False,
            single_feature_inverse_Fe_rich_classification_allowed=False,
            independent_external_validation=False,
        )

    if polarity == "absent":
        terminal = evaluation.get("state") in {
            "absence_contradicted_by_detected_band",
            "absence_not_detected_above_threshold",
            "shoulder_not_significant_below_threshold",
        }
        add(
            "negative_evidence",
            "satisfied" if terminal else "evidence_missing",
            evaluation.get("state", "absence_evaluation_missing"),
            satisfied_evidence=["typed_absence_state"] if terminal else [],
            missing_evidence=[] if terminal else ["qualified_typed_absence_evidence"],
            physical_absence_proven=False,
            unresolved_is_not_negative=True,
            target_phase_candidates=evaluation.get("target_phase_candidates", []),
        )

    if kind == "band_depth_ratio":
        ratio_guard = next(
            (guard for guard in (clark_context or {}).get("guards", []) if guard["rule_id"] == "ratio_artifact_control"),
            {},
        )
        ratio_status = (
            "satisfied" if evaluation.get("ratio_range_accepted")
            else "violated" if ratio_guard.get("status") == "violated"
            else "evidence_missing"
        )
        add(
            "same_record_ratio",
            ratio_status,
            evaluation.get("state", "ratio_evaluation_missing"),
            satisfied_evidence=["same_record", "usable_depth_a", "usable_depth_b", "independent_continuum_geometry"] if ratio_status == "satisfied" else [],
            missing_evidence=[] if ratio_status == "satisfied" else ["qualified_same_record_components", "independent_continuum_geometry"],
            same_record_required=True,
            ratio_range_accepted=bool(evaluation.get("ratio_range_accepted")),
            cross_record_component_substitution_allowed=False,
        )

    add(
        "versioned_adjudication",
        "satisfied",
        "read_only_candidate_no_transaction_or_library_mutation",
        satisfied_evidence=["immutable_source_reference", "writeback_disabled"],
        source_semantics_preserved=True,
        generated_object_is_candidate=True,
        automatic_writeback=False,
        human_confirmation_required_for_writeback=True,
    )

    guard_state = combine_guard_states([guard["status"] for guard in guards])
    modalities = sorted({
        item.get("modality", "unspecified")
        for item in proposition.get("source_sentences") or []
        if isinstance(item, dict)
    })
    evidence_strength = {
        "record_count": len(records),
        "qualified_record_count": len(qualified),
        "source_modalities": modalities,
        "source_modality_preserved": True,
        "reliability_sentence_ids": [item["id"] for item in reliability],
        "reliability_constraints_propagated": True,
        "selective_source_list": selective,
        "cross_record_direction_agreement": evaluation.get("cross_record_direction_agreement", "not_summarized_for_this_type"),
        "cross_configuration_reproduction": "not_independently_evaluated",
        "independent_expert_review_of_this_algorithm_output": False,
        "independent_structural_evidence": "not_supplied",
        "confidence_score_computed": False,
        "reason": "Depth, ok status or rule hits are not combined into a mineral-attribution confidence score.",
    }
    reasoning_scope = {
        "source_proposition_type": kind,
        "execution_type": execution_kind,
        "behavior_role": execution.get("behavior_role"),
        "routing_rule_id": execution.get("routing_rule_id"),
        "dominant_mechanism": "not_independently_evaluated",
        "physical_preconditions": sorted({
            guard["rule_id"] for guard in guards
            if guard["rule_id"] in {
                "layered_transmission_goethite", "saturation_region_renyolds", "red_edge_hematite", "phlogopite_reliability", AR.RULE_ID,
                AT.RULE_ID, "water_rare_earth_competition", "resolution_limited_identifiability", "opaque_reflectance_grain_size", "instrument_band_position_calibration", CO.RULE_ID, JD.RULE_ID, MA.RULE_ID, IFR.RULE_ID,
            }
        }),
        "source_feature_type_unchanged": True,
        "region_precondition_attribution_graph_written_to_library": False,
    }
    return {
        "schema": "expert-inference-guards/1.0",
        "entry": entry,
        "uid": feature["uid"],
        "rule_ids": [guard["rule_id"] for guard in guards],
        "guards": guards,
        "guard_state": guard_state,
        "reasoning_scope": reasoning_scope,
        "evidence_strength": evidence_strength,
        "unassessed_dimensions": sorted({
            "unique_mineral_attribution",
            "independent_mechanism_attribution",
            "external_generalization",
            "independent_expert_review_of_algorithm_output",
        } | ({
            "saturation_caused_reflectance_peak_mechanism",
        } if saturation_triggered else set()) | ({
            "spectrally_inferred_K_Na_ratio",
            "absolute_crystallization_temperature",
        } if entry in AR.SUPPORTED_ENTRIES or entry in AT.TEMPERATURE_SERIES or alunite_model_context is not None else set()) | ({
            "unique_water_hydroxyl_attribution",
        } if any(guard["rule_id"] == "water_rare_earth_competition" for guard in guards) else set()) | ({
            "phase_identifiability_at_declared_resolution",
        } if any(guard["rule_id"] == "resolution_limited_identifiability" for guard in guards) else set()) | ({
            "grain_size_and_abundance_from_reflectance",
        } if any(guard["rule_id"] == "opaque_reflectance_grain_size" for guard in guards) else set()) | ({
            "absolute_opal_content",
            "unique_opal_vs_cristobalite_attribution",
        } if execution.get("routing_rule_id") == CO.RULE_ID else set()) | ({
            "Fe_site_deficiency_and_protonated_OH_charge_compensation",
            "A_site_hydronium_occupancy",
            "absolute_H3O_or_Fe_deficiency_abundance",
        } if entry == JD.ENTRY and feature.get("uid") in {JD.PARENT_UID, JD.FEATURE_UID} else set()) | ({
            "absolute_octahedral_Al_content",
            "uncalibrated_universal_2.2um_composition_threshold",
        } if MA.scope(sample, feature) else set()) | ({
            "independent_Fe_valence_and_site_occupancy",
            "saturation_as_the_reflectance_peak_mechanism",
            "inverse_Fe_rich_classification_from_one_band",
        } if entry == IFR.ENTRY and feature.get("uid") in {IFR.PARENT_UID, IFR.SHOULDER_UID, IFR.PEAK_UID, *IFR.FE2_UIDS} else set())),
        "required_evidence": sorted({
            evidence for guard in guards for evidence in guard["missing_evidence"]
        }),
        "H_state": "not_independently_evaluated",
        "writeback_eligible": False,
        "boundary": "Expert-given scope and measured checks are traceable but do not prove H. Reliability, modality and unresolved dimensions remain explicit.",
    }
