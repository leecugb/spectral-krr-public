"""Project decisions from clay IR observations; literature matches alone never vote."""
import itertools
import math
import re
from collections import defaultdict

import clay_ir_reasoning as CIR

SCHEMA = "clay-structural-decision/1.0"
OH_RULES = {"AlOH_combination_pair", "MgOH_combination_pair"}
# Two independent NIR roles are a project consistency check. They do not fill
# either endpoint of the chapter's MIR -> NIR relations by extrapolation.
# (profile, source labels, mechanism, first role alternatives, second role alternatives)
PROFILES = (
    ("kaolinite_inner_OH", ("kaolinite",), "AlOH", ("KAO-022",), ("KAO-041",)),
    ("kaolinite_surface_OH", ("kaolinite",), "AlOH", ("KAO-023","KAO-024"), ("KAO-042","KAO-043")),
    ("dickite_surface_OH", ("dickite",), "AlOH", ("KAO-032","KAO-033","KAO-034"), ("KAO-042","KAO-043")),
    ("halloysite_surface_OH", ("halloysite",), "AlOH", ("KAO-036",), ("KAO-042","KAO-043")),
    ("pyrophyllite_structural_OH", ("pyrophyllite",), "AlOH", ("PYR-007",), ("PYR-008",)),
    ("muscovite_structural_OH", ("muscovite",), "AlOH", ("MIC-018",), ("MIC-020",)),
    ("illite_structural_OH", ("illite",), "AlOH", ("MIC-007",), ("MIC-008",)),
    ("vermiculite_water", ("vermiculite",), "H2O", ("MIC-034",), ("MIC-035",)),
    ("lizardite_structural_OH", ("lizardite","serpentine"), "MgOH", ("SER-011","SER-013"), ("SER-017","SER-018")),
    ("chrysotile_structural_OH", ("chrysotile","serpentine"), "MgOH", ("SER-012","SER-014"), ("SER-017","SER-018")),
    ("talc_Mg3OH", ("talc",), "MgOH", ("TAL-009",), ("TAL-013","TAL-014")),
    ("beidellite_Al2OH", ("beidellite","smectite"), "AlOH", ("DSM-019",), ("DSM-023",)),
    ("smectite_Al2OH", ("montmorillonite","smectite"), "AlOH", ("DSM-020",), ("DSM-024",)),
    ("smectite_AlMgOH", ("montmorillonite","smectite"), "AlMgOH", ("DSM-020",), ("DSM-025",)),
    ("smectite_interlayer_water", ("beidellite","montmorillonite","smectite"), "H2O", ("DSM-021",), ("DSM-022",)),
    ("trioctahedral_smectite_water", ("hectorite","saponite","griffithite"), "H2O", ("TSM-019",), ("TSM-020",)),
    ("nontronite_FeOH", ("nontronite",), "FeOH", ("NON-012",), ("NON-013",)),
    ("hectorite_structural_OH", ("hectorite",), "MgOH", ("TSM-017",), ("TSM-021",)),
    ("saponite_structural_OH", ("saponite",), "MgOH", ("TSM-017",), ("TSM-022","TSM-023")),
    ("palygorskite_Al2OH", ("palygorskite",), "AlOH", ("PAL-026",), ("PAL-035",)),
    ("palygorskite_AlFeOH", ("palygorskite",), "AlFeOH", ("PAL-027",), ("PAL-036",)),
    ("sepiolite_water", ("sepiolite",), "H2O", ("PAL-034",), ("PAL-042","PAL-043")),
)
WATER_ENVIRONMENTS = {
    "KAO-045": "adsorbed", "SER-016": "surface_hydrogen_bonded",
    "DSM-021": "interlayer_hydrogen_bonded", "DSM-022": "hydrogen_bonded",
    "TSM-019": "molecular", "TSM-020": "hydrogen_bonded", "MIC-034": "molecular",
    "MIC-035": "molecular", "PAL-034": "multiple_populations",
    "PAL-042": "coordinated", "PAL-043": "zeolitic",
}
CLAY_LABELS = {name for _, names in CIR.FAMILY_TOKENS for name in names}
MIR_LABELS = {"KAO": ("kaolinite",), "PYR": ("pyrophyllite",), "MIC": ("illite",),
              "TAL": ("talc",), "SER": ("lizardite","chrysotile","serpentine")}
