#!/usr/bin/env python3
"""Type-specific, read-only evaluators for spectral semantic propositions.

Band presence, absence, same-record band-depth ratios and region observations
use different logic. The evaluators operate on card spectra for candidate
review only. They do not migrate geometry or write scientific conclusions.
"""
import argparse
import collections
import copy
import hashlib
import json
import math
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "skills" / "spectral-features"))
import analyze as A
import mechanism_audit as mechanism
import spectral_inference as SI
import spectral_semantics as SS
import clark_rules as CR
import hunt_rules as HR
import fingerprint_match as FM
import physical_guards as PG
import expert_reasoning as ER
import slope_break_reasoning as SBR
import chalcedony_opal as CO
import jarosite_defect as JD
import illite_fe_rich as IFR
import implicit_reasoning as IMF
import spectral_modeling.knowledge as SMK
import clay_ir_reasoning as CIR
from card_audit.B033_geometry import edge_transition_geometry, numeric_values, peak_geometry_endpoint_cr, nearest, fingerprint_shoulder_geometry

SCHEMA = "spectral-proposition-evaluation/1.1"
OFFICIAL_AXES = {
    "ASDNG": "splib07a_Wavelengths_ASD_0.35-2.5_microns_2151_ch.txt",
    "ASDFR": "splib07a_Wavelengths_ASD_0.35-2.5_microns_2151_ch.txt",
    "ASDHR": "splib07a_Wavelengths_ASD_0.35-2.5_microns_2151_ch.txt",
    "BECK": "splib07a_Wavelengths_BECK_Beckman_0.2-3.0_microns.txt",
    "NIC4": "splib07a_Wavelengths_NIC4_Nicolet_1.12-216microns.txt",
}


class CardRepository:
    def __init__(self, cards_dir):
        self.cards_dir = Path(cards_dir)
        self._cache = {}
        self._card_paths = {}
        self._remaining_cards = None

    def curves(self, entry):
        # Only cache a completed load. A failed official lookup must never
        # leave card spectra available as a substitute on the next feature.
        if entry not in self._cache:
            self._cache[entry] = self._load_curves(entry)
        return self._cache[entry]

    def _read_card(self, entry):
        # Index as we go. Keep the first matching path in sorted order,
        # without retaining every HTML document or parsing unrelated spectra.
        if entry in self._card_paths:
            path = self._card_paths[entry]
            text = path.read_text(encoding="utf-8")
            match = re.search(r'data-sample="([^"]+)"', text)
            if not match or match.group(1) != entry:
                raise ValueError(f"card identity changed for {entry}: {path.name}")
            return path, text
        if self._remaining_cards is None:
            self._remaining_cards = iter(sorted(self.cards_dir.glob("*.html")))
        for path in self._remaining_cards:
            text = path.read_text(encoding="utf-8")
            match = re.search(r'data-sample="([^"]+)"', text)
            if match:
                self._card_paths.setdefault(match.group(1), path)
                if match.group(1) == entry:
                    return path, text
        raise ValueError(f"no card found for {entry}")

    def _load_curves(self, entry):
        path, text = self._read_card(entry)
        spectra = json.loads(re.search(r"SPECTRA\s*=\s*(\[.*?\]);\s*\n", text, re.S).group(1))
        curves = {}
        duplicate_records = []
        for curve in spectra:
            if not curve.get("record") or not curve.get("x") or not curve.get("y"):
                continue
            value = {
                "sensor": curve.get("sensor"),
                "measurement": curve.get("measurement"),
                "meta_html": curve.get("meta_html"),
                "x": [float(value) for value in curve["x"]],
                "y": [float(value) for value in curve["y"]],
            }
            record = curve["record"]
            if record in curves:
                if curves[record] != value:
                    raise ValueError(f"conflicting duplicate card record for {entry}: {record}")
                duplicate_records.append(record)
                continue
            curves[record] = value
        return {
            "card": path.name, "curves": curves,
            "duplicate_identical_records_collapsed": sorted(set(duplicate_records)),
        }