SITE_ALTERNATIVES = {
    "Al2OH": ("DSM-023","DSM-024","PAL-026","PAL-035","PAL-037","MIC-003"),
    "AlMgOH": ("DSM-025","DSM-004","DSM-007","DSM-009","DSM-011","MIC-004"),
    "AlFe3+OH": ("DSM-026","DSM-027","DSM-028","DSM-010","PAL-027","PAL-036","MIC-025"),
    "Mg3OH": ("TAL-009","CHL-008","CHL-009","MIC-036","MIC-040","PAL-032"),
    "Mg2Fe2+OH": ("TAL-010",), "MgFe2+_2OH": ("TAL-011",), "Fe2+_3OH": ("TAL-012","NON-012","NON-013"),
}
# The role of the source mineral is a model assumption, not observed occupancy.
SITE_CLASS = {
    "dioctahedral": ("kaolinite","halloysite","dickite","muscovite","illite","pyrophyllite",
                     "beidellite","montmorillonite","nontronite"),
    "trioctahedral": ("talc","lizardite","chrysotile","serpentine","phlogopite","hectorite","saponite"),
}


def _labels(source):
    text = re.sub(r"[^a-z0-9]+", " ", source.lower()).strip()
    # Keep composite names and model IDs outside the single-source rule set.
    text = re.sub(r"^(wxl|well crystallized) ", "", text)
    return {"kaol": "kaolinite", "pyrophyl": "pyrophyllite"}.get(text, text)


def is_clay_source(source):
    label = _labels(source)
    return label in CLAY_LABELS or bool(set(label.split()).intersection(CLAY_LABELS))


def outside_aloh_cross_family_window(row, record):
    """Only an explicit out-of-scope Clark result can exempt a shortwave AlOH trigger."""
    guards = [g for g in (row.get("clark_context") or {}).get("guards", [])
              if g["rule_id"] == "band_2p3_cross_family_disambiguation"]
    if len(guards) != 1 or guards[0].get("status") != "not_applicable" or (
            guards[0].get("state") != "outside_2.3um_cross_family_window"):
        return False
    obs = [r for r in row.get("evaluation", {}).get("records", []) if r["record"] == record]
    target = (row.get("clay_ir_context") or {}).get("declared_target_um")
    if len(obs) != 1:
        return False
    pos = obs[0].get("cr_band_pos", obs[0].get("band_pos"))
    if not all(_valid(x) and 2.14 <= x < 2.28 for x in (target, pos)):
        return False
    # The 2.20 trigger can still rely on a 2.30 companion. Only a separately
    # satisfied 2.40 alternative lets the mechanism stand without that band.
    candidates = (row.get("hunt_context") or {}).get("candidates", [])
    traces = [r for c in candidates if c["rule_id"] == "AlOH_combination_pair"
              for r in c.get("records", []) if r.get("record") == record]
    if len(traces) != 1:
        return False
    companion = traces[0].get("trace_by_id", {}).get("companion_near_2p3_or_2p4", {})
    return companion.get("state") == "satisfied" and any(
        a.get("record") == record and a.get("state") == "satisfied"
        and _valid(a.get("band_pos")) and 2.36 < a["band_pos"] <= 2.44
        for a in companion.get("alternatives", []))


def _guard_applies_to_record(guard, native_row, record):
    reviews = guard.get("record_evidence_review")
    if isinstance(reviews, list) and reviews:
        for review in reviews:
            if review.get("record") == record:
                return bool(review.get("satisfied")) and not review.get("missing")
        return False
    pairs = guard.get("pair_records")
    if isinstance(pairs, list) and pairs:
        return any(pair.get("record") == record and (
            pair.get("water_present_supported") or pair.get("hydroxyl_only_candidate")
            or pair.get("qualified_absorption_pair")
        ) for pair in pairs)
    records = (native_row.get("evaluation") or {}).get("records") or []
    return len(records) == 1 and records[0].get("record") == record


def _clark_reasons(row, record, wavelength):
    guards = {g["rule_id"]: g for g in row.get("clark_context", {}).get("guards", [])}
    required = {"measurement_preconditions", "wavelength_axis_calibration_guard", "continuum_division"}
    if 1.34 <= wavelength <= 1.48 or 1.8 <= wavelength <= 2.0:
        required.update(("observing_condition_diagnostic_availability", "water_hydroxyl_pair"))
    if wavelength >= 2.14:
        required.add("reference_standard_artifact_guard")
    if 2.28 <= wavelength <= 2.36:
        required.add("band_2p3_cross_family_disambiguation")
    reasons = {"clark:" + n for n, g in guards.items() if g.get("status") in ("violated", "evidence_missing")}
    for n in required:
        g = guards.get(n, {})
        if g.get("status") != "satisfied" or not _guard_applies_to_record(g, row, record):
            reasons.add("clark:" + n)
    return reasons


def _valid(x):
    return isinstance(x, (float,int)) and not isinstance(x, bool) and math.isfinite(x) and x > 0


def _observation(ref, row, unit_id, registry, definitions, calibration):
    """Intersect spectrum, checked vector and the original semantic candidate set."""
    uid = ref["identity"]["uid"]
    record = ref["source_record"]["record"]
    clay = row.get("clay_ir_context") or {}
    stored = ref.get("reference_vector") or {}
    center = stored.get("cr_band_pos", stored.get("band_pos"))
    sources = sorted({_labels(c["label"]) for c in ref.get("source_proposition", {}).get("attribution_candidates", [])
                      if c.get("label") and c.get("expert_semantic_validity") == "valid_expert_semantics"})
    base = {"uid": uid, "unit_id": unit_id, "record": record, "center_um": center,
            "expert_sources": sources,
            "matched_ids": [], "sites": [], "blocking_reasons": [], "state": "unavailable"}
    def unavailable(reason):
        return dict(base, blocking_reasons=[reason])
    if not clay.get("candidate_contexts"):
        return unavailable(clay.get("state", "clay_context_missing"))
    if (ref.get("fingerprint_available_checkbox_checked") is not True or
            ref.get("source_proposition", {}).get("polarity") != "present" or
            row.get("polarity") != "present" or row.get("execution_type") != "band_observation"):
        return unavailable("checked_present_band_required")
    if clay.get("identity") != {"entry":ref["identity"]["entry"], "uid":uid} or (
            row.get("clay_ir_registry_sha256") != registry["_source_sha256"]):
        return unavailable("stale_or_unbound_context")
    if not _valid(center) or stored.get("cr_at_endpoint"):
        return unavailable("saved_center_unqualified")
    ev = row.get("evaluation") or {}
    observed = [r for r in ev.get("records", []) if r.get("record") == record]
    if len(observed) != 1:
        return unavailable("unique_declared_record_required")
    obs = observed[0]
    pos = obs.get("cr_band_pos", obs.get("band_pos"))
    if (obs.get("status") != "ok" or obs.get("position_compatible") is not True or
            obs.get("cr_at_endpoint") or not _valid(pos)):
        return unavailable("qualified_position_on_record_required")
    regime = CIR.regime_for_wavelength(center)
    matched, review = set(), set()
    for candidate in clay["candidate_contexts"]:
        code = candidate["feature_id"]
        band = definitions.get(code)
        if (not band or band["regime"] != regime or CIR.regime_for_wavelength(pos) != regime
                or band["mineral_family"] not in clay.get("source_family_scope", {}).get("families", [])):
            continue
        if (band["assignment_status"] != "literature_assignment" or
                candidate.get("assignment_status") != band["assignment_status"]):
            review.add(code)
            continue
        if all(CIR._distance(value, band, 0.02)[2] for value in (center, pos)):
            matched.add(code)
    reasons = _clark_reasons(row, record, pos)
    if calibration.get("declared_record_state") != "support_on_qualified_record" or (
            calibration.get("algorithmic_replay_unresolved") is not False):
        reasons.add("declared_record_replay_unresolved")
    if ev.get("availability_downgrade_applied"):
        reasons.add("target_availability_unresolved")
    return dict(base, measured_center_um=pos, regime=regime, matched_ids=sorted(matched),
                review_only_ids=sorted(review), blocking_reasons=sorted(reasons),
                water_environments=sorted({WATER_ENVIRONMENTS[i] for i in matched if i in WATER_ENVIRONMENTS}),
                vibration_roles={i: definitions[i]["vibration_assignment"] for i in sorted(matched)},
                sites=[s for s, ids in SITE_ALTERNATIVES.items() if matched.intersection(ids)],
                state="matched" if matched else "no_admissible_assignment")