class OfficialRecordRepository(CardRepository):
    """Resolve card-record identities to authoritative full USGS records."""

    source_basis = "official_full_record_candidate_reanalysis"

    def __init__(self, cards_dir, usgs_dir):
        super().__init__(cards_dir)
        self.usgs_dir = Path(usgs_dir)
        self.base = self.usgs_dir / "ASCIIdata" / "ASCIIdata_splib07a"
        self._official_cache = {}
        self._record_paths = None

    @staticmethod
    def _sha256(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def _official_curve(self, sensor, record):
        key = (sensor, record)
        if key in self._official_cache:
            return self._official_cache[key]
        if sensor not in OFFICIAL_AXES:
            raise ValueError(f"unsupported official sensor: {sensor}")
        axis_path = self.base / OFFICIAL_AXES[sensor]
        if self._record_paths is None:
            paths = collections.defaultdict(list)
            for path in self.base.rglob("*.txt"):
                if "errorbars" not in path.parts:
                    paths[path.name].append(path)
            self._record_paths = paths
        # Record names are literal identifiers, never glob patterns.
        matches = self._record_paths.get(record, ())
        if len(matches) != 1:
            raise ValueError(f"official record match count for {record}: {len(matches)}")
        record_path = matches[0]
        x = numeric_values(axis_path)
        y = numeric_values(record_path)
        if len(x) != len(y):
            raise ValueError(f"official axis/data length mismatch for {record}")
        value = {
            "curve": {"sensor": sensor, "x": x, "y": y},
            "provenance": {
                "axis": OFFICIAL_AXES[sensor],
                "axis_sha256": self._sha256(axis_path),
                "record": str(record_path.relative_to(self.base)),
                "record_sha256": self._sha256(record_path),
            },
        }
        self._official_cache[key] = value
        return value

    def _load_curves(self, entry):
        card = super()._load_curves(entry)
        curves = {}
        provenance = {}
        for record, raw in card["curves"].items():
            official = self._official_curve(raw["sensor"], record)
            curves[record] = {
                **official["curve"],
                "measurement": raw.get("measurement"),
                "meta_html": raw.get("meta_html"),
            }
            provenance[record] = {
                **official["provenance"],
                "measurement": raw.get("measurement"),
                "card_measurement_provenance": "card_SPECTRA_measurement",
            }
        return {
            "card": card["card"], "curves": curves,
            "duplicate_identical_records_collapsed": card.get("duplicate_identical_records_collapsed") or [],
            "source_basis": self.source_basis, "record_provenance": provenance,
        }


def _aggregate_input_qa(per_record_qa):
    """Summarize explicit physical-input QA (negative/non-finite counts and flags)."""
    per_record_qa = [q for q in per_record_qa if q]
    warnings = sorted({w for q in per_record_qa for w in q.get("warnings", [])})
    negative_total = sum(q.get("negative_reflectance_count", 0) for q in per_record_qa)
    nonfinite_total = sum(q.get("nonfinite_reflectance_count", 0) for q in per_record_qa)
    nonpositive_records = sum(
        1 for q in per_record_qa if "nonpositive_reflectance_continuum_hazard" in q.get("warnings", [])
    )
    if negative_total or nonpositive_records:
        state = "nonphysical_negative_or_nonpositive_reflectance_flagged"
    elif nonfinite_total or any(q.get("dropped") for q in per_record_qa):
        state = "input_points_dropped"
    elif per_record_qa:
        state = "ok"
    else:
        state = "not_evaluated"
    return {
        "physical_input_state": state,
        "negative_reflectance_point_count": negative_total,
        "nonfinite_reflectance_point_count": nonfinite_total,
        "records_with_nonpositive_reflectance": nonpositive_records,
        "warnings": warnings,
        "policy": "negative reflectance is flagged explicitly; non-positive continuum cannot yield CR geometry",
    }


def _interval_unavailability(input_qa, x, left, right):
    if not x or x[0] > left or x[-1] < right:
        return "not_testable_no_spectrum_coverage"
    if (input_qa or {}).get("channel_gap_count"):
        return "not_testable_channel_gap"
    return "not_testable_contiguous_interval"


def _anchored(record, raw, target, noise_multiplier, center_tolerance, half_window=0.025):
    x, y, input_qa = A.clean_with_qa(raw["x"], raw["y"])
    base = {
        "record": record, "sensor": raw["sensor"], "measurement": raw.get("measurement"),
        "requested_center": target, "input_qa": input_qa,
        "continuum_method": "local_centered_endpoint_linear_v1",
        "depth_definition": "1-min(reflectance/linear_endpoint_continuum)",
    }
    local_half_window = max(0.03, half_window)
    local_left, local_right = target - local_half_window, target + local_half_window
    global_coverage = bool(x) and x[0] <= local_left and local_right <= x[-1]
    segment = A.contiguous_segment(input_qa, local_left, local_right) if x else None
    if segment is None:
        if not global_coverage:
            status = "no_spectrum_coverage"
            availability = "not_testable_no_spectrum_coverage"
        elif input_qa.get("channel_gap_count"):
            status = "not_testable_channel_gap"
            availability = "not_testable_channel_gap"
        else:
            status = "insufficient_contiguous_coverage"
            availability = "not_testable_contiguous_interval"
        return dict(
            base, status=status, diagnostic_availability=availability,
            depth=0.0, band_pos=target, position_compatible=False,
            observation_qualified=False, contiguous_segment=None,
        )
    base["contiguous_segment"] = segment
    noise_y = list(y)
    points = [
        (xv, yv) for xv, yv in zip(x, y)
        if segment["left"] - 1e-12 <= xv <= segment["right"] + 1e-12
    ]
    x = [point[0] for point in points]
    y = [point[1] for point in points]
    base["calculation_point_count"] = len(x)
    # Contiguity controls geometry only in this contract migration.  Preserve
    # the established full-record noise estimate; local-noise changes require
    # a separate sensitivity audit rather than being hidden in gap handling.
    sigma = A.noise_sigma(noise_y)
    median = abs(sorted(noise_y)[len(noise_y) // 2]) or 1.0
    floor = max(0.003, noise_multiplier * sigma / median)
    band = A.anchored_band(x, y, target, floor, half_window=half_window, center_tolerance=center_tolerance)
    if not band["endpoints"]:
        return dict(
            base,
            status=band["status"], depth=0.0, band_pos=None, raw_band_pos=None,
            endpoints=[], position_compatible=False,
            geometry_status_before_noise=band["geometry_status_before_noise"],
            noise_sigma=sigma, depth_floor=floor,
            continuum_left_reflectance=None, continuum_right_reflectance=None,
            raw_continuum_slope_per_um=None, raw_at_endpoint=None,
            observation_qualified=False,
        )
    left, right = band["endpoints"]
    left_index = min(range(len(x)), key=lambda index: abs(x[index] - left))
    right_index = min(range(len(x)), key=lambda index: abs(x[index] - right))
    left_reflectance, right_reflectance = y[left_index], y[right_index]
    raw_slope = (right_reflectance - left_reflectance) / (right - left) if right > left else None
    return dict(
        base,
        status=band["status"],
        depth=round(band["depth"], 5),
        band_pos=round(band["center"], 4),
        cr_band_pos=round(band["center"], 4),
        raw_band_pos=round(band["raw_band_pos"], 4),
        endpoints=[round(value, 4) for value in band["endpoints"]],
        continuum_endpoints=[round(value, 4) for value in band["endpoints"]],
        position_compatible=band["position_compatible"],
        geometry_status_before_noise=band["geometry_status_before_noise"],
        noise_sigma=sigma,
        depth_floor=floor,
        continuum_left_reflectance=left_reflectance,
        continuum_right_reflectance=right_reflectance,
        raw_continuum_slope_per_um=raw_slope,
        raw_at_endpoint=band.get("raw_at_endpoint"),
    )


def _anchored_records(curves, target, noise_multiplier, center_tolerance):
    return [
        _anchored(record, raw, target, noise_multiplier, center_tolerance)
        for record, raw in sorted(curves.items())
    ]


def _hunt_component_observation(record, raw, component, noise_multiplier, center_tolerance, cache=None):
    """Evaluate one Hunt component with the existing typed geometry."""
    cache = cache if cache is not None else {}
    if component.get("alternatives"):
        return HR.alternatives_observation([
            _hunt_component_observation(
                record, raw,
                dict(component, alternatives=None, **alternative),
                noise_multiplier, center_tolerance, cache,
            )
            for alternative in component["alternatives"]
        ])
    if component["type"] == "edge":
        key = (
            record, "edge", component["center_um"], tuple(component["interval_um"]),
            component.get("center_tolerance_um", center_tolerance), noise_multiplier,
            component["expected_direction"],
        )
        if key not in cache:
            packet = {
                "source_proposition": {
                    "target": {
                        "wavelength": component["center_um"],
                        "interval": component["interval_um"],
                    },
                },
            }
            result = evaluate_edge(
                packet, {record: raw}, noise_multiplier,
                component.get("center_tolerance_um", center_tolerance),
            )
            cache[key] = HR.edge_observation(result["records"][0], component["expected_direction"])
        return cache[key]
    key = (
        record, component["type"], component["center_um"],
        component.get("half_window_um", 0.025),
        component.get("center_tolerance_um", center_tolerance), noise_multiplier,
        component.get("weak_depth_max"),
    )
    if key not in cache:
        result = _anchored(
            record, raw, component["center_um"], noise_multiplier,
            component.get("center_tolerance_um", center_tolerance),
            half_window=component.get("half_window_um", 0.025),
        )
        cache[key] = HR.band_observation(result, component["type"], weak_depth_max=component.get("weak_depth_max"))
    return cache[key]


def _hunt_observations(packet, curves, clark_context, registry, noise_multiplier, center_tolerance, rules=None):
    """Build same-record observations for every triggered Hunt rule."""
    observations = {}
    cache = {}
    pair_records = None
    for guard in clark_context.get("guards") or []:
        if guard.get("rule_id") == "water_hydroxyl_pair":
            pair_records = [
                pair for pair in (guard.get("pair_records") or [])
                if pair.get("record") in curves
            ]
            break
    for rule in HR.triggered_rules(packet, registry) if rules is None else rules:
        if rule["id"] in HR.WATER_RULE_IDS:
            if pair_records is None:
                pair_records = CR._same_record_water_pair(curves, noise_multiplier, center_tolerance)
            observations[rule["id"]] = HR.water_pair_observations(rule, pair_records)
            continue
        by_record = {}
        for record, raw in sorted(curves.items()):
            by_record[record] = {
                component["id"]: _hunt_component_observation(
                    record, raw,
                    dict(
                        component,
                        half_window_um=component.get("half_window_um", registry["evaluation_contract"]["default_half_window_um"]),
                        weak_depth_max=rule.get("weak_depth_max"),
                    ),
                    noise_multiplier, center_tolerance, cache,
                )
                for component in rule["components"]
            }
        observations[rule["id"]] = by_record
    return observations


PRESENCE_NEGATIVE_MODELS = ("legacy_ok_only_v1", "decoupled_geometry_and_position_v1")
RAW_EDGE_POLICIES = ("r3_recorded_not_fatal", "unresolved_symmetric_with_absence")


def evaluate_presence(packet, curves, noise_multiplier=3.0, center_tolerance=0.02, decouple_negative=False, raw_edge_policy="r3_recorded_not_fatal"):
    """Evaluate band presence with explicit non-detection and raw-edge policies.

    Presence non-detection decision (audit D2/D3):
      - default decouple_negative=False (legacy_ok_only_v1) preserves the legacy
        ok-only model: non-ok noise_level records do not form an ok-qualified
        negative and yield ``unresolved_no_qualified_record``.
      - decouple_negative=True (decoupled_geometry_and_position_v1) yields
        ``not_observed_on_decoupled_non_detection`` ONLY when every record is a
        usable non-detection (noise_level + geometry ok + position compatible).
        Geometry and position gates are never bypassed. DD maps this state to
        ``evidence_missing`` (not ``violated``) because its records are non-ok.

    Raw-edge decision (audit D4):
      - default raw_edge_policy="r3_recorded_not_fatal" keeps R3 shoulder
        semantics: raw_at_endpoint is recorded and exposed via
        ``raw_edge_review_required`` rather than silently fatal to presence,
        whereas absence schema-1.1 maps raw_at_endpoint to
        ``absence_unresolved_raw_edge_minimum``. Weak presence and unresolved
        absence on such a record are complementary review signals, never mutual
        refutation and never proof of physical presence/absence of a phase.
      - raw_edge_policy="unresolved_symmetric_with_absence" applies the absence
        raw-edge gate symmetrically to presence: raw-edge records cannot support
        presence and yield ``presence_unresolved_raw_edge_minimum`` when they
        block the remaining aggregation from positive or qualified-negative states.
    """
    if raw_edge_policy not in RAW_EDGE_POLICIES:
        raise ValueError(f"unsupported raw_edge_policy: {raw_edge_policy}")
    target = packet["source_proposition"]["target"]["wavelength"]
    records = _anchored_records(curves, target, noise_multiplier, center_tolerance)
    if not records:
        return {"state": "presence_unresolved_no_records", "records": []}
    aggregation_records = []
    for record in records:
        row = dict(record)
        if raw_edge_policy == "unresolved_symmetric_with_absence" and record.get("raw_at_endpoint"):
            row["status"] = "geometry_unresolved_raw_edge_minimum"
            record["raw_edge_artifact"] = True
            record["presence_raw_edge_excluded"] = True
        aggregation_records.append(row)
    evidence = SI.summarize_curve_evidence(aggregation_records, decouple_negative=decouple_negative)
    raw_edge_count = sum(bool(record.get("raw_at_endpoint")) for record in records)
    state = evidence["filtered_state"]
    if (
        raw_edge_policy == "unresolved_symmetric_with_absence"
        and raw_edge_count
        and not evidence["ok_count"]
        and state in ("unresolved_no_qualified_record", "not_observed_on_decoupled_non_detection")
    ):
        state = "presence_unresolved_raw_edge_minimum"
    return {
        "state": state,
        "evidence": evidence,
        "decouple_negative": bool(decouple_negative),
        "negative_evidence_model": evidence["negative_evidence_model"],
        "raw_edge_policy": raw_edge_policy,
        "raw_at_endpoint_record_count": raw_edge_count,
        "raw_edge_review_required": bool(raw_edge_count),
        "physical_absence_proven": False,
        "input_qa": _aggregate_input_qa([record.get("input_qa") for record in records]),
        "records": records,
    }


_PHASE_PHRASE_STOP_WORDS = frozenset({
    "is", "are", "was", "were", "be", "been", "being", "lacking", "absent",
    "present", "absorption", "absorptions", "band", "bands", "feature",
    "features", "peak", "peaks", "region", "regions", "at", "near", "around",
    "in", "on", "of", "from", "by", "with", "without", "to", "for", "and", "or",
    "but", "which", "that", "this", "the", "a", "an", "not", "no", "can", "could",
    "may", "might", "expected", "observed", "detected", "visible", "group",
    "mineral", "minerals", "phase", "phases", "evidence",
})


def _phase_phrase_candidates(text):
    """Capture full multi-word phase names after evidence-of/for or attributable-to.

    Words accumulate until syntax/feature stop words or clause punctuation so
    "attributable to hydrous iron sulfate absorption" yields "hydrous iron
    sulfate" instead of truncating to "hydrous" or gluing on "absorption".
    """
    pattern = (
        r"(?:\bevidence\s+(?:of|for)\s+|\battributable\s+to\s+)"
        r"([A-Za-z][A-Za-z-]*(?:\s+[A-Za-z][A-Za-z-]*){0,5})"
    )
    found = []
    for match in re.finditer(pattern, text, re.I):
        words = []
        for token in match.group(1).split():
            if token.lower() in _PHASE_PHRASE_STOP_WORDS or len(words) >= 4:
                break
            words.append(token.lower())
        if words:
            found.append(" ".join(words))
    return found


def _absence_scope(packet):
    """Separate a pure band-absence claim from phase-attributed evidence absence."""
    proposition = packet["source_proposition"]
    source_sentences = []
    for item in proposition.get("source_sentences") or []:
        if isinstance(item, dict):
            source_sentences.append(item.get("text") or item.get("source_text") or "")
        else:
            source_sentences.append(str(item))
    text = " ".join(
        [proposition.get("expert_text_immutable") or ""] + source_sentences
    )
    candidates = [
        item["label"] for item in proposition.get("attribution_candidates") or []
        if item.get("label")
    ]
    candidates.extend(_phase_phrase_candidates(text))
    phase_required = bool(candidates) or bool(re.search(r"\bunderlying\b|\bunderlayer\b", text, re.I))
    masking = bool(re.search(r"\bunderlying\b|\bunderlayer\b|\bcoating\b|\bcoated\b|\btransmission\b", text, re.I))
    entry = packet.get("identity", {}).get("entry", "")
    if "goethite" in entry.lower() and "jarosite" in candidates:
        masking = True
    return {
        "phase_attribution_required": phase_required,
        "target_phase_candidates": sorted(set(candidates)),
        "masking_state": "unresolved" if masking else "not_declared",
        "scope_basis": "source_text_and_attribution_candidates",
    }


def evaluate_absence(packet, curves, noise_multiplier=3.0, center_tolerance=0.02):
    """Evaluate non-detection without attributing a detected band to a phase."""
    scope = _absence_scope(packet)
    target = packet["source_proposition"]["target"]["wavelength"]
    records = _anchored_records(curves, target, noise_multiplier, center_tolerance)
    interpretations = []
    for record in records:
        if record.get("raw_at_endpoint"):
            legacy_state = "absence_unresolved_raw_edge_minimum"
            state = legacy_state
            record["raw_edge_artifact"] = True
            record["position_compatible"] = False
        elif record["status"] == "ok" and record["position_compatible"]:
            legacy_state = "absence_contradicted_by_detected_band"
            state = (
                "detected_band_phase_unattributed"
                if scope["phase_attribution_required"] else legacy_state
            )
        elif (
            record["status"] == "noise_level"
            and record["position_compatible"]
            and record.get("geometry_status_before_noise") == "ok"
        ):
            legacy_state = "not_detected_above_threshold_on_usable_record"
            state = legacy_state
        else:
            legacy_state = "absence_unresolved_record_conditions"
            state = legacy_state
        interpretations.append(dict(
            record,
            absence_interpretation=state,
            legacy_unqualified_absence_interpretation=legacy_state,
        ))
    states = {record["absence_interpretation"] for record in interpretations}
    legacy_states = {record["legacy_unqualified_absence_interpretation"] for record in interpretations}
    if "detected_band_phase_unattributed" in states:
        state = "absence_unresolved_phase_attribution_required"
    elif "absence_contradicted_by_detected_band" in states:
        state = "absence_contradicted_by_detected_band"
    elif "absence_unresolved_raw_edge_minimum" in states:
        state = "absence_unresolved_raw_edge_minimum"
    elif "not_detected_above_threshold_on_usable_record" in states:
        state = "absence_not_detected_above_threshold"
    else:
        state = "absence_unresolved_no_usable_record"
    if "absence_contradicted_by_detected_band" in legacy_states:
        legacy_state = "absence_contradicted_by_detected_band"
    elif "absence_unresolved_raw_edge_minimum" in legacy_states:
        # D4 precedence repair: unresolved raw-edge minimum on any record must
        # not be outranked by non-detection on other records. The legacy label
        # stays absence_unresolved_no_usable_record (single-record F004 value
        # unchanged); phase-attribution unqualification remains legacy-only.
        legacy_state = "absence_unresolved_no_usable_record"
    elif "not_detected_above_threshold_on_usable_record" in legacy_states:
        legacy_state = "absence_not_detected_above_threshold"
    else:
        legacy_state = "absence_unresolved_no_usable_record"
    return {
        "state": state,
        "legacy_unqualified_state": legacy_state,
        **scope,
        "raw_edge_position_policy": "absence_schema_1_1_blocks_detection_and_non_detection",
        "physical_absence_proven": False,
        "input_qa": _aggregate_input_qa([record.get("input_qa") for record in records]),
        "records": interpretations,
    }


def _invalid_ratio_interval(pair, error_code):
    return {
        "state": "ratio_unresolved_invalid_interval",
        "pair": list(pair) if isinstance(pair, list) else None,
        "same_record_required": True,
        "ratio_range": None,
        "interval_error": error_code,
        "records": [],
    }


def evaluate_ratio(packet, curves, noise_multiplier=3.0, center_tolerance=0.02):
    """Evaluate two components on the same record before computing any ratio.

    Interval validation at the direct evaluator boundary (audit D5): requires
    two finite numeric bounds with left < right; inverted, degenerate or
    non-finite intervals return ``ratio_unresolved_invalid_interval`` without
    computing ratios on any record.
    """
    target = packet["source_proposition"].get("target") or {}
    pair = target.get("interval")
    if not isinstance(pair, list) or len(pair) != 2 or any(isinstance(v, bool) for v in pair):
        return _invalid_ratio_interval(pair, "two_numeric_bounds_required")
    try:
        left, right = map(float, pair)
    except (TypeError, ValueError):
        return _invalid_ratio_interval(pair, "non_numeric_bounds")
    if not math.isfinite(left) or not math.isfinite(right):
        return _invalid_ratio_interval(pair, "non_finite_bounds")
    if left >= right:
        return _invalid_ratio_interval(pair, "inverted_or_degenerate_bounds")
    records = []
    for record, raw in sorted(curves.items()):
        a = _anchored(record, raw, left, noise_multiplier, center_tolerance)
        b = _anchored(record, raw, right, noise_multiplier, center_tolerance)
        usable = a["status"] == "ok" and b["status"] == "ok" and a["position_compatible"] and b["position_compatible"]
        ratio = a["depth"] / b["depth"] if usable and b["depth"] > 0 else None
        records.append({
            "record": record,
            "sensor": raw["sensor"],
            "depth_a": a,
            "depth_b": b,
            "numerator_center_um": left,
            "denominator_center_um": right,
            "same_record_pair_usable": usable,
            "ratio_measured": ratio,
            "state": "ratio_components_usable" if usable else "ratio_unresolved_component_conditions",
        })
    usable_values = [record["ratio_measured"] for record in records if record["ratio_measured"] is not None]
    if usable_values:
        state = "ratio_observation_available_for_review"
    elif records:
        state = "ratio_unresolved_no_qualified_same_record_pair"
    else:
        state = "ratio_unresolved_no_records"
    return {
        "state": state,
        "pair": [left, right],
        "numerator_denominator_order": {
            "numerator_center_um": left,
            "denominator_center_um": right,
            "definition": "depth_at_first_declared_center/depth_at_second_declared_center",
        },
        "mechanism_review_state": "not_independently_evaluated",
        "same_record_required": True,
        "ratio_geometry_note": "anchored_CR_half_depth_ratios_are_not_directly_interchangeable_with_stored_handle_wide_ratios",
        "ratio_range": [min(usable_values), max(usable_values)] if usable_values else None,
        "input_qa": _aggregate_input_qa([
            q for record in records for q in (
                record["depth_a"].get("input_qa"), record["depth_b"].get("input_qa"),
            )
        ]),
        "records": records,
    }


def _linear_stats(points, sigma=0.0, noise_multiplier=3.0):
    """Describe trend and non-monotonic structure without assigning a band."""
    if len(points) < 5:
        return None
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    mean_x = sum(xs) / len(xs)
    mean_y = sum(ys) / len(ys)
    numerator = sum((x - mean_x) * (y - mean_y) for x, y in points)
    denominator = sum((x - mean_x) ** 2 for x in xs)
    slope = numerator / denominator if denominator else None
    median = sorted(ys)[len(ys) // 2] or 1.0
    noise_floor = max(0.003 * abs(median), noise_multiplier * sigma)
    smoothed = A.smooth(ys, k=7)
    prominence = max(noise_floor, 1e-12)
    minima = A.local_extrema(xs, smoothed, "min", min_prominence=prominence, min_points=3)
    maxima = A.local_extrema(xs, smoothed, "max", min_prominence=prominence, min_points=3)
    delta = ys[-1] - ys[0]
    nonmonotonic = bool(minima or maxima)
    return {
        "point_count": len(points),
        "left": xs[0],
        "right": xs[-1],
        "start_reflectance": ys[0],
        "end_reflectance": ys[-1],
        "delta_reflectance": delta,
        "mean_reflectance": mean_y,
        "linear_slope": slope,
        "observed_direction": "rising" if slope and slope > 0 else "falling" if slope and slope < 0 else "flat",
        "linear_delta_above_noise": abs(delta) >= noise_floor,
        "noise_sigma": sigma,
        "noise_multiplier": noise_multiplier,
        "delta_noise_floor": noise_floor,
        "nonmonotonic_structure_detected": nonmonotonic,
        "internal_minimum_positions": [xs[index] for index, _ in minima],
        "internal_maximum_positions": [xs[index] for index, _ in maxima],
        "flat_region_candidate": abs(delta) < noise_floor and not nonmonotonic,
        "structure_detection": "seven_point_smoothing_for_structure_only; endpoints_and_delta_use_raw_values",
    }


def _closed_interval(target):
    interval = target.get("interval")
    wavelength = target.get("wavelength")
    if isinstance(interval, list) and len(interval) == 2:
        try:
            left, right = map(float, interval)
        except (TypeError, ValueError):
            return None, "invalid_interval"
        if not math.isfinite(left) or not math.isfinite(right) or left >= right:
            return None, "invalid_interval"
        return (left, right, "declared_interval"), None
    if isinstance(wavelength, (int, float)) and math.isfinite(wavelength):
        return (wavelength - 0.05, wavelength + 0.05, "descriptive_target_neighborhood_not_declared_interval"), None
    return None, "closed_interval_required"


def _shape_summary(shape, records, state_override=None, **extra):
    qualified = [record for record in records if record.get("observation_qualified")]
    non_detection = [
        record for record in records
        if record.get("status") == "noise_level"
        and record.get("geometry_status_before_noise") == "ok"
        and record.get("position_compatible")
    ]
    if qualified:
        state = f"{shape}_observation_available_for_review"
    elif records and len(non_detection) == len(records):
        state = f"{shape}_not_detected_above_threshold"
    elif any(record.get("status") == "position_mismatch_review" for record in records):
        state = f"{shape}_unresolved_position_mismatch"
    elif records:
        state = f"{shape}_unresolved_no_qualified_record"
    else:
        state = f"{shape}_unresolved_no_records"
    if state_override is not None:
        state = state_override
    return {
        "state": state,
        "records": records,
        "input_qa": _aggregate_input_qa([record.get("input_qa") for record in records]),
        "qualified_non_detection": bool(records and len(non_detection) == len(records)),
        "physical_absence_proven": False,
        "discrete_band_assignment_implied": False,
        "specialized_shape_evaluated": any(
            record.get("geometry_status_before_noise") not in {
                None, "insufficient_coverage", "insufficient_edge_or_plateau_coverage", "no_spectrum_coverage",
            }
            for record in records
        ),
        "mechanism_evaluated": False,
        "specialized_shape_or_mechanism_evaluated": False,
        "legacy_combined_field_note": "Shape may be evaluated while H/mechanism remains unevaluated.",
        **extra,
    }


def evaluate_fingerprint_endpoint_shoulder(feature, packet, curves, noise_multiplier=3.0):
    """Execute the adjudicated local-CR shoulder descriptor, not a peak test."""
    fingerprint = feature.get("spectral_fingerprint") or {}
    parts = fingerprint.get("parts") or []
    requested = packet["source_proposition"]["target"].get("wavelength")
    if not parts:
        return _shape_summary(
            "shoulder", [], state_override="shoulder_unresolved_no_recorded_fingerprint",
            window_basis="recorded_fingerprint_required",
        )
    records = []
    for part in parts:
        source_record = (feature.get("source") or {}).get("record")
        candidates = [
            (record, raw) for record, raw in curves.items()
            if not part.get("sensor") or raw.get("sensor") == part["sensor"]
        ]
        selected = None
        if source_record and any(record == source_record for record, _ in candidates):
            selected = next((record, raw) for record, raw in candidates if record == source_record)
        elif len(candidates) == 1:
            selected = candidates[0]
        base = {
            "record": source_record if selected is None else selected[0],
            "sensor": part.get("sensor"), "requested_center": requested,
            "fingerprint_part_sha256": part.get("sha256"),
        }
        if selected is None:
            records.append(dict(
                base, status="geometry_unresolved_ambiguous_record",
                geometry_status_before_noise="geometry_unresolved_ambiguous_record",
                position_compatible=False, observation_qualified=False,
            ))
            continue
        record, raw = selected
        x, y, input_qa = A.clean_with_qa(raw["x"], raw["y"])
        base.update({
            "record": record, "sensor": raw.get("sensor"),
            "measurement": raw.get("measurement"), "input_qa": input_qa,
        })
        left, right = part.get("left"), part.get("right")
        if isinstance(left, (int, float)) and isinstance(right, (int, float)) and left < right:
            segment = A.contiguous_segment(input_qa, left, right)
            if segment is None:
                availability = _interval_unavailability(input_qa, x, left, right)
                records.append(dict(
                    base, status=availability,
                    geometry_status_before_noise=availability,
                    position_compatible=False, observation_qualified=False,
                ))
                continue
            base["contiguous_segment"] = segment
            points = [(xv, yv) for xv, yv in zip(x, y) if segment["left"] <= xv <= segment["right"]]
            x = [point[0] for point in points]
            y = [point[1] for point in points]
        try:
            vector = fingerprint_shoulder_geometry(
                x, y, requested, part.get("left"), part.get("right"),
            )
        except (TypeError, ValueError) as exception:
            records.append(dict(
                base, status="geometry_unresolved", geometry_status_before_noise="geometry_unresolved",
                position_compatible=False, observation_qualified=False, error=str(exception),
            ))
            continue
        points = [
            (xv, yv) for xv, yv in zip(x, y)
            if vector["fingerprint_interval"][0] - 1e-12 <= xv <= vector["fingerprint_interval"][1] + 1e-12
        ]
        xs = [point[0] for point in points]
        ys = [point[1] for point in points]
        sigma = A.noise_sigma(y)
        median = sorted(ys)[len(ys) // 2] or 1.0
        prominence_floor = max(0.003, noise_multiplier * sigma / median)
        raw_floor = max(0.003 * abs(median), noise_multiplier * sigma)
        raw_candidates = A.local_extrema(
            xs, ys, "max", min_prominence=max(raw_floor, 1e-12), min_points=3,
        )
        if vector["cr_morphology_max_at_endpoint"]:
            geometry_status = "geometry_unresolved_CR_morphology_at_endpoint"
        else:
            geometry_status = "ok"
        status = (
            "noise_level"
            if geometry_status == "ok" and vector["cr_morphology_prominence"] < prominence_floor
            else geometry_status
        )
        records.append(dict(
            base, **vector,
            status=status, geometry_status_before_noise=geometry_status,
            position_compatible=not vector["cr_morphology_max_at_endpoint"],
            observation_qualified=status == "ok",
            raw_local_peak_candidates=[xs[index] for index, _ in raw_candidates],
            raw_local_peak_present=bool(raw_candidates),
            prominence_floor=prominence_floor, raw_noise_floor=raw_floor, noise_sigma=sigma,
            raw_CR_cross_check_required=False,
            raw_CR_cross_check_scope="not_applicable_no_raw_peak_required",
        ))
    return _shape_summary(
        "shoulder", records,
        window_basis="stored_fingerprint_endpoints",
        continuum_method="fingerprint_endpoint_linear_v1",
        noise_multiplier=noise_multiplier,
        legacy_peak_label_retained=True,
        independent_reflectance_peak_implied=False,
        secondary_absorption_center_implied=False,
        raw_peak_not_required=True,
        reflection_mechanism_state="not_independently_evaluated",
        mechanism_links_evaluated=False,
    )


def _truncation_relation_record_geometry(sample, relation, shoulder_record, curves, noise_multiplier):
    """Check same-record parent/masker structure without requiring parent overlap."""
    features = {current["uid"]: current for current in sample.get("features") or []}
    raw = curves.get(shoulder_record)
    if raw is None:
        return {"validated": False, "state": "shoulder_record_curve_missing", "records": []}
    try:
        x, y, input_qa = A.clean_with_qa(raw["x"], raw["y"])
    except (KeyError, TypeError, ValueError) as exception:
        return {"validated": False, "state": "shoulder_record_curve_invalid", "error": str(exception), "records": []}
    sigma = A.noise_sigma(y)
    median = abs(sorted(y)[len(y) // 2]) if y else 1.0
    floor = max(1e-12, 0.003 * median, noise_multiplier * sigma)
    shoulder_feature = next((current for current in sample.get("features") or [] if current.get("uid") == relation.get("shoulder_uid")), {})
    shoulder_parts = (shoulder_feature.get("spectral_fingerprint") or {}).get("parts") or []
    shoulder_intervals = [
        (part.get("left"), part.get("right")) for part in shoulder_parts
        if isinstance(part.get("left"), (int, float)) and isinstance(part.get("right"), (int, float))
    ]
    reviews = []
    for role, uid in (("parent", relation.get("parent_uid")), ("masker", relation.get("truncated_by_uid"))):
        related = features.get(uid) or {}
        source_record = (related.get("source") or {}).get("record")
        parts = (related.get("spectral_fingerprint") or {}).get("parts") or []
        role_review = {
            "role": role, "uid": uid, "source_record": source_record,
            "same_record": source_record == shoulder_record,
            "part_reviews": [], "structure_detected": False,
        }
        for part in parts:
            left, right = part.get("left"), part.get("right")
            if not isinstance(left, (int, float)) or not isinstance(right, (int, float)) or left >= right:
                role_review["part_reviews"].append({"interval": [left, right], "state": "invalid_fingerprint_interval"})
                continue
            segment = A.contiguous_segment(input_qa, left, right)
            if segment is None:
                availability = _interval_unavailability(input_qa, x, left, right)
                role_review["part_reviews"].append({
                    "interval": [left, right], "state": availability,
                    "diagnostic_availability": availability,
                    "structure_detected": False, "physical_absence_proven": False,
                })
                continue
            points = [
                (xv, yv) for xv, yv in zip(x, y)
                if left <= xv <= right
                and (role != "masker" or not any(sl <= xv <= sr for sl, sr in shoulder_intervals))
            ]
            ys = [point[1] for point in points]
            span = max(ys) - min(ys) if ys else None
            structure = len(points) >= 3 and span is not None and span >= floor
            role_review["part_reviews"].append({
                "interval": [left, right], "point_count": len(points),
                "shoulder_interval_excluded_from_structure_check": role == "masker",
                "raw_reflectance_span": span, "structure_floor": floor,
                "structure_detected": structure,
                "state": "same_record_structure_detected" if structure else "same_record_structure_unresolved",
                "physical_absence_proven": False,
            })
            role_review["structure_detected"] = role_review["structure_detected"] or structure
        role_review["validated"] = bool(
            role_review["same_record"] and role_review["structure_detected"]
        )
        reviews.append(role_review)
    masker = next(row for row in reviews if row["role"] == "masker")
    overlap_checks = []
    for masker_part in (features.get(masker["uid"], {}).get("spectral_fingerprint") or {}).get("parts") or []:
        for shoulder_part in shoulder_parts:
            ml, mr = masker_part.get("left"), masker_part.get("right")
            sl, sr = shoulder_part.get("left"), shoulder_part.get("right")
            if None in (ml, mr, sl, sr):
                continue
            overlap = min(mr, sr) - max(ml, sl)
            overlap_checks.append({"masker_interval": [ml, mr], "shoulder_interval": [sl, sr], "overlap_um": overlap})
    masker_overlap = any(row["overlap_um"] > 0 for row in overlap_checks)
    validated = all(row["validated"] for row in reviews) and masker_overlap
    return {
        "validated": validated,
        "state": "same_record_parent_masker_structure_and_masker_overlap_verified" if validated else "same_record_parent_masker_structure_or_masker_overlap_unresolved",
        "record": shoulder_record, "input_qa": input_qa,
        "records": reviews, "masker_shoulder_overlap_checks": overlap_checks,
        "masker_shoulder_overlap_required": True,
        "parent_shoulder_overlap_required": False,
        "parent_interval_note": "The retained parent fingerprint may describe the intact long-wavelength member; the truncated member need not lie inside that residual interval.",
        "structure_detection_is_not_phase_confirmation": True,
        "physical_absence_proven": False,
    }


def evaluate_fingerprint_truncated_shoulder(sample, feature, packet, curves, noise_multiplier=3.0):
    """Evaluate a truncation shoulder with explicit masker/parent relations."""
    relation = feature.get("truncation_relation")
    features = {current["uid"]: current for current in sample.get("features") or []}
    if not isinstance(relation, dict):
        return {
            "state": "truncated_shoulder_unresolved_relation_missing", "records": [],
            "mechanism_evaluated": False, "physical_absence_proven": False,
        }
    parent_uid = relation.get("parent_uid")
    masker_uid = relation.get("truncated_by_uid")
    valid = (
        relation.get("shoulder_uid") == feature.get("uid")
        and parent_uid in features and masker_uid in features
        and features[parent_uid].get("truncated_by_uid") == masker_uid
        and "doublet" in (features[parent_uid].get("modifiers") or [])
        and "doublet" in (features[masker_uid].get("modifiers") or [])
    )
    if not valid:
        return {
            "state": "truncated_shoulder_unresolved_relation_invalid", "records": [],
            "mechanism_evaluated": False, "physical_absence_proven": False,
            "relation": copy.deepcopy(relation),
        }
    result = evaluate_fingerprint_endpoint_shoulder(
        feature, packet, curves, noise_multiplier=noise_multiplier,
    )
    for record in result["records"]:
        relation_geometry = _truncation_relation_record_geometry(
            sample, relation, record.get("record"), curves, noise_multiplier,
        )
        record["local_shoulder_observation_qualified"] = bool(record.get("observation_qualified"))
        record["relation_record_geometry"] = relation_geometry
        record["truncation_relation_schema_validated"] = True
        record["truncation_relation_record_geometry_validated"] = relation_geometry["validated"]
        if record.get("observation_qualified") and not relation_geometry["validated"]:
            record["observation_qualified"] = False
            record["status"] = "geometry_unresolved_parent_or_masker_same_record_structure"
        if record.get("observation_qualified"):
            record["method"] = "truncated_doublet_CR_shoulder_morphology"
            record["geometry_model"] = "truncation_shoulder_v1"
            record["truncation_relation"] = copy.deepcopy(relation)
            record["independent_reflectance_peak_implied"] = False
            record["secondary_absorption_center_implied"] = False
            record["untruncated_member_physical_absence_proven"] = False
    if any(record.get("observation_qualified") for record in result["records"]):
        result["state"] = "truncated_shoulder_observation_available_for_review"
    elif result["records"]:
        result["state"] = "truncated_shoulder_unresolved_relation_record_geometry"
    relation_geometry_validated = any(
        record.get("truncation_relation_record_geometry_validated") for record in result["records"]
    )
    result.update({
        "truncation_relation_schema_validated": True,
        "truncation_relation_validated": relation_geometry_validated,
        "parent_uid": parent_uid, "truncated_by_uid": masker_uid,
        "parent_and_masker_are_not_components_of_shoulder": True,
        "independent_reflectance_peak_implied": False,
        "secondary_absorption_center_implied": False,
        "physical_absence_proven": False,
        "mechanism_evaluated": False,
        "mechanism_links_evaluated": False,
    })
    return result


def evaluate_fingerprint_endpoint_peak(feature, packet, curves, noise_multiplier=3.0, center_tolerance=0.03):
    """Evaluate the card-declared endpoint-linear CR peak morphology.

    The highest CR point on the straight raw-reflectance continuum between the
    stored fingerprint endpoints defines the reflectance-peak center.  This is
    a distinct opt-in protocol; it is not applied to shoulder carriers merely
    because their legacy feature_type is ``peak``.
    """
    fingerprint = feature.get("spectral_fingerprint") or {}
    parts = fingerprint.get("parts") or []
    target = packet["source_proposition"]["target"]
    requested = target.get("wavelength")
    if not parts:
        return _shape_summary(
            "peak", [], state_override="peak_unresolved_no_recorded_fingerprint",
            window_basis="recorded_fingerprint_required", mechanism_evaluated=False,
        )
    records = []
    for part in parts:
        source = feature.get("source") or {}
        source_record = source.get("record")
        candidates = []
        for record, raw in curves.items():
            if part.get("sensor") and raw.get("sensor") != part["sensor"]:
                continue
            candidates.append((record, raw))
        selected = None
        if source_record and any(record == source_record for record, _ in candidates):
            selected = next((record, raw) for record, raw in candidates if record == source_record)
        elif not source_record and len(candidates) == 1:
            selected = candidates[0]
        base = {
            "record": source_record if selected is None else selected[0],
            "sensor": part.get("sensor"), "requested_center": requested,
            "fingerprint_part_sha256": part.get("sha256"),
        }
        if selected is None:
            records.append(dict(
                base, status="geometry_unresolved_ambiguous_record",
                geometry_status_before_noise="geometry_unresolved_ambiguous_record",
                position_compatible=False, observation_qualified=False,
            ))
            continue
        record, raw = selected
        x, y, input_qa = A.clean_with_qa(raw["x"], raw["y"])
        base["input_qa"] = input_qa
        base["record"] = record
        base["sensor"] = raw.get("sensor")
        base["measurement"] = raw.get("measurement")
        left, right = part.get("left"), part.get("right")
        if isinstance(left, (int, float)) and isinstance(right, (int, float)) and left < right:
            segment = A.contiguous_segment(input_qa, left, right)
            if segment is None:
                availability = _interval_unavailability(input_qa, x, left, right)
                records.append(dict(
                    base, status=availability, diagnostic_availability=availability,
                    geometry_status_before_noise=availability,
                    position_compatible=False, observation_qualified=False,
                    endpoints=[left, right], continuum_method="fingerprint_endpoint_linear_v1",
                ))
                continue
            base["contiguous_segment"] = segment
            points = [(xv, yv) for xv, yv in zip(x, y) if segment["left"] <= xv <= segment["right"]]
            x = [point[0] for point in points]
            y = [point[1] for point in points]
        try:
            vector = peak_geometry_endpoint_cr(x, y, requested, left, right)
        except (TypeError, ValueError) as exception:
            records.append(dict(
                base, status="geometry_unresolved", geometry_status_before_noise="geometry_unresolved",
                position_compatible=False, observation_qualified=False, error=str(exception),
                endpoints=[left, right], continuum_method="fingerprint_endpoint_linear_v1",
            ))
            continue
        points = [
            (xv, yv) for xv, yv in zip(x, y)
            if vector["full_left"] - 1e-12 <= xv <= vector["full_right"] + 1e-12
        ]
        xs = [point[0] for point in points]
        ys = [point[1] for point in points]
        sigma = A.noise_sigma(y)
        median = sorted(ys)[len(ys) // 2] or 1.0
        prominence_floor = max(0.003, noise_multiplier * sigma / median)
        raw_floor = max(0.003 * abs(median), noise_multiplier * sigma)
        raw_candidates = A.local_extrema(
            xs, ys, "max", min_prominence=max(raw_floor, 1e-12), min_points=3,
        )
        raw_cr_consistent = any(
            abs(xs[index] - vector["peak_pos"]) <= center_tolerance for index, _ in raw_candidates
        )
        target_compatible = requested is None or abs(vector["peak_pos"] - requested) <= center_tolerance
        if not raw_candidates:
            geometry_status = "geometry_unresolved_no_raw_peak"
        elif vector["cr_at_endpoint"]:
            geometry_status = "geometry_unresolved_CR_peak_at_endpoint"
        elif not raw_cr_consistent:
            geometry_status = "geometry_unresolved_raw_CR_peak_disagreement"
        elif not target_compatible:
            geometry_status = "position_mismatch_review"
        else:
            geometry_status = "ok"
        status = (
            "noise_level"
            if geometry_status == "ok" and vector["prominence"] < prominence_floor
            else geometry_status
        )
        nearest_raw = min(
            raw_candidates, key=lambda item: abs(xs[item[0]] - vector["peak_pos"])
        ) if raw_candidates else None
        records.append(dict(
            base, **vector,
            status=status,
            geometry_status_before_noise=geometry_status,
            position_compatible=not vector["cr_at_endpoint"] and raw_cr_consistent and target_compatible,
            observation_qualified=status == "ok",
            point_count=len(points),
            raw_peak_candidates=[xs[index] for index, _ in raw_candidates],
            raw_prominence=nearest_raw[1] if nearest_raw else None,
            prominence_floor=prominence_floor,
            raw_noise_floor=raw_floor,
            noise_sigma=sigma,
            raw_CR_position_consistent=raw_cr_consistent,
            endpoints=[vector["full_left"], vector["full_right"]],
            fingerprint_interval=[left, right],
        ))
    return _shape_summary(
        "peak", records,
        window_basis="stored_fingerprint_endpoints",
        continuum_method="fingerprint_endpoint_linear_v1",
        noise_multiplier=noise_multiplier,
        center_tolerance_um=center_tolerance,
        raw_CR_cross_check_required=True,
        peak_center_rule="argmax_CR_on_straight_line_between_raw_fingerprint_endpoints",
        absorption_center_implied=False,
        saturation_caused_reflectance_peak_evaluated=False,
        reflection_mechanism_state="not_independently_evaluated",
        mechanism_links_evaluated=False,
    )


def evaluate_peak(packet, curves, noise_multiplier=3.0, center_tolerance=0.02):
    """Evaluate raw/CR reflectance peaks without inferring their mechanism."""
    target = packet["source_proposition"]["target"]
    interval, error = _closed_interval(target)
    if error:
        return _shape_summary("peak", [], state_override=f"peak_unresolved_{error}", window_basis=error, interval_error=error)
    left, right, basis = interval
    requested = target.get("wavelength")
    records = []
    declared_interval = basis == "declared_interval"
    for record, raw in sorted(curves.items()):
        base = {"record": record, "sensor": raw["sensor"], "measurement": raw.get("measurement"), "requested_center": requested}
        x, y, input_qa = A.clean_with_qa(raw["x"], raw["y"])
        base["input_qa"] = input_qa
        segment = A.contiguous_segment(input_qa, left, right) if declared_interval and x else None
        if declared_interval and segment is None:
            availability = _interval_unavailability(input_qa, x, left, right)
            records.append(dict(
                base, status=availability, diagnostic_availability=availability,
                geometry_status_before_noise=availability,
                position_compatible=False, observation_qualified=False,
            ))
            continue
        points = [(a, b) for a, b in zip(x, y) if left <= a <= right]
        used_segments = [
            candidate for candidate in input_qa.get("contiguous_segments") or []
            if any(candidate["left"] <= a <= candidate["right"] for a, _ in points)
        ]
        if len(used_segments) > 1:
            records.append(dict(
                base, status="not_testable_channel_gap", diagnostic_availability="not_testable_channel_gap",
                geometry_status_before_noise="not_testable_channel_gap",
                position_compatible=False, observation_qualified=False,
                contiguous_segments_intersected=len(used_segments),
            ))
            continue
        if segment or used_segments:
            base["contiguous_segment"] = dict(segment or used_segments[0])
        if len(points) < 5:
            records.append(dict(
                base, status="insufficient_coverage", geometry_status_before_noise="insufficient_coverage",
                position_compatible=False, observation_qualified=False, point_count=len(points),
            ))
            continue
        xs = [point[0] for point in points]
        ys = [point[1] for point in points]
        sigma = A.noise_sigma(y)
        median = sorted(ys)[len(ys) // 2] or 1.0
        prominence_floor = max(0.003, noise_multiplier * sigma / median)
        raw_floor = max(0.003 * abs(median), noise_multiplier * sigma)
        raw_candidates = A.local_extrema(
            xs, ys, "max", min_prominence=max(raw_floor, 1e-12), min_points=3,
        )
        continuum = A.lower_continuum(xs, ys)
        if any(not math.isfinite(value) or value <= 1e-12 for value in continuum):
            records.append(dict(
                base, status="geometry_unresolved_nonpositive_continuum",
                geometry_status_before_noise="geometry_unresolved_nonpositive_continuum",
                position_compatible=False, observation_qualified=False,
                continuum_method="lower_hull_v1",
            ))
            continue
        crs = [value / continuum[index] for index, value in enumerate(ys)]
        peak_index = max(range(len(crs)), key=lambda index: crs[index])
        peak_pos = xs[peak_index]
        prominence = crs[peak_index] - 1.0
        cr_at_endpoint = peak_index in (0, len(crs) - 1)
        raw_cr_consistent = any(abs(xs[index] - peak_pos) <= center_tolerance for index, _ in raw_candidates)
        target_compatible = requested is None or abs(peak_pos - requested) <= center_tolerance
        position_compatible = not cr_at_endpoint and raw_cr_consistent and target_compatible
        if not raw_candidates:
            geometry_status = "geometry_unresolved_no_raw_peak"
        elif cr_at_endpoint:
            geometry_status = "geometry_unresolved_CR_peak_at_endpoint"
        elif not raw_cr_consistent:
            geometry_status = "geometry_unresolved_raw_CR_peak_disagreement"
        elif not target_compatible:
            geometry_status = "position_mismatch_review"
        else:
            geometry_status = "ok"
        status = "noise_level" if geometry_status == "ok" and prominence < prominence_floor else geometry_status
        nearest_raw = min(raw_candidates, key=lambda item: abs(xs[item[0]] - peak_pos)) if raw_candidates else None
        records.append(dict(
            base,
            status=status,
            geometry_status_before_noise=geometry_status,
            position_compatible=position_compatible,
            observation_qualified=status == "ok",
            point_count=len(points),
            peak_pos=peak_pos,
            raw_peak_pos=xs[nearest_raw[0]] if nearest_raw else None,
            raw_peak_candidates=[xs[index] for index, _ in raw_candidates],
            prominence=prominence,
            raw_prominence=nearest_raw[1] if nearest_raw else None,
            prominence_floor=prominence_floor,
            raw_noise_floor=raw_floor,
            noise_sigma=sigma,
            raw_CR_position_consistent=raw_cr_consistent,
            cr_at_endpoint=cr_at_endpoint,
            continuum_method="lower_hull_v1",
            prominence_definition="max(reflectance/lower_hull_continuum)-1",
            endpoints=[xs[0], xs[-1]],
        ))
    return _shape_summary(
        "peak", records,
        window_basis=basis,
        continuum_method="lower_hull_v1",
        noise_multiplier=noise_multiplier,
        center_tolerance_um=center_tolerance,
        raw_CR_cross_check_required=True,
        saturation_caused_reflectance_peak_evaluated=False,
        reflection_mechanism_state="not_independently_evaluated",
    )


def evaluate_edge(packet, curves, noise_multiplier=3.0, center_tolerance=0.02):
    """Evaluate an edge by outside plateaus, delta and maximum slope."""
    target = packet["source_proposition"]["target"]
    interval, error = _closed_interval(target)
    if error:
        return _shape_summary("edge", [], state_override=f"edge_unresolved_{error}", window_basis=error, interval_error=error)
    left, right, basis = interval
    requested = target.get("wavelength")
    records = []
    declared_interval = basis == "declared_interval"
    for record, raw in sorted(curves.items()):
        center = requested if isinstance(requested, (int, float)) else (left + right) / 2.0
        base = {"record": record, "sensor": raw["sensor"], "measurement": raw.get("measurement"), "requested_center": requested}
        x, y, input_qa = A.clean_with_qa(raw["x"], raw["y"])
        base["input_qa"] = input_qa
        segment = A.contiguous_segment(input_qa, left, right) if declared_interval and x else None
        if declared_interval and segment is None:
            availability = _interval_unavailability(input_qa, x, left, right)
            records.append(dict(
                base, status=availability, diagnostic_availability=availability,
                geometry_status_before_noise=availability,
                position_compatible=False, observation_qualified=False,
            ))
            continue
        preliminary = [(a, b) for a, b in zip(x, y) if left <= a <= right]
        used_segments = [
            candidate for candidate in input_qa.get("contiguous_segments") or []
            if any(candidate["left"] <= a <= candidate["right"] for a, _ in preliminary)
        ]
        if len(used_segments) > 1:
            records.append(dict(
                base, status="not_testable_channel_gap", diagnostic_availability="not_testable_channel_gap",
                geometry_status_before_noise="not_testable_channel_gap",
                position_compatible=False, observation_qualified=False,
                contiguous_segments_intersected=len(used_segments),
            ))
            continue
        selected_segment = segment or (used_segments[0] if used_segments else None)
        if selected_segment:
            base["contiguous_segment"] = dict(selected_segment)
            segment_points = [(xv, yv) for xv, yv in zip(x, y) if selected_segment["left"] <= xv <= selected_segment["right"]]
            x = [point[0] for point in segment_points]
            y = [point[1] for point in segment_points]
        inside = [(a, b) for a, b in zip(x, y) if left <= a <= right]
        outside_plateaus = any(a < left for a in x) and any(a > right for a in x)
        if len(inside) < 5 or not outside_plateaus:
            records.append(dict(
                base, status="insufficient_edge_or_plateau_coverage",
                geometry_status_before_noise="insufficient_edge_or_plateau_coverage",
                position_compatible=False, observation_qualified=False,
                point_count=len(inside), outside_plateaus_available=outside_plateaus,
            ))
            continue
        try:
            geometry = edge_transition_geometry(x, y, center, left, right)
        except ValueError as exception:
            records.append(dict(
                base, status="geometry_unresolved", geometry_status_before_noise="geometry_unresolved",
                position_compatible=False, observation_qualified=False, error=str(exception),
            ))
            continue
        sigma = A.noise_sigma(y)
        local_y = [point[1] for point in inside]
        median = sorted(local_y)[len(local_y) // 2] or 1.0
        delta_floor = max(0.003 * abs(median), noise_multiplier * sigma)
        center_inside = geometry["edge_start"] < center < geometry["edge_end"]
        target_compatible = requested is None or abs(geometry["max_slope_wavelength"] - requested) <= center_tolerance
        direction_consistent = geometry.get("platform_direction_consistent_with_dominant_slope", True)
        position_compatible = center_inside and target_compatible and direction_consistent
        if not direction_consistent:
            geometry_status = "geometry_unresolved_direction_competing_extreme"
        elif not center_inside:
            geometry_status = "geometry_unresolved_center_outside_interval"
        elif not target_compatible:
            geometry_status = "position_mismatch_review"
        else:
            geometry_status = "ok"
        status = "noise_level" if geometry_status == "ok" and geometry["amplitude"] < delta_floor else geometry_status
        records.append(dict(
            base,
            status=status,
            geometry_status_before_noise=geometry_status,
            position_compatible=position_compatible,
            observation_qualified=status == "ok",
            geometry=geometry,
            delta_reflectance=geometry["delta"],
            max_slope_wavelength=geometry["max_slope_wavelength"],
            observed_direction=geometry["direction"],
            delta_noise_floor=delta_floor,
            noise_sigma=sigma,
            outside_plateaus_available=True,
            point_count=len(inside),
        ))
    directions = sorted({
        record["observed_direction"] for record in records
        if record.get("observation_qualified") and record.get("observed_direction")
    })
    result = _shape_summary(
        "edge", records,
        window_basis=basis,
        transition_definition="outside_plateau_medians_and_maximum_absolute_slope",
        side_window_um=0.05,
        noise_multiplier=noise_multiplier,
        center_tolerance_um=center_tolerance,
        observed_directions=directions,
        cross_record_direction_agreement="mixed" if len(directions) > 1 else "consistent" if directions else "unresolved",
    )
    if len(directions) > 1:
        result["state"] = "edge_mixed_direction_requires_review"
    return result


def evaluate_region(packet, curves, noise_multiplier=3.0):
    """Compute trend and non-monotonic structure without forcing a band."""
    target = packet["source_proposition"]["target"]
    value_kind = target.get("value_kind")
    interval = target.get("interval")
    wavelength = target.get("wavelength")
    if isinstance(interval, list) and len(interval) == 2:
        try:
            left, right = map(float, interval)
        except (TypeError, ValueError):
            return _shape_summary("region", [], state_override="region_unresolved_invalid_interval", window_basis="invalid_interval")
        if not math.isfinite(left) or not math.isfinite(right) or left >= right:
            return _shape_summary("region", [], state_override="region_unresolved_invalid_interval", window_basis="invalid_interval")
        basis = "declared_interval"
    elif value_kind in ("range_lower_bounded", "range_upper_bounded"):
        if not isinstance(wavelength, (int, float)) or isinstance(wavelength, bool) or not math.isfinite(wavelength):
            return _shape_summary(
                "region", [], state_override="region_unresolved_target_missing",
                window_basis="missing_bound_wavelength", interval_error="bound_wavelength_missing",
                noise_multiplier=noise_multiplier,
            )
        if value_kind == "range_lower_bounded":
            left, right = float(wavelength), math.inf
            basis = "open_lower_bound"
        else:
            left, right = -math.inf, float(wavelength)
            basis = "open_upper_bound"
    elif value_kind == "qualitative_region":
        return {
            "state": "region_unresolved_qualitative_bounds",
            "records": [],
            "specialized_shape_evaluated": False,
            "mechanism_evaluated": False,
            "specialized_shape_or_mechanism_evaluated": False,
        }
    elif isinstance(wavelength, (int, float)) and not isinstance(wavelength, bool) and math.isfinite(wavelength):
        left, right = wavelength - 0.05, wavelength + 0.05
        basis = "descriptive_target_neighborhood_not_declared_interval"
    else:
        return {
            "state": "region_unresolved_target_missing", "records": [],
            "specialized_shape_evaluated": False, "mechanism_evaluated": False,
            "specialized_shape_or_mechanism_evaluated": False,
        }
    records = []
    finite_interval = basis == "declared_interval"
    for record, raw in sorted(curves.items()):
        x, y, input_qa = A.clean_with_qa(raw["x"], raw["y"])
        base = {
            "record": record, "sensor": raw["sensor"], "measurement": raw.get("measurement"),
            "input_qa": input_qa, "contiguous_segment": None,
        }
        segment = A.contiguous_segment(input_qa, left, right) if finite_interval and x else None
        if finite_interval and segment is None:
            availability = _interval_unavailability(input_qa, x, left, right)
            records.append(dict(
                base, statistics=None, observation_qualified=False,
                state=availability, diagnostic_availability=availability,
            ))
            continue
        points = [(a, b) for a, b in zip(x, y) if left <= a <= right]
        used_segments = [
            candidate for candidate in input_qa.get("contiguous_segments") or []
            if any(candidate["left"] <= a <= candidate["right"] for a, _ in points)
        ]
        if finite_interval:
            base["contiguous_segment"] = segment
        elif len(used_segments) == 1:
            base["contiguous_segment"] = dict(used_segments[0])
        stats = _linear_stats(points, sigma=A.noise_sigma(y), noise_multiplier=noise_multiplier)
        crosses_segments = not finite_interval and len(used_segments) > 1
        records.append(dict(
            base, statistics=stats,
            observation_qualified=bool(stats) and not crosses_segments,
            state="region_cross_segment_trend_unresolved" if crosses_segments else "region_statistics_available" if stats else "region_insufficient_coverage",
            diagnostic_availability="not_testable_channel_gap" if crosses_segments else "applicable",
            contiguous_segments_intersected=len(used_segments),
            cross_segment_statistics_retained_for_diagnosis=crosses_segments,
        ))
    available = any(record["statistics"] and record.get("observation_qualified") for record in records)
    directions = sorted({
        record["statistics"]["observed_direction"]
        for record in records if record.get("observation_qualified") and record["statistics"] and record["statistics"]["linear_slope"] not in (None, 0)
    })
    mixed_direction = len(directions) > 1
    if not available:
        state = "region_unresolved_no_usable_coverage"
    elif mixed_direction:
        state = "region_mixed_direction_requires_review"
    else:
        state = "region_observation_available_for_review"
    feature_type = packet["source_proposition"].get("feature_type")
    compatibility = "not_applicable"
    if feature_type in {"upturn", "downturn"}:
        expected = "rising" if feature_type == "upturn" else "falling"
        observed = set(directions)
        compatibility = "mixed" if mixed_direction else "compatible" if observed == {expected} else "not_detected" if not observed else "contradicted"
    elif feature_type == "flat_region":
        flat = [bool(record.get("observation_qualified") and record["statistics"] and record["statistics"]["flat_region_candidate"]) for record in records]
        compatibility = "compatible" if flat and all(flat) else "mixed" if any(flat) else "not_detected"
    elif feature_type == "saturation":
        compatibility = "shape_observation_only_physical_saturation_not_evaluated"
    if feature_type in {"upturn", "downturn", "flat_region"}:
        for record in records:
            stats = record.get("statistics")
            if not stats:
                continue
            geometry_qualified = bool(record.get("observation_qualified"))
            if feature_type in {"upturn", "downturn"}:
                expected = "rising" if feature_type == "upturn" else "falling"
                semantic_compatible = stats.get("observed_direction") == expected
            else:
                semantic_compatible = bool(stats.get("flat_region_candidate"))
            record["geometry_observation_qualified"] = geometry_qualified
            record["trend_compatible"] = semantic_compatible
            if geometry_qualified and not semantic_compatible:
                record["observation_qualified"] = False
        if compatibility == "contradicted":
            state = "region_trend_semantic_mismatch"
        elif compatibility == "not_detected":
            state = "region_flat_structure_not_detected" if feature_type == "flat_region" else "region_trend_not_detected"
        elif compatibility == "mixed":
            state = "region_mixed_direction_requires_review"
    return {
        "state": state,
        "window_basis": basis,
        "contiguous_interval_enforced": True,
        "records": records,
        "observed_directions": directions,
        "cross_record_direction_agreement": "mixed" if mixed_direction else "consistent" if available else "unresolved",
        "nonmonotonic_records": [
            record["record"] for record in records
            if record.get("observation_qualified") and record["statistics"] and record["statistics"]["nonmonotonic_structure_detected"]
        ],
        "trend_semantic_compatibility": compatibility,
        "noise_multiplier": noise_multiplier,
        "input_qa": _aggregate_input_qa([record["input_qa"] for record in records]),
        "discrete_band_assignment_implied": False,
        "specialized_shape_evaluated": available,
        "mechanism_evaluated": False,
        "specialized_shape_or_mechanism_evaluated": False,
        "physical_saturation_proven": False,
    }


def _review_saved_region(feature, packet, curves, evaluation, noise_multiplier):
    """Review a measured subinterval without substituting it for the stated extent."""
    bounds = packet["source_proposition"]["target"].get("interval")
    record = (feature.get("source") or {}).get("record")
    fingerprint = feature.get("spectral_fingerprint") or {}
    parts = fingerprint.get("parts") or []
    vector = feature.get("vector") or {}
    if (not record or record not in curves or not isinstance(bounds, list) or len(bounds) != 2
            or fingerprint.get("status") != "recorded" or len(parts) != 1
            or not any(r.get("record") == record and r.get("observation_qualified") is False
                       for r in evaluation.get("records", []))):
        return
    part = parts[0]
    left, right = part.get("left"), part.get("right")
    if (not all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)
                for x in (left, right, *bounds))
            or not bounds[0] <= left < right <= bounds[1] or [left, right] == bounds
            or (vector.get("start"), vector.get("end")) != (left, right)
            or part.get("sensor") != curves[record].get("sensor")):
        return
    target = dict(packet["source_proposition"]["target"], interval=[left, right])
    local = {"source_proposition": dict(packet["source_proposition"], target=target)}
    review = evaluate_region(local, {record: curves[record]}, noise_multiplier)
    evaluation["saved_interval_review"] = dict(
        review, window_basis="saved_fingerprint_subinterval", declared_interval=bounds,
        measured_interval=[left, right], satisfies_full_extent=False, mechanism_proven=False,
    )


def evaluate_feature(sample, feature, repository, noise_multiplier=3.0, center_tolerance=0.02, measurement_metadata=None, execution_override=None, adjudication_context=None, presence_negative_model="legacy_ok_only_v1", raw_edge_policy="r3_recorded_not_fatal"):
    if presence_negative_model not in PRESENCE_NEGATIVE_MODELS:
        raise ValueError(f"unsupported presence_negative_model: {presence_negative_model}")
    if raw_edge_policy not in RAW_EDGE_POLICIES:
        raise ValueError(f"unsupported raw_edge_policy: {raw_edge_policy}")
    packet = SS.build_packet(sample, feature, adjudication_context=adjudication_context)
    kind = packet["source_proposition"]["type"]
    polarity = packet["source_proposition"]["polarity"]
    execution = ER.execution_scope(sample, feature, packet)
    if execution_override is not None:
        if execution_override != FM.EXECUTION_TYPE:
            raise ValueError(f"unsupported execution override: {execution_override}")
        execution = dict(execution, execution_type=execution_override, routing_rule_id="external_execution_override")
    execution_kind = execution["execution_type"]
    status = feature.get("status")
    effective_metadata = measurement_metadata or feature.get("measurement_metadata") or sample.get("measurement_metadata") or {}
    target_wavelength = (packet["source_proposition"].get("target") or {}).get("wavelength")
    observing_availability = PG.observing_condition(target_wavelength, effective_metadata)
    mir_availability = PG.restrahlen_scope(target_wavelength, feature.get("feature_type"), effective_metadata)
    mask_application = None
    resolved = {}
    curves = {}
    if status == "excluded_sample":
        evaluation = {"state": "excluded_from_observation", "records": []}
        method = "status_passthrough_v1"
        card = None
    elif status == "no_spectrum_coverage" and getattr(repository, "source_basis", None) != OfficialRecordRepository.source_basis:
        evaluation = {"state": "not_evaluable_no_spectrum_coverage", "records": []}
        method = "status_passthrough_v1"
        card = None
    else:
        resolved = repository.curves(sample["entry"])
        card = resolved["card"]
        curves = resolved["curves"]
        if (
            observing_availability.get("status") == "satisfied"
            and effective_metadata.get("acquisition_context") in PG.EARTH_REMOTE
        ):
            curves, mask_application = PG.apply_atmospheric_mask(curves, effective_metadata)
        if execution_kind == "band_observation" and polarity == "absent":
            method = "anchored_CR_half_depth_v1"
            evaluation = evaluate_absence(packet, curves, noise_multiplier, center_tolerance)
        elif execution_kind == FM.EXECUTION_TYPE and polarity == "absent":
            method = "absence_scope_passthrough_v1"
            evaluation = {
                "state": "absence_unresolved_non_band_typed_evaluator_required",
                "records": [],
                "physical_absence_proven": False,
                "typed_shape_evaluator_required": execution_kind,
            }
        elif polarity == "absent" and kind != "band_observation":
            method = "absence_scope_passthrough_v1"
            evaluation = {
                "state": "absence_unresolved_non_band_typed_evaluator_required",
                "records": [],
                "physical_absence_proven": False,
                "typed_shape_evaluator_required": execution_kind,
            }
        elif execution_kind == SBR.EXECUTION_TYPE:
            method = SBR.PROFILE
            evaluation = SBR.evaluate_feature(sample, feature, curves)
        elif execution_kind == "band_observation":
            method = "anchored_CR_half_depth_v1"
            evaluation = evaluate_presence(
                packet, curves, noise_multiplier, center_tolerance,
                decouple_negative=(presence_negative_model == "decoupled_geometry_and_position_v1"),
                raw_edge_policy=raw_edge_policy,
            )
        elif execution_kind == FM.EXECUTION_TYPE:
            method = "stored_fingerprint_CR_resampled_fit_v1"
            evaluation = FM.evaluate_feature(
                sample, feature, repository,
                fwhm_um=effective_metadata.get("fwhm_um"),
                constraints=effective_metadata.get("fingerprint_constraints"),
                curves=curves,
            )
        elif kind == "band_depth_ratio":
            method = "same_record_anchored_CR_ratio_v1"
            evaluation = evaluate_ratio(packet, curves, noise_multiplier, center_tolerance)
        elif execution_kind == CO.EXECUTION_TYPE:
            method = "parent_relative_anchored_shoulder_v1"
            evaluation = CO.evaluate_shoulder_significance(
                packet, curves, noise_multiplier=noise_multiplier, center_tolerance=center_tolerance,
            )
        elif execution_kind == JD.EXECUTION_TYPE:
            method = JD.EVALUATION_METHOD
            evaluation = JD.evaluate_shoulder(
                packet, curves, noise_multiplier=noise_multiplier, center_tolerance=center_tolerance,
            )
        elif execution_kind == IFR.EXECUTION_TYPE:
            method = IFR.EVALUATION_METHOD
            evaluation = IFR.evaluate_shoulder(
                sample, repository, noise_multiplier=noise_multiplier, center_tolerance=center_tolerance,
                curves=curves,
            )
        elif execution_kind == "fingerprint_truncated_CR_shoulder":
            method = "fingerprint_truncated_CR_shoulder_morphology_v1"
            evaluation = evaluate_fingerprint_truncated_shoulder(
                sample, feature, packet, curves, noise_multiplier=noise_multiplier,
            )
        elif execution_kind == "fingerprint_endpoint_linear_CR_shoulder":
            method = "fingerprint_endpoint_linear_CR_shoulder_morphology_v1"
            evaluation = evaluate_fingerprint_endpoint_shoulder(
                feature, packet, curves, noise_multiplier=noise_multiplier,
            )
        elif execution_kind == "fingerprint_endpoint_linear_CR_peak":
            method = "fingerprint_endpoint_linear_CR_peak_v1"
            evaluation = evaluate_fingerprint_endpoint_peak(
                feature, packet, curves,
                noise_multiplier=noise_multiplier, center_tolerance=center_tolerance,
            )
        elif execution_kind == "peak_observation":
            method = "raw_lower_hull_CR_peak_v2"
            evaluation = evaluate_peak(packet, curves, noise_multiplier, center_tolerance)
        elif execution_kind == "edge_observation":
            method = "outside_plateau_edge_transition_v2"
            evaluation = evaluate_edge(packet, curves, noise_multiplier, center_tolerance)
        elif execution_kind in {"region_observation", "trend_observation"}:
            method = "region_trend_structure_v2"
            evaluation = evaluate_region(packet, curves, noise_multiplier)
            _review_saved_region(feature, packet, curves, evaluation, noise_multiplier)
        else:
            method = "typed_evaluator_unavailable_v1"
            evaluation = {"state": "evaluator_unavailable_for_type", "records": []}
    if status == "no_spectrum_coverage" and getattr(repository, "source_basis", None) == OfficialRecordRepository.source_basis:
        evaluation["card_no_spectrum_coverage_rechecked_on_official_record"] = True
        evaluation["card_scientific_status_modified"] = False
        declared_record = (feature.get("source") or {}).get("record")
        if declared_record:
            records = evaluation.get("records") or []
            source_records = [row for row in records if row.get("record") == declared_record]
            other_records = [row for row in records if row.get("record") != declared_record]
            qualified = lambda row: row.get("status") == "ok" or bool(row.get("observation_qualified"))
            source_qualified = any(qualified(row) for row in source_records)
            other_qualified = any(qualified(row) for row in other_records)
            evaluation["declared_source_record"] = declared_record
            evaluation["declared_source_record_qualified"] = source_qualified
            evaluation["other_record_qualified_observations_retained"] = other_qualified
            if not source_qualified and other_qualified:
                evaluation["state"] = "unresolved_declared_source_record_no_qualified_observation"
                evaluation["state_reason"] = "other_record_observation_cannot_replace_declared_source_record_coverage"
                evaluation["physical_absence_proven"] = False
    clark_context = CR.evaluate_clark_context(
        sample, feature, packet, curves=curves, evaluation=evaluation,
        noise_multiplier=noise_multiplier, center_tolerance=center_tolerance,
        measurement_metadata=effective_metadata, execution_kind=execution_kind,
    )
    hunt_registry = HR.load_registry()
    hunt_rules = HR.triggered_rules(packet, hunt_registry)
    hunt_declared_record = (feature.get("source") or {}).get("record")
    if hunt_declared_record and hunt_declared_record in curves:
        hunt_curves = {hunt_declared_record: curves[hunt_declared_record]}
    elif hunt_declared_record:
        hunt_curves = {}
    else:
        hunt_curves = curves
    hunt_observations = _hunt_observations(
        packet, hunt_curves, clark_context, hunt_registry, noise_multiplier, center_tolerance,
        rules=hunt_rules,
    )
    hunt_context = HR.evaluate_hunt_context(
        sample, feature, packet, hunt_observations, registry=hunt_registry,
        rules=hunt_rules, not_applicable_rules=HR.water_guard_not_applicable(clark_context),
        measurement_metadata=effective_metadata, polarity=polarity, feature_status=status,
        declared_record=hunt_declared_record,
    )
    # Ratio-only guard fields belong only to an executed ratio evaluation, never
    # to absent-polarity passthroughs (D7) or non-ratio execution overrides.
    if kind == "band_depth_ratio" and polarity != "absent" and method == "same_record_anchored_CR_ratio_v1":
        ratio_guard = next((guard for guard in clark_context["guards"] if guard["rule_id"] == "ratio_artifact_control"), None)
        if ratio_guard is not None:
            evaluation["ratio_guard_state"] = ratio_guard["state"]
            if ratio_guard["status"] == "violated":
                evaluation["continuum_overlap_guard_violated"] = bool(ratio_guard["overlap_records"])
                evaluation["ratio_range_accepted"] = False
                if evaluation.get("ratio_range") is not None:
                    evaluation["state"] = "ratio_unresolved_" + ratio_guard["state"]
                    evaluation["ratio_observations_retained_for_diagnosis"] = True
            elif ratio_guard["status"] == "evidence_missing":
                evaluation["ratio_range_accepted"] = False
                if evaluation.get("ratio_range") is not None:
                    evaluation["state"] = "ratio_unresolved_" + ratio_guard["state"]
                    evaluation["ratio_observations_retained_for_diagnosis"] = True
            else:
                evaluation["ratio_range_accepted"] = ratio_guard["status"] == "satisfied" and evaluation.get("ratio_range") is not None
    availability_code = observing_availability.get("diagnostic_availability", "")
    scoring_states = {
        "support_on_qualified_record", "weak_support_on_qualified_record",
        "region_observation_available_for_review", "peak_observation_available_for_review",
        "shoulder_observation_available_for_review", "truncated_shoulder_observation_available_for_review",
        "edge_observation_available_for_review", "series_observation_available_for_review",
        "ratio_observation_available_for_review", "absence_contradicted_by_detected_band",
        "slope_break_superposition_observation_available_for_review",
        "shoulder_detected_candidate", "shoulder_detected_candidate_requires_review",
        "shoulder_CR_structure_present_raw_endpoint_limited", "shoulder_not_significant_below_threshold",
        "fingerprint_present_on_qualified_record",
        "not_observed_on_qualified_record", "absence_not_detected_above_threshold",
        "peak_not_detected_above_threshold", "edge_not_detected_above_threshold",
    }
    if observing_availability.get("status") == "evidence_missing" and availability_code.startswith("not_testable_"):
        evaluation.setdefault("diagnostic_availability", availability_code)
        evaluation["availability_review_required"] = True
    if (
        observing_availability.get("status") == "evidence_missing"
        and availability_code.startswith("not_testable_")
        and evaluation.get("state") in scoring_states
    ):
        evaluation["pre_availability_state"] = evaluation["state"]
        evaluation["state"] = "unresolved_" + availability_code
        evaluation["diagnostic_availability"] = availability_code
        evaluation["availability_evidence_missing"] = list(observing_availability.get("missing_evidence") or [])
        evaluation["availability_downgrade_applied"] = True
        evaluation["unmasked_or_unverified_records_retained_for_diagnosis"] = True
        evaluation["physical_absence_proven"] = False
        if evaluation.get("H_state") not in (None, "not_independently_evaluated"):
            evaluation["pre_availability_H_state"] = evaluation["H_state"]
            evaluation["H_state"] = "not_independently_evaluated"
        if "ratio_range_accepted" in evaluation:
            evaluation["ratio_range_accepted"] = False
    mir_code = mir_availability.get("diagnostic_availability", "")
    if mir_availability.get("status") == "evidence_missing" and mir_code.startswith("not_testable_"):
        evaluation.setdefault("diagnostic_availability", mir_code)
        evaluation["availability_review_required"] = True
    if (
        mir_availability.get("status") == "evidence_missing"
        and mir_code.startswith("not_testable_")
        and evaluation.get("state") in scoring_states
    ):
        evaluation["pre_availability_state"] = evaluation["state"]
        evaluation["state"] = "unresolved_" + mir_code
        evaluation["diagnostic_availability"] = mir_code
        evaluation["availability_evidence_missing"] = list(mir_availability.get("missing_evidence") or [])
        evaluation["availability_downgrade_applied"] = True
        evaluation["ordinary_VNIR_geometry_retained_for_diagnosis"] = True
        evaluation["physical_absence_proven"] = False
        if evaluation.get("H_state") not in (None, "not_independently_evaluated"):
            evaluation["pre_availability_H_state"] = evaluation["H_state"]
            evaluation["H_state"] = "not_independently_evaluated"
        if "ratio_range_accepted" in evaluation:
            evaluation["ratio_range_accepted"] = False
    if mask_application is not None:
        evaluation["atmospheric_mask_application"] = mask_application
        evaluation["diagnostic_availability"] = availability_code
        evaluation["residual_atmospheric_review_required"] = True
    if execution_kind == "edge_observation" and "coating_optical_thickness" in clark_context["rule_ids"]:
        evaluation["edge_scope"] = "goethite_coating_not_underlying_phase"
        evaluation["underlying_absorption_inferred"] = False
    if execution.get("routing_rule_id") == "saturation_region_renyolds":
        evaluation["saturation_scope"] = execution["behavior_role"]
        evaluation["independent_narrow_peak_inferred"] = False
        evaluation["saturation_caused_reflectance_peak_evaluated"] = False
    expert_context = ER.evaluate_expert_context(
        sample, feature, packet, curves=curves, evaluation=evaluation,
        clark_context=clark_context, execution=execution,
        noise_multiplier=noise_multiplier, center_tolerance=center_tolerance,
    )
    if "water_rare_earth_competition" in expert_context["rule_ids"]:
        evaluation["H_attribution_state"] = "unresolved_competing_rare_earth_electronic_band"
        evaluation["water_pair_support_resolves_H"] = False
    if "resolution_limited_identifiability" in expert_context["rule_ids"]:
        evaluation["phase_identifiability_state"] = "unresolved_at_declared_resolution"
        evaluation["physical_absence_proven"] = False
    if "opaque_reflectance_grain_size" in expert_context["rule_ids"]:
        evaluation["reflectance_level_evaluation_required"] = True
        evaluation["reflectance_level_is_CR_depth"] = False
    if JD.RULE_ID in expert_context["rule_ids"]:
        evaluation["defect_H_state"] = "not_independently_evaluated"
        evaluation["Fe_deficiency_proven"] = False
        evaluation["H3O_alkali_site_proven"] = False
        evaluation["coupled_charge_compensation_proven"] = False
        evaluation["depth_to_defect_abundance_allowed"] = False
    if IFR.RULE_ID in expert_context["rule_ids"]:
        evaluation["expert_mechanism_model"] = "Fe_rich_illite_IMt1"
        evaluation["Fe_valence_or_site_occupancy_proven"] = False
        evaluation["saturation_proven_by_peak_alone"] = False
        evaluation["single_feature_inverse_Fe_rich_classification_allowed"] = False
    combined_guard_state = ER.combine_guard_states(
        clark_context["guard_state"], expert_context["guard_state"],
    )
    implicit_reasoning = IMF.build_feature_reasoning(sample, feature)
    model_knowledge = SMK.attach_model_knowledge(
        sample, feature, packet, evaluation=evaluation,
        evaluation_method=method, measurement_metadata=measurement_metadata,
    )
    return {
        "schema": SCHEMA,
        "identity": packet["identity"],
        "structure_relation": packet["structure_relation"],
        "adjudication": packet["adjudication"],
        "proposition_type": kind,
        "execution_type": execution_kind,
        "polarity": polarity,
        "evaluation": evaluation,
        "H_state": "not_independently_evaluated",
        "clark_context": clark_context,
        "clay_ir_context": packet["clay_ir_context"],
        "clay_ir_registry_sha256": CIR.load_registry()["_source_sha256"],
        "expert_context": expert_context,
        "guard_state": clark_context["guard_state"],
        "clark_guard_state": clark_context["guard_state"],
        "expert_guard_state": expert_context["guard_state"],
        "combined_guard_state": combined_guard_state,
        "hunt_guard_state": hunt_context["guard_state"],
        "combined_with_hunt_guard_state": ER.combine_guard_states(combined_guard_state, hunt_context["guard_state"]),
        "guard_state_compatibility_note": "guard_state retains the Clark-only legacy field; combined_guard_state combines Clark and expert guards; combined_with_hunt_guard_state additionally includes Hunt candidates.",
        "reasoning_scope": expert_context["reasoning_scope"],
        "evidence_strength": expert_context["evidence_strength"],
        "unassessed_dimensions": expert_context["unassessed_dimensions"],
        "implicit_reasoning": implicit_reasoning,
        "model_knowledge": model_knowledge,
        "hunt_context": hunt_context,
        "evaluation_method": method,
        "presence_negative_model": presence_negative_model,
        "raw_edge_policy": raw_edge_policy,
        "source_basis": resolved.get("source_basis", "card_spectrum_candidate_reanalysis"),
        "record_provenance": resolved.get("record_provenance", {}),
        "noise_multiplier": noise_multiplier,
        "center_tolerance_um": center_tolerance,
        "source_card": card,
        "writeback_eligible": False,
    }


def evaluate_feature_sensitivity(sample, feature, repository, noise_multipliers=(2.0, 3.0, 4.0), center_tolerances=(0.01, 0.02, 0.03), measurement_metadata=None, execution_override=None, adjudication_context=None):
    """Run type-specific trajectories without converting them into votes."""
    evaluations = [
        evaluate_feature(sample, feature, repository, multiplier, tolerance, measurement_metadata=measurement_metadata, execution_override=execution_override, adjudication_context=adjudication_context)
        for multiplier in noise_multipliers for tolerance in center_tolerances
    ]
    states = sorted({item["evaluation"]["state"] for item in evaluations})
    return {
        "schema": SCHEMA,
        "identity": SS.build_packet(sample, feature, adjudication_context=adjudication_context)["identity"],
        "proposition_type": SS.TYPE_MAP.get(feature.get("feature_type"), "untyped_observation"),
        "trajectories": evaluations,
        "states": states,
        "stable_within_grid": len(states) == 1,
        "trajectory_count": len(evaluations),
        "majority_vote_is_truth": False,
        "writeback_eligible": False,
    }


def evaluate_library(library, cards_dir, entries=None, uids=None, noise_multiplier=3.0, center_tolerance=0.02, sensitivity=False, usgs_dir=None, measurement_metadata=None, execution_override=None, adjudication_by_entry=None):
    adjudication_by_entry = adjudication_by_entry or {}
    repository = OfficialRecordRepository(cards_dir, usgs_dir) if usgs_dir is not None else CardRepository(cards_dir)
    evaluations = []
    sensitivity_results = []
    errors = []
    for sample in library["samples"]:
        if entries and sample["entry"] not in entries:
            continue
        for feature in sample.get("features") or []:
            if uids and feature["uid"] not in uids:
                continue
            try:
                evaluations.append(evaluate_feature(sample, feature, repository, noise_multiplier, center_tolerance, measurement_metadata=measurement_metadata, execution_override=execution_override, adjudication_context=adjudication_by_entry.get(sample["entry"])))
                if sensitivity:
                    sensitivity_results.append(evaluate_feature_sensitivity(sample, feature, repository, measurement_metadata=measurement_metadata, execution_override=execution_override, adjudication_context=adjudication_by_entry.get(sample["entry"])))
            except Exception as error:
                errors.append({"entry": sample["entry"], "uid": feature["uid"], "error": str(error)})
    states = collections.Counter(item["evaluation"]["state"] for item in evaluations)
    hunt_unique_records = set()
    hunt_unique_supported_records = set()
    for item in evaluations:
        entry = (item.get("identity") or item["evaluation"].get("identity") or {}).get("entry")
        for candidate in item["hunt_context"]["candidates"]:
            for record in candidate.get("geometry_compatible_records") or candidate.get("compatible_records") or []:
                hunt_unique_records.add((entry, candidate["rule_id"], record))
            if candidate["state"] in {"candidate_supported_not_confirmed", "weak_candidate_supported_not_confirmed"}:
                for record in candidate.get("compatible_records") or []:
                    hunt_unique_supported_records.add((entry, candidate["rule_id"], record))
    summary = {
        "schema": SCHEMA,
        "library_revision": library["version_control"]["revision"],
        "evaluations": len(evaluations),
        "errors": errors,
        "states": dict(sorted(states.items())),
        "input_basis": repository.source_basis if usgs_dir is not None else "card_spectrum_candidate_reanalysis",
        "noise_multiplier": noise_multiplier,
        "center_tolerance_um": center_tolerance,
        "sensitivity_propositions": len(sensitivity_results),
        "sensitivity_trajectories": sum(item["trajectory_count"] for item in sensitivity_results),
        "sensitivity_unstable_propositions": sum(not item["stable_within_grid"] for item in sensitivity_results),
        "model_knowledge_propositions": sum(bool(item["model_knowledge"]["applicable_models"]) for item in evaluations),
        "model_knowledge_attachments": sum(len(item["model_knowledge"]["applicable_models"]) for item in evaluations),
        "model_forward_evaluations": sum(len(item["model_knowledge"]["forward_evaluations"]) for item in evaluations),
        "model_composition_inversions": sum(item["model_knowledge"]["composition_inversion_performed"] for item in evaluations),
        "hunt_rule_candidates": sum(len(item["hunt_context"]["candidates"]) for item in evaluations),
        "hunt_supported_candidates": sum(
            candidate["state"] in {"candidate_supported_not_confirmed", "weak_candidate_supported_not_confirmed"}
            for item in evaluations for candidate in item["hunt_context"]["candidates"]
        ),
        "hunt_unique_sample_rule_record_count": len(hunt_unique_records),
        "hunt_unique_supported_sample_rule_record_count": len(hunt_unique_supported_records),
        "hunt_feature_rows_are_independent_evidence": False,
        "hunt_aggregation_key": "(entry, rule_id, record)",
        "hunt_guard_states": dict(sorted(collections.Counter(
            item["hunt_guard_state"] for item in evaluations
        ).items())),
        "writeback_eligible_objects": 0,
        "main_library_modified": False,
        "boundary": "Type-specific candidate evaluations only. Absence non-detection is not physical absence proof; H remains unevaluated.",
    }
    output = {"evaluations": evaluations, "summary": summary}
    if sensitivity:
        output["sensitivity"] = sensitivity_results
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, default=ROOT / "sample_parse_library.json")
    parser.add_argument("--cards-dir", type=Path, default=mechanism.CARD_DIR)
    parser.add_argument("--usgs-dir", type=Path, help="authoritative splib07a root for full-record reanalysis")
    parser.add_argument("--entry", action="append", default=[])
    parser.add_argument("--uid", action="append", default=[])
    parser.add_argument("--noise-multiplier", type=float, default=3.0)
    parser.add_argument("--center-tolerance", type=float, default=0.02)
    parser.add_argument("--sensitivity", action="store_true", help="run a 3x3 noise/position grid for each selected feature")
    parser.add_argument("--execution-type", choices=(FM.EXECUTION_TYPE,), help="explicit non-destructive execution override")
    parser.add_argument("--out", type=Path, required=True, help="new output directory")
    args = parser.parse_args()
    output = evaluate_library(
        json.loads(args.library.read_text(encoding="utf-8")), args.cards_dir,
        entries=set(args.entry), uids=set(args.uid),
        noise_multiplier=args.noise_multiplier, center_tolerance=args.center_tolerance,
        sensitivity=args.sensitivity, usgs_dir=args.usgs_dir, execution_override=args.execution_type,
    )
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    for name, value in output.items():
        (out / f"{name}.json").write_text(
            json.dumps(value, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8", newline="\n",
        )
    print(json.dumps(output["summary"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