def _witnesses(observations, roles):
    choices = [[(o, sorted(set(o["matched_ids"]).intersection(role))) for o in observations
                if set(o["matched_ids"]).intersection(role)] for role in roles]
    for assignment in itertools.product(*choices):
        endpoints = [o for o, _ in assignment]
        if any(len({o[k] for o in endpoints}) != len(roles)
               for k in ("uid", "unit_id", "center_um", "measured_center_um")):
            continue
        yield {
            "uids": [o["uid"] for o in endpoints],
            "units": [o["unit_id"] for o in endpoints],
            "role_matches": [matches for _, matches in assignment],
            "blocking_reasons": sorted({reason for o in endpoints for reason in o["blocking_reasons"]}),
        }


def evaluate_records(references, units, native, calibration):
    """Build source-independent alternatives within checked entry/record partitions."""
    registry = CIR.load_registry()
    definitions = {item["feature_id"]:item for item in registry["features"]}
    groups = defaultdict(list)
    for ref in references:
        entry, uid = ref["identity"]["entry"], ref["identity"]["uid"]
        record = ref["source_record"]["record"]
        row = native.get((entry, uid), {})
        ctx = row.get("clay_ir_context") or {}
        if ctx.get("candidate_contexts") or ctx.get("calculated_not_detected_contexts"):
            groups[entry, record].append(_observation(
                ref, row, units[entry,uid], registry, definitions, calibration.get((entry, uid), {})))
    results = {}
    for (entry, record), observations in sorted(groups.items()):
        observations.sort(key=lambda x:x["uid"])
        matched = {i for o in observations for i in o["matched_ids"]}
        pairs, relations = [], []
        for profile, labels, carrier, first, second in PROFILES:
            for evidence in _witnesses(observations, (first, second)):
                pairs.append(dict(evidence, profile=profile, sources=list(labels), carrier=carrier))
        for index, relation in enumerate(CIR.RELATIONS):
            codes = relation["from"] + relation["to"]
            if not matched.intersection(codes):
                continue
            missing = sorted(set(codes)-matched)
            witnesses = list(_witnesses(observations, [(code,) for code in codes]))
            if missing:
                status = "missing_endpoints"
            elif not witnesses:
                status = "not_independent"
            elif any(not x["blocking_reasons"] for x in witnesses):
                status = "qualified_geometry_not_confirmation"
            else:
                status = "pending_measurement"
            relations.append(dict(relation, relation_id=index, missing=missing, witnesses=witnesses,
                                  state=status, physical_absence_inferred=False))
        results[entry,record] = {
            "schema": SCHEMA, "entry":entry, "record":record, "registry_sha256":registry["_source_sha256"],
            "observations":observations, "nir_pairs":pairs, "mir_nir_relations":relations,
            "mineral_identity_proven":False, "writeback_eligible":False,
        }
    return results


def _relation_applies(label, relation):
    first = relation["from"][0]
    if first.startswith("SER"):
        return label in ("serpentine", "chrysotile" if first == "SER-001" else "lizardite")
    return label in MIR_LABELS.get(first[:3], ())


def decide(source_label, member_uids, result):
    """A source must own both roles. Unattributed alternatives can only limit it."""
    label = _labels(source_label)
    members = set(member_uids)
    observations = [o for o in result.get("observations", []) if o["uid"] in members
                    and label in o["expert_sources"]]
    allowed = {o["uid"] for o in observations}
    by_uid = {o["uid"]: o for o in observations}
    applies = is_clay_source(source_label)
    pairs = result.get("nir_pairs", [])
    candidates = []
    for w in pairs:
        if label not in w["sources"] or not set(w["uids"]) <= allowed:
            continue
        # Two assignments of a shared measured feature cannot corroborate one another.
        rivals = sorted({other["profile"] for other in pairs
                         if other["profile"] != w["profile"] and set(w["units"]).intersection(other["units"])})
        reasons = list(w["blocking_reasons"])
        if rivals:
            reasons.append("competing_structural_profiles")
        sites = sorted({s for uid in w["uids"] for s in by_uid[uid]["sites"]})
        waters = sorted({WATER_ENVIRONMENTS[i] for role in w["role_matches"]
                         for i in role if i in WATER_ENVIRONMENTS})
        if w["carrier"] != "H2O" and len(sites) > 1:
            reasons.append("competing_cation_sites")
        if w["carrier"] == "H2O" and {"zeolitic", "coordinated"} <= set(waters):
            reasons.append("competing_water_environments")
        candidates.append(dict(w, competing_profiles=rivals, site_alternatives=sites,
                               water_environments=waters, blocking_reasons=reasons))
    mir = []
    for rel in result.get("mir_nir_relations", []):
        if not _relation_applies(label, rel):
            continue
        for witness in rel["witnesses"]:
            if set(witness["uids"]) <= allowed:
                mir.append(dict(witness, relation_id=rel["relation_id"]))
    if not applies:
        state = "not_applicable"
    elif any(not c["blocking_reasons"] for c in candidates):
        state = "qualified_nir_candidate"
    elif any(c["competing_profiles"] for c in candidates):
        state = "competing_structural_profiles"
    elif any("competing_cation_sites" in c["blocking_reasons"] for c in candidates):
        state = "competing_cation_sites"
    elif any("competing_water_environments" in c["blocking_reasons"] for c in candidates):
        state = "competing_water_environments"
    elif candidates:
        state = "nir_pair_pending_measurement"
    elif mir:
        state = "mir_nir_relation_only"
    elif observations:
        state = "incomplete_or_unqualified"
    else:
        state = "no_admissible_observations"
    return {
        "schema": SCHEMA, "applies": applies, "state": state, "source":label,
        "site_class_hypothesis":next((k for k, names in SITE_CLASS.items() if label in names), None),
        "nir_candidates": candidates, "mir_nir_witnesses":mir,
        "mir_state": ("qualified_relation_not_confirmation" if any(not w["blocking_reasons"] for w in mir)
                      else "pending_measurement" if mir else "unresolved_missing_independent_endpoints"
                      if any(_relation_applies(label, rel) for rel in CIR.RELATIONS)
                      else "no_registered_relation" if applies else "not_applicable"),
        "site_occupancy_proven": False, "writeback_eligible":False,
    }


def constrain_links(framework, decision):
    """Require a corresponding fully qualified pair for clay OH links only."""
    for link in framework["hunt_source_compatibility_rows"]:
        rid, uid = link["rule_id"], link["uid"]
        if rid not in OH_RULES or not decision["applies"] or not link["compatible"]:
            continue
        eligible = [c for c in decision["nir_candidates"] if not c["blocking_reasons"]
                    and c["carrier"] + "_combination_pair" == rid and c["uids"][1] == uid]
        link["clay_profiles"] = sorted({c["profile"] for c in eligible})
        if not eligible:
            link["blocking_reasons"].append("clay_ir:independent_qualified_pair_required")
            link["joint_constraints_satisfied"] = False
    framework["joint_hunt_clark_rule_ids"] = sorted({
        x["rule_id"] for x in framework["hunt_source_compatibility_rows"] if x["joint_constraints_satisfied"]
    })
