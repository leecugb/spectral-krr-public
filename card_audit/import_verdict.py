#!/usr/bin/env python3
"""Validate and apply a versioned verdict JSON to parse data and its card."""
import argparse
import collections
import copy
import csv
import hashlib
import html
import io
import json
import os
import re
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from apply_001_holistic_model import recompute_cluster
from apply_017_doublet_fingerprint_structure import trend_vector
from apply_B003_reaudit import computed_cell, replace_row, semantic_cell
from apply_B030_reaudit import fingerprint_totals, identity, risk_distribution, sha
from apply_reviewed_band_endpoints_005_006 import replace_depth_width, set_svg_attr
from atomic_writes import atomic_write_many, recover_transactions, writer_lock
from adjudication_common import (
    canonical,
    card_payload_sha256,
    endpoint_capabilities,
    ensure_edge_handles,
    ensure_feature_region_handles,
    ensure_other_interval_handles,
    ensure_peak_handles,
    event_sha256,
    export_payload_sha256,
    json_variable,
    js_json,
    review_baseline,
    sample_sha256,
    validate_journal,
)
from B033_geometry import band_geometry_by_method, edge_transition_geometry, peak_geometry, peak_geometry_endpoint_cr, fingerprint_shoulder_geometry, nearest, numeric_values
from build_feature_fingerprints import build_feature_fingerprint, make_part
from embed_feature_fingerprints import details_html
from fingerprint_availability import fingerprint_available, set_fingerprint_available
from new_feature_support import create_new_features, blank_schema_row
from taxonomy_support import TAXONOMY_FIELDS, taxonomy_badges, taxonomy_from_feature, validate_taxonomy, with_attribution
from normalize_feature_semantic_tables import CELL_RE, split_attribution, visible_rows

AXES = {
    "ASDNG": "splib07a_Wavelengths_ASD_0.35-2.5_microns_2151_ch.txt",
    "ASDFR": "splib07a_Wavelengths_ASD_0.35-2.5_microns_2151_ch.txt",
    # ASD high-resolution configuration; same 2151-channel ASD wavelength axis
    # (verified against splib07a Sodium_Sulfate JT1-3989 ASDHRc record).
    "ASDHR": "splib07a_Wavelengths_ASD_0.35-2.5_microns_2151_ch.txt",
    "BECK": "splib07a_Wavelengths_BECK_Beckman_0.2-3.0_microns.txt",
    "NIC4": "splib07a_Wavelengths_NIC4_Nicolet_1.12-216microns.txt",
}
TREND_CSV = ("delta", "amplitude", "linear_slope", "monotonic_fraction", "length")
EDGE_FEATURES = {"edge", "transmission_edge", "inflection"}
CENTER_EDIT_FEATURES = {"band", "peak", *EDGE_FEATURES}


def replace_semantic_geometry(text, vector):
    """Update embedded metrics only when the existing text actually contains them."""
    if "depth=" not in text or "width=" not in text:
        return text
    return replace_depth_width(text, vector)
BAND_CSV = ("depth", "width", "ratio", "slope", "abs_slope")
OTHER_VECTOR_CSV = ("prominence", "flatness", "max_cr_depth", "absence_confirmed", "edge_width")


def canonical_intent(payload):
    """State-independent projection of a verdict: the human-authorized scientific intent.

    Strips state-dependent fields (baseline, current_* snapshots, version_control,
    timestamps, recomputed fingerprints/availability) so a grant binds the intent
    (sample, new features, edits, endpoint values), not the transient state. Integrity
    gates still validate freshness/compatibility at apply time.
    """
    state_keys = {"version_control", "baseline", "current_endpoints", "current_adjudications",
                  "feature_fingerprints", "fingerprint_availability", "availability_changes",
                  "review", "note", "ts", "manual_adjudication", "storage_available", "submission_ready"}
    data = {k: copy.deepcopy(v) for k, v in payload.items() if k not in state_keys}
    for record in data.get("new_features") or []:
        record.pop("created_at", None)
    return json.dumps(data, ensure_ascii=False, sort_keys=True, indent=1) + "\n"


def intent_sha256(payload):
    return hashlib.sha256(canonical_intent(payload).encode("utf-8")).hexdigest()


def load_adjudication_grants():
    """Exact per-transaction grant registry (named human approvals).

    Each grant binds one scientific intent: {intent_sha256, entry, granted_at,
    grant_ref, note}. Path overridable via ADJUDICATION_GRANTS_PATH for isolated
    tests. Missing/unreadable registry means no grants.
    """
    path = Path(os.environ.get("ADJUDICATION_GRANTS_PATH") or Path(__file__).resolve().parent / "adjudication_grants.json")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    grants = data.get("grants", []) if isinstance(data, dict) else []
    return [g for g in grants if isinstance(g, dict)]


def _valid_manual_mark(verdict):
    manual = verdict.get("manual_adjudication")
    if verdict.get("verdict") == "corrected" and isinstance(manual, dict):
        if manual.get("explicit") is True and manual.get("source") == "manual_mark":
            reviewed_at = manual.get("adjudicated_at")
            if isinstance(reviewed_at, str):
                try:
                    datetime.fromisoformat(reviewed_at.replace("Z", "+00:00"))
                    return True
                except ValueError:
                    pass
    return False


def human_adjudication_authorization(verdict):
    """Resolve the source of human-adjudication priority.

    ``manual_mark`` is client-self-asserted JSON (the server cannot verify a click
    from payload fields). A matching active entry in the local grant registry is
    server-side registered intent approval and is reported separately.
    """
    manual_present = isinstance(verdict.get("manual_adjudication"), dict) and bool(verdict.get("manual_adjudication"))
    manual_mark = _valid_manual_mark(verdict)
    grant_matched = False
    if not manual_mark:
        grants = load_adjudication_grants()
        if verdict.get("verdict") == "corrected" and grants:
            digest = intent_sha256(verdict)
            entry = verdict.get("sample")
            grant_matched = any(
                grant.get("intent_sha256") == digest and grant.get("entry") == entry and grant.get("active", True)
                for grant in grants
            )
    if manual_mark:
        basis = "manual_mark_self_asserted"
    elif grant_matched:
        basis = "grant_registry"
    else:
        basis = None
    return {
        "authorized": basis is not None,
        "basis": basis,
        "grant_matched": grant_matched,
        "manual_mark_valid_format": manual_mark,
        "manual_adjudication_present": manual_present,
        "self_asserted": basis == "manual_mark_self_asserted",
        "server_verified": basis == "grant_registry",
    }


def explicit_human_adjudication(verdict):
    """True when manual_mark self-assertion or a named grant enables scientific advisories."""
    return human_adjudication_authorization(verdict)["authorized"]


def build_review_metadata(verdict, gates):
    """Review metadata persisted into card baseline, version history, journal and report.

    Any client manual_adjudication block is explicitly stamped as self-asserted and
    never server-verified, overriding any client-forged verification fields.
    """
    review_metadata = copy.deepcopy(verdict.get("review") or {"reviewer": "", "rationale": verdict.get("note") or "", "confidence": "not_assessed", "evidence_refs": [], "reviewed_at": ""})
    if not isinstance(review_metadata, dict):
        review_metadata = {"reviewer": "", "rationale": "", "confidence": "not_assessed", "evidence_refs": [], "reviewed_at": ""}
    session_flag = os.environ.get("SPECTRAL_WRITEBACK_SESSION_AUTHENTICATED")
    review_metadata["human_adjudication"] = {
        "priority_applied": gates.human_priority,
        "basis": gates.authorization["basis"],
        "self_asserted": gates.human_adjudication_self_asserted,
        "server_verified": gates.human_adjudication_server_verified,
        "session_authenticated": (session_flag == "1") if session_flag in ("0", "1") else None,
    }
    if verdict.get("manual_adjudication") is not None:
        manual_block = copy.deepcopy(verdict["manual_adjudication"])
        if not isinstance(manual_block, dict):
            manual_block = {"client_value": manual_block}
        for server_key in ("self_asserted", "server_verified", "origin", "verified_by", "trust_basis", "verification"):
            manual_block.pop(server_key, None)
        manual_block["self_asserted"] = True
        manual_block["server_verified"] = False
        manual_block["origin"] = "client_payload"
        review_metadata["manual_adjudication"] = manual_block
    return review_metadata


class GatePolicy:
    """Human adjudication has absolute priority over scientific gates.

    Integrity gates (schema, identity, baseline freshness, computability, hashes,
    journal invariants) always block and never pass through this class.
    Scientific/heuristic gates become recorded advisories when the payload
    carries explicit human adjudication; the human-stated values are preserved.
    When priority comes from payload ``manual_adjudication`` (``manual_mark``),
    that authorization is client-self-asserted (``human_adjudication_self_asserted=True``,
    ``human_adjudication_server_verified=False``) and is recorded as such in
    review metadata, journal changes, and the import report.
    """

    def __init__(self, verdict):
        self.authorization = human_adjudication_authorization(verdict)
        self.human_priority = self.authorization["authorized"]
        self.human_adjudication_self_asserted = self.authorization["self_asserted"]
        self.human_adjudication_server_verified = self.authorization["server_verified"]
        self.warnings = []

    def scientific(self, condition, message):
        if condition:
            return True
        if self.human_priority:
            if message not in self.warnings:
                self.warnings.append(message)
            return False
        raise ValueError(message)


def content_sha256(data):
    payload = copy.deepcopy(data)
    payload.pop("version_control", None)
    serialized = json.dumps(payload, ensure_ascii=False, indent=1) + "\n"
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def refresh_semantic_stats(semantic):
    """Keep aggregate status/count surfaces synchronized with restored features."""
    entries = semantic["entries"]
    stats = semantic["meta"]["stats"]
    stats["total"] = len(entries)
    stats["status"] = dict(collections.Counter(feature["status"] for feature in entries))
    stats["feature_types_ok"] = dict(collections.Counter(
        feature["feature_type"] for feature in entries if feature["status"] == "ok"
    ))
    stats["feature_types_all"] = dict(collections.Counter(feature["feature_type"] for feature in entries))
    stats["ok"] = sum(feature["status"] == "ok" for feature in entries)
    stats["with_modifiers"] = sum(bool(feature.get("modifiers")) for feature in entries)
    stats["negative"] = sum(feature.get("polarity") == "absent" for feature in entries)


def stripped_parts(parts):
    return [{k: v for k, v in part.items() if k != "sha256"} for part in parts]


def recompute_nearest_cluster(group_name, cluster, clusters, semantic_entries):
    eligible = []
    for feature in semantic_entries:
        if feature["entry"] not in cluster.get("entries", []):
            eligible.append(feature)
            continue
        if not isinstance(feature.get("wavelength"), (int, float)):
            eligible.append(feature)
            continue
        candidates = [c for c in clusters if feature["entry"] in c.get("entries", []) and abs(feature["wavelength"] - c["center"]) <= 0.02]
        if candidates and min(candidates, key=lambda c: abs(feature["wavelength"] - c["center"])) is cluster:
            eligible.append(feature)
    recompute_cluster(group_name, cluster, eligible)


SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
PROVENANCE_SOURCE_KEYS = ("source", "reference", "source_record", "citation", "origin")


def ensure_vc(data):
    vc = data.setdefault("version_control", {"format": 1, "revision": 0, "previous_sha256": None, "previous_change_id": None, "history": []})
    if vc.get("format") != 1 or not isinstance(vc.get("history"), list):
        raise ValueError("invalid version_control structure")
    return vc


def validate_version_history_chain(data, name="library"):
    """Validate the full version_control chain, not only its head link.

    Checks contiguous 1-based revisions, change_id linkage, content-sha256 linkage
    (previous_sha256 == prior new_sha256), hex digest formats, and agreement of
    top-level version_control head metadata with the final history entry. The
    content_before == history[-1].new_sha256 freshness check remains separate.
    """
    vc = data.get("version_control")
    if not isinstance(vc, dict) or vc.get("format") != 1 or not isinstance(vc.get("history"), list):
        raise ValueError(f"{name} version_control is invalid")
    history = vc["history"]
    if not history:
        if vc.get("revision") not in (0, None):
            raise ValueError(f"{name} version_control revision disagrees with empty history")
        return
    previous_change_id = None
    previous_new_sha = None
    for index, item in enumerate(history, 1):
        if not isinstance(item, dict):
            raise ValueError(f"{name} version history entry {index} is not an object")
        if item.get("revision") != index:
            raise ValueError(f"{name} version history revision is not contiguous at index {index}")
        change_id = item.get("change_id")
        if not isinstance(change_id, str) or not change_id:
            raise ValueError(f"{name} version history missing change_id at index {index}")
        if index == 1:
            if item.get("previous_change_id") is not None:
                raise ValueError(f"{name} genesis version history previous_change_id must be null")
        elif item.get("previous_change_id") != previous_change_id:
            raise ValueError(f"{name} version history change-ID chain broken at revision {index}")
        prev_sha = item.get("previous_sha256")
        new_sha = item.get("new_sha256")
        if not isinstance(prev_sha, str) or not SHA256_HEX_RE.match(prev_sha) or not isinstance(new_sha, str) or not SHA256_HEX_RE.match(new_sha):
            raise ValueError(f"{name} version history invalid sha256 at revision {index}")
        if index > 1 and prev_sha != previous_new_sha:
            raise ValueError(f"{name} version history content-hash chain broken at revision {index}")
        previous_change_id = change_id
        previous_new_sha = new_sha
    if vc.get("revision") != len(history):
        raise ValueError(f"{name} version_control revision does not match history length")
    if vc.get("previous_change_id") != history[-1].get("previous_change_id") or vc.get("previous_sha256") != history[-1].get("previous_sha256"):
        raise ValueError(f"{name} version_control head metadata disagrees with last history entry")


def validate_new_sentence_provenance(record, verdict):
    """Require and normalize explicit provenance for an appended source sentence.

    Two documented legitimate paths:
    1. Record-level ``provenance`` object carrying at least one non-empty string in
       (source, reference, source_record, citation, origin), plus optional 64-hex sha256.
    2. Corpus SAMPLE_DESCRIPTION supplement path used by
       supplement_corpus/integrate_supplements.py: source_section="SAMPLE_DESCRIPTION"
       plus non-empty verdict.review.evidence_refs and review.rationale or verdict.note.
    """
    if not isinstance(record, dict):
        raise ValueError("each new sentence must be an object")
    sid = record.get("id")
    section = record.get("source_section")
    if not isinstance(section, str) or not section.strip():
        raise ValueError(f"new sentence {sid} requires explicit source_section provenance")
    section = section.strip()
    prov = record.get("provenance")
    if prov is not None:
        if not isinstance(prov, dict):
            raise ValueError(f"new sentence {sid} provenance must be an object")
        refs = {k: prov[k].strip() for k in PROVENANCE_SOURCE_KEYS if isinstance(prov.get(k), str) and prov[k].strip()}
        if not refs:
            raise ValueError(f"new sentence {sid} provenance requires a non-empty source/reference field")
        digest = prov.get("sha256")
        if digest is not None and not (isinstance(digest, str) and SHA256_HEX_RE.match(digest)):
            raise ValueError(f"new sentence {sid} provenance sha256 must be a lowercase SHA-256 digest")
        normalized = {"source_section": section, **refs}
        if digest is not None:
            normalized["sha256"] = digest
        return normalized
    review = verdict.get("review") or {}
    evidence_refs = review.get("evidence_refs")
    rationale = review.get("rationale") or verdict.get("note")
    if (
        section == "SAMPLE_DESCRIPTION"
        and isinstance(evidence_refs, list) and evidence_refs
        and all(isinstance(ref, str) and ref.strip() for ref in evidence_refs)
        and isinstance(rationale, str) and rationale.strip()
    ):
        return {"source_section": section, "evidence_refs": [ref.strip() for ref in evidence_refs], "rationale": rationale.strip()}
    raise ValueError(f"new sentence {sid} requires explicit provenance (record.provenance or documented SAMPLE_DESCRIPTION review evidence)")


def region_semantic(text, trend):
    if "computed range=" in text:
        text = re.sub(r"computed range=[^)]+", f"computed range={trend['start']:.4f}–{trend['end']:.4f} µm, slope={trend['linear_slope']:.3f}, cv={trend['cv']:.3f}", text)
    else:
        if "slope=" in text:
            text, count = re.subn(r"slope=[-0-9.]+", f"slope={trend['linear_slope']:.3f}", text)
            if count != 1: raise ValueError("region semantic must contain exactly one slope token")
        if "cv=" in text:
            text, count = re.subn(r"cv=[0-9.]+", f"cv={trend['cv']:.3f}", text)
            if count != 1: raise ValueError("region semantic must contain exactly one cv token")
    return text


def ensure_feature_semantic_table_markup(text):
    """Normalize legacy card tables before schema-3 row insertion."""
    if re.search(r'<table\b[^>]*\bid="feature-semantic-table"', text):
        return text
    heading = re.search(r'<h3>\s*特征–语义解析表\s*</h3>', text)
    if not heading:
        raise ValueError("missing feature-semantic table heading")
    match = re.search(r'<table\b[^>]*>', text[heading.end():])
    if not match:
        raise ValueError("missing feature-semantic table")
    start = heading.end() + match.start()
    opening = match.group(0)
    if re.search(r'\bid\s*=', opening):
        raise ValueError("feature-semantic table has an unexpected existing id")
    normalized = opening[:-1] + ' id="feature-semantic-table">'
    return text[:start] + normalized + text[start + len(opening):]


def insert_new_card_rows(text, features, new_feature_uids):
    """Insert only validated new rows; never replace an existing card row."""
    if not new_feature_uids:
        return text
    text = ensure_feature_semantic_table_markup(text)
    marker = re.search(r'<table id="feature-semantic-table"[^>]*>', text)
    if not marker:
        raise ValueError("missing feature-semantic table")
    closing = text.find("</table>", marker.end())
    if closing < 0:
        raise ValueError("unterminated feature-semantic table")
    rows = []
    for uid in new_feature_uids:
        if f'data-fk="{uid}"' in text:
            raise ValueError(f"duplicate card row on new feature {uid}")
        feature = features[uid]
        wavelength = "—" if feature.get("wavelength") is None else f"{feature['wavelength']:g}"
        sentence_ids = html.escape(";".join(feature.get("sentence_ids") or []))
        role = html.escape(f"{feature['role']}/{feature['polarity']}")
        value_kind = html.escape(feature["value_kind"])
        rows.append(
            f'<tr data-fk="{uid}"><td>{wavelength}</td><td>{feature["feature_type"]}</td>'
            f'<td>{role}<br><small>{value_kind}</small></td><td>{sentence_ids}</td>'
            f'{semantic_cell(feature, taxonomy_badges(feature))}{computed_cell(feature.get("computed_semantic", ""))}'
            f'<td>—{details_html(feature)}</td><td>{feature["status"]} | user_created</td></tr>'
        )
    return text[:closing] + "\n" + "\n".join(rows) + text[closing:]


def remove_card_feature(text, uid):
    """Remove one active feature row and its owned visual artifacts; return removed region rectangles."""
    row_pattern = re.compile(r'<tr\b[^>]*\bdata-fk="' + re.escape(uid) + r'"[^>]*>.*?</tr>\s*', re.S)
    text, count = row_pattern.subn("", text, count=1)
    if count != 1:
        raise ValueError(f"expected one card row for deletion on {uid}")
    for tag, closing in (("line", "/>"), ("circle", "/>")):
        for identifier in ([f"seg-{uid}"] if tag == "line" else [f"h-{uid}-L", f"h-{uid}-R"]):
            text, count = re.subn(r'<' + tag + r'\b(?=[^>]*\bid="' + re.escape(identifier) + r'")[^>]*?/>', "", text, count=1)
    text, count = re.subn(r'<text\b(?=[^>]*\bid="' + re.escape(f"lab-{uid}") + r'")[^>]*>.*?</text>', "", text, count=1)
    rectangles = re.findall(r'<rect\b(?=[^>]*\bdata-uid="' + re.escape(uid) + r'")[^>]*?/>', text)
    text = re.sub(r'\s*<rect\b(?=[^>]*\bdata-uid="' + re.escape(uid) + r'")[^>]*?/>', "", text)
    readout = re.compile(r'\s*<div\b[^>]*\bdata-fk="' + re.escape(uid) + r'"[^>]*>.*?</div>', re.S)
    text = readout.sub("", text)
    return text, rectangles


def set_svg_display_attr(text, element, visible):
    tag, identifier = element.split(' id="')
    identifier = identifier.rstrip('"')
    pattern = re.compile(r'(<' + re.escape(tag) + r'\b[^>]*\bid="' + re.escape(identifier) + r'"[^>]*)(>)')
    matches = list(pattern.finditer(text))
    if len(matches) > 1:
        raise ValueError(f"duplicate SVG element: {element}")
    if not matches:
        return text
    def update(match):
        attrs = match.group(1).rstrip()
        if re.search(r'\bdisplay="[^"]*"', attrs):
            attrs = re.sub(r'\bdisplay="[^"]*"', f'display="{"inline" if visible else "none"}"', attrs)
        elif attrs.endswith("/"):
            attrs = attrs[:-1].rstrip() + f' display="{"inline" if visible else "none"}" /'
        else:
            attrs += f' display="{"inline" if visible else "none"}"'
        return attrs + match.group(2)
    return pattern.sub(update, text, count=1)


def set_endpoint_visibility(text, uid, feature, handle, curve, bounds, visible):
    """Hide or restore endpoint SVG and readout wrappers without deleting geometry."""
    if visible:
        text = ensure_endpoint_artifacts(text, uid, feature, handle, curve, bounds)
    for element in (f'line id="seg-{uid}"', f'circle id="h-{uid}-L"', f'circle id="h-{uid}-R"', f'text id="lab-{uid}"'):
        text = set_svg_display_attr(text, element, visible)
    pattern = re.compile(r'<div\b([^>]*\bdata-fk="' + re.escape(uid) + r'"[^>]*)>')
    def update_wrapper(match):
        attrs = match.group(1)
        style_match = re.search(r'\bstyle="([^"]*)"', attrs)
        style = style_match.group(1) if style_match else ""
        declarations = [item.strip() for item in style.split(";") if item.strip() and not item.strip().startswith("display:")]
        if not visible:
            declarations.append("display:none")
        if declarations:
            style_value = ";".join(declarations)
            if style_match:
                attrs = attrs[:style_match.start()] + f'style="{style_value}"' + attrs[style_match.end():]
            else:
                attrs += f' style="{style_value}"'
        return "<div" + attrs + ">"
    return pattern.sub(update_wrapper, text)


def update_index_feature_count(text, card_filename, count):
    hrefs = "(?:" + re.escape(card_filename) + "|" + re.escape(quote(card_filename, safe="+()_-.") ) + ")"
    pattern = re.compile(r'(<a href="' + hrefs + r'"[^>]*>.*?</a></td><td>[^<]*</td><td>)\d+(</td>)', re.S)
    if not pattern.search(text):
        raise ValueError(f"index row not found for {card_filename}")
    return pattern.sub(lambda match: match.group(1) + str(count) + match.group(2), text, count=1)


def trend_computed(trend):
    return f"features in the {trend['start']:.3f}–{trend['end']:.3f} µm interval (slope={trend['linear_slope']:.3f}, cv={trend['cv']:.3f})"


def region_computed(feature, trend, features):
    components = feature.get("component_uids") or []
    centers = [f"{features[uid]['wavelength']:.3f}" for uid in components if uid in features and isinstance(features[uid].get("wavelength"), (int, float))]
    if len(centers) == 1:
        return f"feature_region {trend['start']:.4f}–{trend['end']:.4f} µm with component near {centers[0]} µm (slope={trend['linear_slope']:.3f}, cv={trend['cv']:.3f})"
    if centers:
        return f"composite feature_region {trend['start']:.4f}–{trend['end']:.4f} µm with overlapping components near {' and '.join(centers)} µm (slope={trend['linear_slope']:.3f}, cv={trend['cv']:.3f})"
    return trend_computed(trend)


def interval_computed(feature, trend, features, structure_after=None):
    """Keep native feature semantics when an interval is adjudicated."""
    if feature.get("feature_type") == "feature_region":
        merged = {**feature, **(structure_after or {})}
        return region_computed(merged, trend, features)
    kind = feature.get("feature_type") or "interval"
    prefix = "provisional " if feature.get("status") == "geometry_unresolved" else "a "
    return (f"{prefix}{kind} interval {trend['start']:.4f}–{trend['end']:.4f} µm "
            f"(slope={trend['linear_slope']:.3f}, cv={trend['cv']:.3f})")


def band_computed(vector):
    kind = "absorption with CR minimum" if vector["cr_depth"] > 0 else "non-absorption CR minimum"
    return f"{kind} at {vector['cr_band_pos']:.4f} µm (depth={vector['cr_depth']:.3f}, endpoint width={vector['width']:.3f} µm)"


def peak_computed(vector):
    text = f"a reflectance peak near {vector['peak_pos']:.3f} microns (prominence={vector['prominence']:.3f})"
    interval = vector.get("fingerprint_interval")
    if interval:
        text += f" (fingerprint interval={interval[0]:.4f}–{interval[1]:.4f} µm)"
    return text


def replace_computed_center(text, center):
    """Update only an existing derived near-center phrase; preserve all other text."""
    return re.sub(r"near\s+[-+0-9.eE]+\s*(?:microns|µm)", f"near {center:g} microns", text, count=1)


def edge_computed(feature, vector):
    direction = vector.get("direction") or "measured"
    return f"a {direction} absorption edge centered at {feature['wavelength']:g} microns (Δ={vector['delta']:.3f})"


def provisional_band_computed(vector):
    return "provisional " + band_computed(vector)


def provisional_region_computed(trend):
    return "provisional " + trend_computed(trend)


def trend_geometry(trend):
    return f"linear_slope={trend['linear_slope']:.4g} cv={trend['cv']:.4g} monotonic_fraction={trend['monotonic_fraction']:.3g} amplitude={trend['amplitude']:.4g}"


def ensure_endpoint_artifacts(text, uid, feature, handle, curve, bounds):
    """Create static endpoint SVG/readout nodes derived from a recorded fingerprint."""
    if text.count(f'id="er-{uid}"') > 1:
        raise ValueError(f"duplicate endpoint readout on {uid}")
    if f'id="er-{uid}"' not in text:
        marker = re.search(r'<svg\b[^>]*\bid="spec"[^>]*>', text)
        if not marker:
            raise ValueError(f"missing spec SVG on {uid}")
        label = "—" if feature.get("wavelength") is None else html.escape(str(feature.get("wavelength")))
        wrapper = (f'<div style="font-size:12px" data-fk="{uid}" onclick="hlFeat(\'{uid}\')">'
                   f'{uid} @ {label}µm: <span id="er-{uid}">—</span></div>')
        readouts = list(re.finditer(r'<span id="er-[^"]+">', text))
        if readouts:
            closing = text.find("</div>", readouts[-1].end())
            if closing < 0:
                raise ValueError(f"unterminated endpoint readout on {uid}")
            insertion = closing + len("</div>")
            text = text[:insertion] + wrapper + text[insertion:]
        else:
            text = text[:marker.start()] + wrapper + text[marker.start():]
    x = curve["x"]
    y = curve["y"]
    xd = bounds["xd"]
    yd = bounds["yd"]
    px = lambda wavelength: 46 + (wavelength - xd[0]) / (xd[1] - xd[0]) * 724
    py = lambda value: 12 + (yd[1] - value) / (yd[1] - yd[0]) * (300 - 12 - 26)
    left_index = nearest(x, handle["L"])
    right_index = nearest(x, handle["R"])
    yl, yr = y[left_index], y[right_index]
    additions = []
    if f'id="seg-{uid}"' not in text:
        additions.append(f'<line id="seg-{uid}" x1="{px(handle["L"]):.1f}" y1="{py(yl):.1f}" x2="{px(handle["R"]):.1f}" y2="{py(yr):.1f}" stroke="#898781" stroke-width="1.2" stroke-dasharray="5,3" opacity="0.9"/>')
    for side, wavelength, value in (("L", handle["L"], yl), ("R", handle["R"], yr)):
        if f'id="h-{uid}-{side}"' not in text:
            additions.append(f'<circle id="h-{uid}-{side}" class="handle" data-feat="{uid}" data-side="{side}" cx="{px(wavelength):.1f}" cy="{py(value):.1f}" r="6" fill="#fff" stroke="#0b0b0b" stroke-width="2" style="cursor:ew-resize;touch-action:none" opacity="0.95"/>')
    if f'id="lab-{uid}"' not in text:
        additions.append(f'<text id="lab-{uid}" x="{(px(handle["L"]) + px(handle["R"])) / 2:.1f}" y="{(py(yl) + py(yr)) / 2 + 3:.1f}" font-size="10" text-anchor="middle" fill="#52514e">{uid}</text>')
    if additions:
        closing = text.rfind("</svg>")
        if closing < 0:
            raise ValueError(f"missing closing SVG on {uid}")
        text = text[:closing] + "\n" + "\n".join(additions) + "\n" + text[closing:]
    return text


def region_interval(feature):
    interval = feature.get("interval")
    if interval is None:
        vector = feature.get("vector") or {}
        if vector.get("method") == "trend":
            interval = [vector.get("start"), vector.get("end")]
    return interval if isinstance(interval, list) and len(interval) == 2 else None


def remove_declared_region_rectangle(text, feature, bounds):
    """Remove only the stale rectangle for an edited declared region interval."""
    interval = region_interval(feature)
    if not interval:
        return text, None
    xd = bounds["xd"]
    px = lambda wavelength: 46 + (wavelength - xd[0]) / (xd[1] - xd[0]) * 724
    left, right = px(interval[0]), px(interval[1])
    pattern = (r'<rect\b(?=[^>]*\bx="' + re.escape(f"{left:.1f}") + r'")'
               r'(?=[^>]*\by="12")(?=[^>]*\bwidth="' + re.escape(f"{right-left:.1f}") + r'")'
               r'(?=[^>]*\bheight="262")[^>]*/>')
    matches = list(re.finditer(pattern, text))
    if len(matches) > 1:
        raise ValueError("duplicate declared region rectangles on " + feature["uid"])
    if not matches:
        return text, None
    match = matches[0]
    return text[:match.start()] + text[match.end():], match.group(0)


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        return list(reader.fieldnames), list(reader)


def write_csv(fields, rows):
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
    writer.writeheader(); writer.writerows(rows)
    return stream.getvalue()


def mirror_maps(entry, features, semantic, band):
    use_uid = all(f.get("uid") for f in semantic["entries"]) and all(f.get("uid") for f in band["expert_entries"])
    key = (lambda f: (f["entry"], f["uid"])) if use_uid else identity
    semantic_map, band_map = {}, {}
    for target, collection in ((semantic_map, semantic["entries"]), (band_map, band["expert_entries"])):
        for feature in collection:
            feature_key = key(feature)
            if feature_key in target:
                raise ValueError(f"duplicate mirror identity: {feature_key}")
            target[feature_key] = feature
    for feature in features.values():
        feature_key = key(feature)
        if feature_key not in semantic_map or feature_key not in band_map:
            raise ValueError(f"missing mirror feature: {feature_key}")
        if use_uid and (identity(feature) != identity(semantic_map[feature_key]) or identity(feature) != identity(band_map[feature_key])):
            raise ValueError(f"UID/legacy identity disagreement on {entry} {feature['uid']}")
    return key, semantic_map, band_map


def validate_v3_review(verdict, sample, modified, edits):
    review = verdict.setdefault("review", {})
    if not isinstance(review, dict):
        raise ValueError("schema-3 review metadata must be an object")
    review.setdefault("reviewer", "")
    review.setdefault("rationale", verdict.get("note") or "")
    review.setdefault("confidence", "not_assessed")
    review.setdefault("evidence_refs", [])
    review.setdefault("reviewed_at", verdict.get("ts") or "")
    if review["reviewed_at"]:
        datetime.fromisoformat(review["reviewed_at"].replace("Z", "+00:00"))
    if review["rationale"].strip() != (verdict.get("note") or "").strip():
        raise ValueError("note and review.rationale disagree")
    if review.get("confidence", "not_assessed") not in {"not_assessed", "high", "medium", "low"}:
        raise ValueError("invalid review confidence")
    evidence = review.get("evidence_refs")
    if not isinstance(evidence, list) or not all(isinstance(ref, str) and ref for ref in evidence):
        raise ValueError("evidence_refs must be a list of strings")
    sentence_ids = {sentence["id"] for sentence in sample["sentences"]}
    feature_ids = {feature["uid"] for feature in sample["features"]}
    records = {(feature.get("source") or {}).get("record") for feature in sample["features"]}
    for ref in evidence:
        if ref == "sample:" + sample["entry"] or ref.startswith(("doi:", "https://", "http://")):
            continue
        kind, separator, value = ref.partition(":")
        if not separator:
            raise ValueError(f"unstructured evidence reference: {ref}")
        if kind == "sentence" and value in sentence_ids:
            continue
        if kind == "feature" and value in feature_ids:
            continue
        if kind == "record" and value in records:
            continue
        raise ValueError(f"unresolvable evidence reference: {ref}")
    value = verdict["verdict"]
    content_count = len(modified) + len(edits) + len(verdict.get("new_features") or []) + len(verdict.get("availability_changes") or {}) + len(verdict.get("taxonomy_edits") or {}) + len(verdict.get("structure_edits") or {}) + len(verdict.get("center_edits") or {}) + len(verdict.get("delete_features") or {}) + len(verdict.get("sentence_edits") or {})
    adjudications = verdict.get("feature_adjudications") or {}
    if content_count and value != "corrected":
        raise ValueError("content changes require verdict=corrected")
    if value == "corrected" and not content_count and not adjudications:
        manual = verdict.get("manual_adjudication")
        valid_manual = (
            isinstance(manual, dict)
            and manual.get("explicit") is True
            and manual.get("source") == "manual_mark"
            and manual.get("verdict") == "corrected"
            and isinstance(manual.get("adjudicated_at"), str)
        )
        if not valid_manual:
            raise ValueError("empty corrected verdict requires explicit manual adjudication metadata")
        try:
            datetime.fromisoformat(manual["adjudicated_at"].replace("Z", "+00:00"))
        except ValueError:
            raise ValueError("invalid manual adjudication timestamp") from None
    if value in {"agreed", "excluded", "needs_review"} and (content_count or adjudications):
        raise ValueError("sample-level no-content verdict cannot carry feature/content patches")
    if value == "pending" and (content_count or not adjudications) and verdict.get("operation") != "revert":
        raise ValueError("pending requires feature-only adjudication changes")
    if verdict.get("submission_ready") is not True:
        raise ValueError("recovery or non-submission exports cannot be applied")
    for uid, fields in edits.items():
        if set(fields) - {"semantic", "sentence_ids"}:
            raise ValueError("schema-3 computed_semantic is derived and read-only")


def replace_text_everywhere(value, before, after):
    """Recursive text replacement with an exact occurrence count."""
    if isinstance(value, str):
        return value.replace(before, after), value.count(before)
    if isinstance(value, list):
        total = 0
        output = []
        for item in value:
            replaced, count = replace_text_everywhere(item, before, after)
            output.append(replaced)
            total += count
        return output, total
    if isinstance(value, dict):
        total = 0
        output = {}
        for key, item in value.items():
            replaced, count = replace_text_everywhere(item, before, after)
            output[key] = replaced
            total += count
        return output, total
    return value, 0


def validate_sentence_edits(verdict, sample, schema_version):
    """Exact source-text corrections; never a free-form rewrite of the spectrum."""
    edits = verdict.get("sentence_edits") or {}
    if not edits:
        return {}
    if schema_version != 3:
        raise ValueError("sentence edits require schema_version=3")
    if not isinstance(edits, dict):
        raise ValueError("sentence_edits must be an object")
    sentences = {sentence["id"]: sentence for sentence in sample["sentences"]}
    for sid, change in edits.items():
        if sid not in sentences:
            raise ValueError(f"sentence edit on unknown sentence: {sid}")
        if not isinstance(change, dict) or set(change) != {"before", "after"}:
            raise ValueError(f"invalid sentence edit on {sid}")
        before, after = change.get("before"), change.get("after")
        if not isinstance(before, str) or not isinstance(after, str) or not before or not after.strip() or before == after:
            raise ValueError(f"sentence edit requires distinct non-empty before/after on {sid}")
        if sentences[sid].get("text") != before:
            raise ValueError(f"stale sentence baseline on {sid}")
        if "<" in after or ">" in after:
            raise ValueError(f"sentence edit must be plain text on {sid}")
    return edits


def replace_baseline_variable(text, name, value):
    serialized = "var " + name + " = " + js_json(value) + ";"
    marker = "var " + name + " = "
    start = text.find(marker)
    if start >= 0:
        _, end = json.JSONDecoder().raw_decode(text[start + len(marker):])
        stop = start + len(marker) + end
        if text[stop:stop + 1] != ";": raise ValueError(f"invalid existing variable boundary: {name}")
        return text[:start] + serialized + text[stop + 1:]
    bounds_marker = "var BOUNDS = "
    bounds_start = text.find(bounds_marker)
    if bounds_start < 0:
        raise ValueError("cannot locate baseline insertion point")
    _, bounds_end = json.JSONDecoder().raw_decode(text[bounds_start + len(bounds_marker):])
    insertion = bounds_start + len(bounds_marker) + bounds_end
    if text[insertion:insertion + 1] != ";": raise ValueError("invalid BOUNDS boundary")
    return text[:insertion + 1] + "\n" + serialized + text[insertion + 1:]


def main():
    parser = argparse.ArgumentParser(); parser.add_argument("--root", type=Path, required=True); parser.add_argument("--verdict", type=Path, required=True); parser.add_argument("--usgs", type=Path, required=True); parser.add_argument("--status", type=Path, default=Path(__file__).resolve().parent / "semantic_reaudit_v2/status.json"); parser.add_argument("--report", type=Path, required=True); parser.add_argument("--applied-at"); parser.add_argument("--expect-plan"); parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(); root = args.root.resolve()
    with writer_lock(root):
        run_import(args)


def endpoint_center_tolerance(handle):
    """Return an explicit bounded per-handle CR-center tolerance, defaulting to 0.02 µm."""
    value = handle.get("center_tolerance", 0.02)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not np.isfinite(value) or not 0 < value <= 0.1:
        raise ValueError("invalid endpoint center_tolerance; expected 0 < tolerance <= 0.1 µm")
    return float(value)


def adjudicated_center_tolerance(endpoint, current, baseline):
    """Resolve modified > current > baseline tolerance without weakening the bound."""
    for candidate in (endpoint, current, baseline):
        if "center_tolerance" in candidate:
            return endpoint_center_tolerance(candidate)
    return 0.02


def reference_curve_change_allowed(feature, handle, curve):
    """Allow source-only changes without treating them as endpoint edits."""
    if not curve.get("record") or handle.get("status") != feature.get("status"):
        return False
    if (feature.get("spectral_fingerprint") or {}).get("status") != "recorded":
        return False
    if feature.get("status") == "excluded_sample":
        return feature.get("feature_type") == "band"
    if feature.get("feature_type") == "feature_region":
        return feature.get("status") in {"ok", "geometry_unresolved"} and bool((feature.get("spectral_fingerprint") or {}).get("parts"))
    if feature.get("status") == "geometry_unresolved" and not feature.get("vector"):
        return feature.get("feature_type") == "band"
    if feature.get("status") != "ok":
        return False
    method = (feature.get("vector") or {}).get("method")
    if feature.get("feature_type") == "peak" and feature.get("status") == "ok":
        return (feature.get("vector") or {}).get("method") == "peak"
    if feature.get("feature_type") == "band":
        return method == "endpoint_windows"
    if feature.get("feature_type") == "feature_region":
        return method == "trend"
    return False


def evaluate_ratio_component_cr_migration(feature, features, old_cr, new_cr, tolerance=0.02):
    """Allow migration only from a demonstrated old misassignment to a valid own band."""
    own_error = abs(new_cr - feature["wavelength"])
    nearest_other = min([(abs(new_cr - other["wavelength"]), other["uid"]) for other in features.values()
                        if other["uid"] != feature["uid"] and other.get("feature_type") == "band"
                        and isinstance(other.get("wavelength"), (int, float))], key=lambda item: item[0], default=None)
    if own_error > tolerance:
        return "CR minimum does not resolve the stated band center", None
    if nearest_other and nearest_other[0] <= tolerance and nearest_other[0] < own_error:
        return "cr_band_pos belongs to a neighboring stated band", None
    if old_cr is None or abs(new_cr - old_cr) <= tolerance:
        return None, None
    old_own_error = abs(old_cr - feature["wavelength"])
    old_nearest_other = min([(abs(old_cr - other["wavelength"]), other["uid"]) for other in features.values()
                            if other["uid"] != feature["uid"] and other.get("feature_type") == "band"
                            and isinstance(other.get("wavelength"), (int, float))], key=lambda item: item[0], default=None)
    old_misassigned = old_own_error > tolerance or (old_nearest_other and old_nearest_other[0] <= tolerance and old_nearest_other[0] < old_own_error)
    if not old_misassigned:
        return "ratio component CR minimum leaves its reviewed local band", None
    return None, {"old_cr": old_cr, "new_cr": new_cr, "old_own_error": old_own_error,
                  "new_own_error": own_error, "old_nearest_other": old_nearest_other[1] if old_nearest_other else None,
                  "reason": "previous component interval was misassigned; new CR resolves the stated component band"}


def run_import(args):
    root = args.root.resolve()
    recovered_transactions = recover_transactions(root)
    verdict_bytes = args.verdict.read_bytes()
    verdict = json.loads(verdict_bytes.decode("utf-8"))
    gates = GatePolicy(verdict)
    schema_version = verdict.get("schema_version")
    if schema_version not in {2, 3} or verdict.get("scope") != "sample" or verdict.get("storage_available") is not True:
        raise ValueError("verdict must be schema_version=2 or 3, scope=sample and storage_available=true")
    allowed_verdicts = {"corrected"} if schema_version == 2 else {"pending", "agreed", "corrected", "excluded", "needs_review"}
    if verdict.get("verdict") not in allowed_verdicts:
        raise ValueError(f"unsupported verdict for schema {schema_version}: {verdict.get('verdict')}")
    vc_export = verdict.get("version_control") or {}
    if vc_export.get("format") != 1 or not isinstance(vc_export.get("revision"), int) or vc_export["revision"] < 1 or not isinstance(vc_export.get("history"), list) or not vc_export["history"]:
        raise ValueError("missing exported version history")
    if vc_export["history"][-1].get("revision") != vc_export["revision"] or vc_export["history"][-1].get("verdict") != verdict["verdict"]:
        raise ValueError("last history entry must match the export verdict and revision")
    for previous, current_entry in zip(vc_export["history"], vc_export["history"][1:]):
        if current_entry.get("revision") != previous.get("revision", 0) + 1:
            raise ValueError("exported revision history is not contiguous")
        if schema_version == 3 and current_entry.get("previous_change_id") != previous.get("change_id"):
            raise ValueError("exported change-ID history is not linked")
    if schema_version == 3:
        last = vc_export["history"][-1]
        previous_entry = vc_export["history"][-2] if len(vc_export["history"]) > 1 else None
        if vc_export.get("previous_revision") != vc_export["revision"] - 1 or last.get("previous_revision") != vc_export["revision"] - 1:
            raise ValueError("invalid previous export revision")
        expected_previous = previous_entry.get("change_id") if previous_entry else None
        if verdict.get("operation") == "revert" and previous_entry is None:
            expected_previous = vc_export.get("previous_change_id")
        if vc_export.get("previous_change_id") != expected_previous or last.get("previous_change_id") != expected_previous:
            raise ValueError("invalid previous export change ID")
        changes = last.get("changes") or {}
        for field, payload_key in (("endpoints", "modified_endpoints"), ("feature_edits", "feature_edits"), ("feature_adjudications", "feature_adjudications")):
            if sorted(changes.get(field) or []) != sorted((verdict.get(payload_key) or {}).keys()):
                raise ValueError(f"export history changes disagree with payload: {field}")
        if sorted(changes.get("new_features") or []) != sorted(record.get("uid") for record in (verdict.get("new_features") or [])):
            raise ValueError("export history changes disagree with payload: new_features")
        if sorted(changes.get("availability_changes") or []) != sorted((verdict.get("availability_changes") or {}).keys()):
            raise ValueError("export history changes disagree with payload: availability_changes")
        if sorted(changes.get("taxonomy_edits") or []) != sorted((verdict.get("taxonomy_edits") or {}).keys()):
            raise ValueError("export history changes disagree with payload: taxonomy_edits")
        if sorted(changes.get("structure_edits") or []) != sorted((verdict.get("structure_edits") or {}).keys()):
            raise ValueError("export history changes disagree with payload: structure_edits")
        if sorted(changes.get("center_edits") or []) != sorted((verdict.get("center_edits") or {}).keys()):
            raise ValueError("export history changes disagree with payload: center_edits")
        if sorted(changes.get("sentence_edits") or []) != sorted((verdict.get("sentence_edits") or {}).keys()):
            raise ValueError("export history changes disagree with payload: sentence_edits")
        if sorted(changes.get("delete_features") or []) != sorted((verdict.get("delete_features") or {}).keys()):
            raise ValueError("export history changes disagree with payload: delete_features")
    applied_at = args.applied_at or datetime.now(timezone.utc).isoformat()
    datetime.fromisoformat(applied_at.replace("Z", "+00:00"))
    card_dir = root / "sample_parse_cards_20261022/sample_parse_cards"
    paths = {"library": root / "sample_parse_library.json", "band": root / "band_kb.json", "semantic": root / "semantic_feature_table.json", "semantic_csv": root / "semantic_feature_table.csv", "ledger": root / "parse_review_ledger.csv", "groups": root / "group_rules_v3.json", "group_meta": root / "group_rules_v3_meta.json", "calibration": root / "modifier_calibration.json", "index_readonly": card_dir / "index.html"}
    library = json.loads(paths["library"].read_text(encoding="utf-8")); entry = verdict.get("sample")
    try:
        sample = next(s for s in library["samples"] if s["entry"] == entry)
    except StopIteration as exc:
        raise ValueError(f"unknown sample: {entry}") from exc
    status_map = {c["entry"]: c["card"] for c in json.loads(args.status.read_text(encoding="utf-8"))["cards"]}
    if entry not in status_map: raise ValueError("sample has no current card mapping")
    paths["card"] = card_dir / status_map[entry]
    journal_path = root / "expert_adjudications.json"
    if schema_version == 3 and not journal_path.exists():
        raise ValueError("schema-3 import requires the UID/review schema migration and adjudication journal")
    if journal_path.exists(): paths["journal"] = journal_path
    before = {name: sha(path) if path.exists() else None for name, path in paths.items()}
    band = json.loads(paths["band"].read_text(encoding="utf-8")); semantic = json.loads(paths["semantic"].read_text(encoding="utf-8")); groups = json.loads(paths["groups"].read_text(encoding="utf-8")); group_meta = json.loads(paths["group_meta"].read_text(encoding="utf-8")); calibration = json.loads(paths["calibration"].read_text(encoding="utf-8")); group_meta_before = copy.deepcopy(group_meta); groups_before = copy.deepcopy(groups)
    content_before = {name: content_sha256(data) for name, data in (("library", library), ("band", band), ("semantic", semantic))}
    source_change_id = vc_export["history"][-1].get("change_id")
    if not isinstance(source_change_id, str) or not source_change_id: raise ValueError("missing source change_id")
    for data, name in ((library, "library"), (band, "band"), (semantic, "semantic")):
        validate_version_history_chain(data, name)
        history = (data.get("version_control") or {}).get("history", [])
        if history and content_before[name] != history[-1].get("new_sha256"):
            raise ValueError(f"current {name} content does not match the last version-control parent hash")
        for history_entry in history:
            if history_entry.get("source_sample") == entry and history_entry.get("source_change_id") == source_change_id and history_entry.get("source_export_revision") == vc_export["revision"]:
                raise ValueError("this exported verdict revision has already been applied")
        applied_revisions = [h.get("source_export_revision", 0) for h in history if h.get("source_sample") == entry]
        if applied_revisions and vc_export["revision"] <= max(applied_revisions):
            raise ValueError("stale or out-of-order exported verdict revision")
    sentences_before = copy.deepcopy(sample["sentences"])
    # Baseline hash must be taken BEFORE any new sentences are appended.
    sample_before_for_baseline = copy.deepcopy(sample)
    sentence_edits = validate_sentence_edits(verdict, sample, schema_version)
    # Append-only corpus integration: new source sentences are added without
    # touching existing ones (SAMPLE_DESCRIPTION supplements, etc.).
    new_sentences = verdict.get("new_sentences") or []
    new_sentence_provenance = []
    if new_sentences:
        if schema_version != 3:
            raise ValueError("new_sentences require schema_version=3")
        if not isinstance(new_sentences, list):
            raise ValueError("new_sentences must be a list")
        existing_ids = {sentence["id"] for sentence in sample["sentences"]}
        for record in new_sentences:
            sid = record.get("id") if isinstance(record, dict) else None
            text_value = record.get("text") if isinstance(record, dict) else None
            if not isinstance(sid, str) or not sid.strip() or not isinstance(text_value, str) or not text_value.strip():
                raise ValueError("each new sentence needs a non-empty id and text")
            if sid in existing_ids:
                raise ValueError(f"duplicate sentence id on {sid}")
            new_sentence_provenance.append(validate_new_sentence_provenance(record, verdict))
            existing_ids.add(sid)
            appended = {"id": sid, "text": text_value.strip()}
            if record.get("source_section"):
                appended["source_section"] = record["source_section"]
            sample["sentences"].append(appended)
    original = paths["card"].read_text(encoding="utf-8"); handles = json_variable(original, "HANDLES"); spectra = json_variable(original, "SPECTRA"); bounds = json_variable(original, "BOUNDS"); fingerprints_before = {(s["entry"], f["uid"]): copy.deepcopy(f.get("spectral_fingerprint")) for s in library["samples"] for f in s["features"]}
    for sid, change in sentence_edits.items():
        sentence = next(sentence for sentence in sample["sentences"] if sentence["id"] == sid)
        sentence["text"] = change["after"]
        band, mirror_count = replace_text_everywhere(band, change["before"], change["after"])
        if mirror_count < 1:
            raise ValueError(f"band knowledge-base mirror is missing sentence {sid}")
    new_feature_records = verdict.get("new_features") or []
    if new_feature_records and schema_version != 3:
        raise ValueError("new feature creation requires schema_version=3")
    created_features, created_handles, new_feature_uids = create_new_features(new_feature_records, sample, spectra)
    new_feature_uid_set = set(new_feature_uids)
    if created_features:
        sample["features"].extend(copy.deepcopy(created_features))
        semantic["entries"].extend(copy.deepcopy(created_features))
        band["expert_entries"].extend(copy.deepcopy(created_features))
        handles.update(created_handles)
    features = {f["uid"]: f for f in sample["features"]}
    sample_features_before = copy.deepcopy(features)
    if len(features) != len(sample["features"]): raise ValueError("duplicate feature UID within sample")
    mirror_key, semantic_map, band_map = mirror_maps(entry, features, semantic, band)
    semantic_mirror_before = {uid: copy.deepcopy(semantic_map[mirror_key(feature)]) for uid, feature in features.items()}
    band_mirror_before = {uid: copy.deepcopy(band_map[mirror_key(feature)]) for uid, feature in features.items()}
    for uid in new_feature_uid_set:
        semantic_mirror_before[uid] = None
        band_mirror_before[uid] = None
    # Keep disabled until the paired 415-card UI migration is authorized and deployed.
    # Otherwise old embedded scripts would miss synthesized current_endpoints.
    FEATURE_REGION_DERIVATION_ENABLED = True
    derived_region_handles = ensure_feature_region_handles(sample, handles, spectra) if FEATURE_REGION_DERIVATION_ENABLED else []
    derived_peak_handles = ensure_peak_handles(sample, handles, spectra)
    derived_edge_handles = ensure_edge_handles(sample, handles, spectra)
    derived_other_handles = ensure_other_interval_handles(sample, handles, spectra)
    handles_before = copy.deepcopy(handles)
    deleted_snapshots = {}
    deleted_mirror_snapshots = {}
    deletion_cluster_results = []
    if schema_version == 3:
        baseline = verdict.get("baseline") or {}
        latest_source_ids = [h["change_id"] for h in library["version_control"]["history"] if h.get("source_sample") == entry]
        latest_source_id = latest_source_ids[-1] if latest_source_ids else None
        if baseline.get("source_change_id") != latest_source_id:
            raise ValueError("stale sample source-change baseline")
        if baseline.get("sample_sha256") != sample_sha256(sample_before_for_baseline) or baseline.get("card_payload_sha256") != card_payload_sha256(original):
            raise ValueError("stale sample or card payload baseline")
    journal = None
    if journal_path.exists():
        journal = json.loads(journal_path.read_text(encoding="utf-8")); validate_journal(journal)
    ratio_pairs = {frozenset(part.get("source_uid") for part in ((f.get("spectral_fingerprint", {}).get("parts") or (f.get("spectral_fingerprint", {}).get("disabled_from") or {}).get("parts") or [])) if part.get("source_uid")) for f in sample["features"] if f["feature_type"] == "ratio"}
    ratio_component_uids = set().union(*ratio_pairs) if ratio_pairs else set()
    modified = verdict.get("modified_endpoints") or {}; current = verdict.get("current_endpoints") or {}; manual = verdict.get("manual_endpoints") or {}; exported_fp = verdict.get("feature_fingerprints") or {}; edits = verdict.get("feature_edits") or {}; adjudications = verdict.get("feature_adjudications") or {}; taxonomy = verdict.get("taxonomy_edits") or {}; structure = verdict.get("structure_edits") or {}; centers = verdict.get("center_edits") or {}; deletions = verdict.get("delete_features") or {}; restore_features = verdict.get("restore_features") or {}; restore_mirrors = verdict.get("restore_mirrors") or {}; restore_clusters = verdict.get("restore_clusters") or []; base = args.usgs / "ASCIIdata/ASCIIdata_splib07a"
    manual_handle_creations = set()
    manual_fingerprint_types = {"band", "feature_region", "peak", "edge", "transmission_edge", "inflection", "upturn", "downturn", "flat_region", "saturation", "reflectance_feature"}
    for uid, endpoint in modified.items():
        if uid in handles or uid not in features or not gates.human_priority:
            continue
        feature = features[uid]
        if feature.get("feature_type") not in manual_fingerprint_types or feature.get("status") == "no_spectrum_coverage":
            continue
        endpoint_before = endpoint.get("before") or {}
        if endpoint_before.get("L") is not None or endpoint_before.get("R") is not None or endpoint.get("draggable") is not True:
            raise ValueError(f"manual fingerprint handle creation requires null before endpoints on {uid}")
        curve_index = endpoint.get("curve")
        if not isinstance(curve_index, int) or isinstance(curve_index, bool) or not 0 <= curve_index < len(spectra) or not spectra[curve_index].get("record"):
            raise ValueError(f"manual fingerprint creation requires an official reference curve on {uid}")
        handles[uid] = {"curve": curve_index, "L": endpoint.get("L"), "R": endpoint.get("R"),
                        "wl": feature.get("wavelength") or ((endpoint.get("L") + endpoint.get("R")) / 2),
                        "draggable": True, "status": feature.get("status"), "manual_adjudication_created": True}
        manual_handle_creations.add(uid)
    if (restore_features or restore_mirrors or restore_clusters) and (verdict.get("operation") != "revert" or journal is None):
        raise ValueError("historical feature/cluster snapshots are accepted only for journal-verified forward reverts")
    if restore_features:
        sample_events = [event for event in journal["events"] if event.get("sample") == entry and event.get("event_type") == "adjudication"]
        if not sample_events or sample_events[-1]["event_id"] != verdict.get("revert_of"):
            raise ValueError("forward revert target is not the sample's latest journal event")
        snapshots = (sample_events[-1].get("changes") or {}).get("feature_snapshots") or {}
        for uid, snapshot in restore_features.items():
            if snapshot is None:
                raise ValueError(f"revert of user-created feature {uid} requires a deletion workflow and is not supported")
            if uid not in snapshots or snapshot != snapshots[uid].get("before") or sample_features_before.get(uid) != snapshots[uid].get("after"):
                raise ValueError(f"unverified historical feature snapshot on {uid}")
        expected_mirrors = (sample_events[-1].get("changes") or {}).get("mirror_snapshots") or {}
        if set(restore_mirrors) != set(restore_features):
            raise ValueError("forward revert mirror snapshots do not cover exactly the affected features")
        for uid, mirrors in restore_mirrors.items():
            key = mirror_key(features[uid])
            if uid not in expected_mirrors or mirrors != expected_mirrors[uid].get("before"):
                raise ValueError(f"unverified historical mirror snapshot on {uid}")
            if semantic_mirror_before[uid] != expected_mirrors[uid]["after"]["semantic"] or band_mirror_before[uid] != expected_mirrors[uid]["after"]["band"]:
                raise ValueError(f"current mirror differs from the event after-state on {uid}")
        expected_clusters = (sample_events[-1].get("changes") or {}).get("cluster_snapshots") or []
        expected_by_key = {(item["group"], item["center"], item["uid"]): item for item in expected_clusters}
        for item in restore_clusters:
            key = (item.get("group"), item.get("center"), item.get("uid"))
            if key not in expected_by_key or item.get("before") != expected_by_key[key].get("before"):
                raise ValueError(f"unverified historical cluster snapshot on {key}")
    if schema_version == 2 and not modified and not edits: raise ValueError("verdict contains no endpoint or semantic changes")
    if schema_version == 3:
        validate_v3_review(verdict, sample, modified, edits)
        deleted_snapshots = {}
        deleted_mirror_snapshots = {}
        deletion_cluster_results = []
        if deletions:
            if verdict.get("operation") != "delete_features" or not verdict["review"]["rationale"].strip():
                raise ValueError("feature deletion requires delete_features operation and a non-empty rationale")
            for uid in sorted(deletions):
                confirmation = deletions[uid]
                if not isinstance(confirmation, dict) or not isinstance(confirmation.get("confirmed_at"), str):
                    raise ValueError(f"missing deletion confirmation on {uid}")
                try:
                    datetime.fromisoformat(confirmation["confirmed_at"].replace("Z", "+00:00"))
                except ValueError:
                    raise ValueError(f"invalid deletion confirmation timestamp on {uid}") from None
                if uid not in features or uid in new_feature_uid_set:
                    raise ValueError(f"cannot delete unknown or newly created UID in the same transaction: {uid}")
                if uid in set(modified) | set(edits) | set(taxonomy) | set(structure) | set(centers) | set(restore_features) | set(verdict.get("availability_changes") or {}):
                    raise ValueError(f"deletion overlaps another edit on {uid}")
                for other in features.values():
                    if other["uid"] == uid or other["uid"] in deletions:
                        continue
                    other_components = ((structure.get(other["uid"]) or {}).get("after") or {}).get("component_uids", other.get("component_uids") or [])
                    if uid in other_components or other.get("parent_uid") == uid:
                        raise ValueError(f"cannot delete {uid}: referenced by {other['uid']} component/parent structure")
                    fingerprint = other.get("spectral_fingerprint") or {}
                    parts = (fingerprint.get("parts") or []) + ((fingerprint.get("disabled_from") or {}).get("parts") or [])
                    if any(part.get("source_uid") == uid for part in parts):
                        raise ValueError(f"cannot delete {uid}: referenced by ratio/fingerprint {other['uid']}")
                snapshot = copy.deepcopy(features[uid])
                deleted_snapshots[uid] = snapshot
                key = mirror_key(snapshot)
                deleted_mirror_snapshots[uid] = {"semantic": copy.deepcopy(semantic_map[key]), "band": copy.deepcopy(band_map[key])}
                archived = copy.deepcopy(snapshot)
                archived["deletion"] = {"deleted_at": applied_at, "reason": verdict["review"]["rationale"], "source_export_change_id": source_change_id}
                sample.setdefault("deleted_features", []).append(archived)
                sample["features"] = [feature for feature in sample["features"] if feature["uid"] != uid]
                semantic["entries"] = [feature for feature in semantic["entries"] if not (feature["entry"] == entry and feature.get("uid") == uid)]
                band["expert_entries"] = [feature for feature in band["expert_entries"] if not (feature["entry"] == entry and feature.get("uid") == uid)]
                handles.pop(uid, None)
                del features[uid]
            for group_name, data in groups.items():
                for cluster in list(data["features"]):
                    if entry not in cluster.get("entries", []):
                        continue
                    deleted_member = any(feature["uid"] in deletions and feature.get("status") == "ok" and feature.get("feature_type") == "band" and feature.get("polarity") == "present" and group_name in feature.get("groups", []) and isinstance(feature.get("wavelength"), (int, float)) and abs(feature["wavelength"] - cluster["center"]) <= 0.02 for feature in deleted_snapshots.values())
                    if not deleted_member:
                        continue
                    remaining = [feature for feature in semantic["entries"] if feature["entry"] == entry and group_name in feature.get("groups", []) and feature["status"] == "ok" and feature["feature_type"] == "band" and feature.get("polarity") == "present" and isinstance(feature.get("wavelength"), (int, float)) and abs(feature["wavelength"] - cluster["center"]) <= 0.02]
                    if remaining:
                        continue
                    before_cluster = copy.deepcopy(cluster)
                    cluster["entries"].remove(entry)
                    recompute_cluster(group_name, cluster, semantic["entries"])
                    if not cluster["entries"] and cluster["n"] == 0:
                        data["features"].remove(cluster)
                        after_cluster = None
                    else:
                        after_cluster = copy.deepcopy(cluster)
                    deletion_cluster_results.append({"group": group_name, "center": before_cluster["center"], "deleted_uids": sorted(deletions), "before": before_cluster, "after": after_cluster})
        current_adjudications = verdict.get("current_adjudications")
        if not isinstance(current_adjudications, dict) or set(current_adjudications) != set(features):
            raise ValueError("current_adjudications must cover exactly the sample features")
        if not set(adjudications).issubset(features):
            raise ValueError("feature adjudication on unknown UID")
        if not isinstance(taxonomy, dict) or not set(taxonomy).issubset(features):
            raise ValueError("taxonomy edit on unknown UID")
        for uid, change in taxonomy.items():
            feature = features[uid]
            if uid in new_feature_uid_set or ((feature.get("creation") or {}).get("source") != "user_created" and uid not in structure):
                raise ValueError(f"structured taxonomy editing requires a user-created feature or explicit component-structure adjudication on {uid}")
            if not isinstance(change, dict) or set(change) != {"before", "after"} or not isinstance(change["before"], dict) or not isinstance(change["after"], dict):
                raise ValueError(f"invalid taxonomy edit on {uid}")
            before_taxonomy = taxonomy_from_feature(feature)
            if change["before"] != before_taxonomy:
                raise ValueError(f"stale taxonomy baseline on {uid}")
            after = change["after"]
            if set(after) != set(TAXONOMY_FIELDS):
                raise ValueError(f"incomplete taxonomy edit on {uid}")
            change["before"] = before_taxonomy
            change["after"] = validate_taxonomy(after.get("attributions"), after.get("attribution_modes"), after.get("origin_classes"), after.get("clark_origin_classes"))
        structure_fields = {"feature_type", "component_uids", "component_roles", "relation", "shape_notes"}
        if not isinstance(structure, dict) or not set(structure).issubset(features):
            raise ValueError("structure edit on unknown UID")
        for uid, change in structure.items():
            feature = features[uid]
            if feature.get("feature_type") not in {"band", "feature_region"}:
                raise ValueError(f"component structure editing requires a band/feature_region on {uid}")
            if not isinstance(change, dict) or set(change) != {"before", "after"}:
                raise ValueError(f"invalid structure edit on {uid}")
            before_expected = {field: copy.deepcopy(feature.get(field)) for field in structure_fields}
            if change.get("before") != before_expected or not isinstance(change.get("after"), dict) or set(change["after"]) != structure_fields:
                raise ValueError(f"stale or incomplete structure baseline on {uid}")
            after = change["after"]
            if after.get("feature_type") != "feature_region":
                raise ValueError(f"component structure must resolve to feature_region on {uid}")
            components = after.get("component_uids")
            if not isinstance(components, list) or not components or any(not isinstance(value, str) for value in components) or len(set(components)) != len(components) or uid in components:
                raise ValueError(f"invalid component UID list on {uid}")
            if any(value not in features or features[value].get("feature_type") not in {"band", "feature_region"} for value in components):
                raise ValueError(f"component must be an existing native band/feature_region on {uid}")
            roles = after.get("component_roles")
            if not isinstance(roles, dict) or set(roles) != set(components) or any(not isinstance(value, str) or not value.strip() or len(value) > 100 for value in roles.values()):
                raise ValueError(f"component_roles must cover exactly the component UIDs on {uid}")
            if (len(components) >= 2 and after.get("relation") == "spectral_coupling" and after.get("shape_notes") == ["complex"]) or (len(components) == 1 and after.get("relation") is None and after.get("shape_notes") == []):
                pass
            else:
                raise ValueError(f"component structure requires >=2 coupled components with complex morphology, or one component with no coupling label on {uid}")
        if not isinstance(centers, dict) or not set(centers).issubset(modified):
            raise ValueError("center edits require official endpoint recomputation")
        for uid, change in centers.items():
            feature = features[uid]
            if verdict.get("operation") not in {"triplet_structure_adjudication", "composite_structure_adjudication", "adaptive_center_refinement"} or feature.get("feature_type") not in CENTER_EDIT_FEATURES:
                raise ValueError(f"center edits require an adjudicated native centered feature on {uid}")
            gates.scientific((feature.get("creation") or {}).get("source") == "user_created" or verdict.get("operation") == "adaptive_center_refinement", f"center edits on non-user-created band on {uid}")
            if not isinstance(change, dict) or set(change) != {"before", "after"} or change.get("before") != feature.get("wavelength"):
                raise ValueError(f"stale feature-center baseline on {uid}")
            center = change.get("after")
            target_interval = modified.get(uid) or {}
            target_left = target_interval.get("L", handles[uid]["L"])
            target_right = target_interval.get("R", handles[uid]["R"])
            if not isinstance(center, (int, float)) or isinstance(center, bool) or not np.isfinite(center) or uid not in handles or not target_left < center < target_right:
                raise ValueError(f"adjudicated feature center must lie strictly inside the transaction target endpoints on {uid}")
            feature["wavelength"] = center
            handles[uid]["wl"] = center
            key = mirror_key(feature)
            semantic_map[key]["wavelength"] = center
            band_map[key]["wavelength"] = center
    elif taxonomy or structure or centers:
        raise ValueError("structured taxonomy/component/center editing requires schema_version=3")
    for uid, change in structure.items():
        next_type = change["after"].get("feature_type")
        if next_type and next_type != features[uid].get("feature_type"):
            features[uid]["feature_type"] = next_type
            key = mirror_key(features[uid])
            semantic_map[key]["feature_type"] = next_type
            band_map[key]["feature_type"] = next_type
    if verdict.get("operation") == "approve_user_created_geometry":
        if not modified or new_feature_uid_set:
            raise ValueError("geometry approval requires existing user-created endpoint targets")
        for uid in modified:
            feature = features[uid]
            if feature["feature_type"] not in {"band", "feature_region"} or feature["status"] != "geometry_unresolved" or feature.get("vector"):
                raise ValueError(f"geometry approval requires an unresolved empty-vector band/region on {uid}")
            if (feature.get("creation") or {}).get("source") != "user_created" or (feature.get("spectral_fingerprint") or {}).get("status") != "recorded":
                raise ValueError(f"geometry approval requires a user-created recorded fingerprint on {uid}")
            feature["status"] = "ok"
            feature["reason"] = "user_created; official geometry validated"
            feature["creation"] = {**(feature.get("creation") or {}), "status": "official_geometry_validated"}
            key = mirror_key(feature)
            for mirror in (semantic_map[key], band_map[key]):
                mirror["status"] = feature["status"]
                mirror["reason"] = feature["reason"]
                mirror["creation"] = copy.deepcopy(feature["creation"])
    availability = verdict.get("fingerprint_availability")
    if availability is None:
        availability = {uid: fingerprint_available(feature, handles.get(uid)) for uid, feature in features.items()}
    if not isinstance(availability, dict) or set(availability) != set(features) or any(not isinstance(value, bool) for value in availability.values()):
        raise ValueError("fingerprint_availability must cover exactly the sample features with boolean values")
    availability_changes = verdict.get("availability_changes") or {}
    if not isinstance(availability_changes, dict) or not set(availability_changes).issubset(features):
        raise ValueError("fingerprint availability change on unknown UID")
    availability_before = {uid: fingerprint_available(feature, handles_before.get(uid)) for uid, feature in features.items()}
    try:
        card_availability = json_variable(original, "FINGERPRINT_AVAILABILITY")
    except ValueError:
        card_availability = {}
    availability_surface_repairs = [uid for uid in features if availability[uid] != card_availability.get(uid, availability_before[uid])]
    rebased_availability_changes = {}
    dropped_availability_noops = []
    for uid, change in availability_changes.items():
        if not isinstance(change, dict) or not isinstance(change.get("before"), bool) or not isinstance(change.get("after"), bool):
            raise ValueError(f"invalid fingerprint availability change on {uid}")
        if uid in new_feature_uid_set:
            if change["after"] != availability[uid]:
                raise ValueError(f"new feature availability payload disagreement on {uid}")
            rebased_availability_changes[uid] = change
            continue
        if change["before"] == availability_before[uid] and change["after"] == availability[uid]:
            rebased_availability_changes[uid] = change
            continue
        if change["after"] == availability_before[uid] and availability[uid] == availability_before[uid]:
            dropped_availability_noops.append(uid)
            continue
        raise ValueError(f"stale fingerprint availability change on {uid}")
    if dropped_availability_noops and not rebased_availability_changes and not availability_surface_repairs and not (modified or edits or new_feature_records or taxonomy or structure or centers or deletions or adjudications):
        raise ValueError("fingerprint availability already matches current production on " + ", ".join(sorted(dropped_availability_noops)) + "; no new content to apply")
    availability_changes = rebased_availability_changes
    availability_uids = {uid for uid in availability_changes if features[uid]["feature_type"] in manual_fingerprint_types}
    availability_created_uids = set()
    unsupported_availability = set(availability_changes) - availability_uids - {feature["uid"] for feature in sample["features"] if feature["feature_type"] == "ratio"}
    if unsupported_availability:
        raise ValueError("fingerprint availability toggle supports only registered non-ratio feature types and dependent ratios")
    for uid in sorted(availability_uids):
        feature = features[uid]
        set_fingerprint_available(feature, availability[uid])
        if uid not in handles:
            endpoint = current.get(uid) or {}
            if not isinstance(endpoint.get("L"), (int, float)) or not isinstance(endpoint.get("R"), (int, float)):
                raise ValueError(f"missing endpoints for enabled fingerprint on {uid}")
            availability_created_uids.add(uid)
            handles[uid] = {"curve": endpoint.get("curve", 0), "L": endpoint["L"], "R": endpoint["R"], "wl": feature.get("wavelength") or (endpoint["L"] + endpoint["R"]) / 2, "draggable": True, "status": feature["status"]}
        if uid not in modified:
            endpoint = copy.deepcopy(current[uid])
            endpoint["before"] = {"L": handles[uid]["L"], "R": handles[uid]["R"], "curve": handles[uid]["curve"], "sensor": spectra[handles[uid]["curve"]].get("sensor"), "record": spectra[handles[uid]["curve"]].get("record")}
            modified[uid] = endpoint
    capabilities = endpoint_capabilities(sample, handles)
    for uid in new_feature_uid_set:
        capabilities[uid] = {"editable": True, "reason": "provisional_geometry" if features[uid]["status"] == "geometry_unresolved" else ""}
    if verdict.get("operation") == "approve_user_created_geometry":
        for uid in modified:
            capabilities[uid] = {"editable": True, "reason": "pending_official_validation"}
    for uid in sorted(availability_uids):
        capabilities[uid] = {"editable": availability[uid], "reason": "" if availability[uid] else "disabled_by_user"}
    if set(current) != set(handles): raise ValueError("exported current_endpoints do not cover exactly the card HANDLES")
    for uid, handle in handles.items():
        if uid in modified: continue
        endpoint = current[uid]
        curve = spectra[handle["curve"]]
        if endpoint.get("L") != handle["L"] or endpoint.get("R") != handle["R"] or endpoint.get("curve") != handle["curve"] or endpoint.get("status") != handle.get("status") or endpoint.get("sensor") != curve.get("sensor") or endpoint.get("record", curve.get("record")) != curve.get("record"):
            raise ValueError(f"stale unmodified endpoint baseline on {uid}")
    vectors, trends, changes, source_provenance, reference_sources, excluded_reference_vectors = {}, {}, {}, {}, {}, {}
    provisional_vectors = {}
    adaptive_center_updates = {}
    ratio_component_migrations = {}
    for uid, endpoint in sorted(modified.items()):
        if uid not in features or uid not in handles: raise ValueError(f"unsupported new or missing handle: {uid}")
        feature = features[uid]; h = handles[uid]
        left, right = endpoint.get("L"), endpoint.get("R"); curve_index = endpoint.get("curve", h["curve"])
        reference_curve = spectra[curve_index] if isinstance(curve_index, int) and 0 <= curve_index < len(spectra) else {}
        reference_only = curve_index != h["curve"] and left == h.get("L") and right == h.get("R")
        manual_override = gates.human_priority and endpoint.get("draggable") is True and ((feature.get("spectral_fingerprint") or {}).get("status") == "recorded" or uid in manual_handle_creations)
        creation_without_baseline = uid in new_feature_uid_set or uid in availability_created_uids or uid in manual_handle_creations
        if uid not in availability_uids and not capabilities.get(uid, {}).get("editable") and not (reference_only and reference_curve_change_allowed(feature, h, reference_curve)) and not manual_override:
            raise ValueError(f"endpoint editing is not supported on {uid}: {capabilities.get(uid, {}).get('reason')}")
        before_endpoint = endpoint.get("before")
        if schema_version == 3 and not creation_without_baseline and (
            not isinstance(before_endpoint, dict)
            or before_endpoint.get("L") != h.get("L")
            or before_endpoint.get("R") != h.get("R")
        ):
            raise ValueError(f"stale modified endpoint baseline on {uid}")
        if not creation_without_baseline and before_endpoint is not None and (before_endpoint.get("L") != h.get("L") or before_endpoint.get("R") != h.get("R")):
            raise ValueError(f"stale modified endpoint baseline on {uid}")
        if schema_version == 3 and not creation_without_baseline and before_endpoint is not None:
            baseline_curve = spectra[h["curve"]]
            for field, expected in (("curve", h["curve"]), ("sensor", baseline_curve.get("sensor")), ("record", baseline_curve.get("record"))):
                if before_endpoint.get(field, expected) != expected:
                    raise ValueError(f"stale modified reference baseline on {uid}: {field}")
        for other in (current, manual):
            if uid in other and (other[uid].get("L") != endpoint.get("L") or other[uid].get("R") != endpoint.get("R") or other[uid].get("curve", endpoint.get("curve")) != endpoint.get("curve") or other[uid].get("record", endpoint.get("record")) != endpoint.get("record")): raise ValueError(f"endpoint disagreement on {uid}")
        if not isinstance(curve_index, int) or not 0 <= curve_index < len(spectra): raise ValueError(f"invalid curve on {uid}")
        curve = spectra[curve_index]; x, y = curve["x"], curve["y"]
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) and np.isfinite(v) for v in (left, right)) or not left < right or left < x[0] or right > x[-1] or nearest(x, left) >= nearest(x, right): raise ValueError(f"invalid endpoint interval on {uid}")
        if endpoint.get("sensor") and endpoint["sensor"] != curve.get("sensor"): raise ValueError(f"sensor mismatch on {uid}")
        if endpoint.get("record") and curve.get("record") and endpoint["record"] != curve["record"]: raise ValueError(f"record mismatch on {uid}")
        if curve_index != h["curve"] and not curve.get("record"): raise ValueError(f"reference curve has no verified official record on {uid}")
        if endpoint.get("status") and uid not in availability_uids and endpoint["status"] != feature["status"] and not (verdict.get("operation") == "approve_user_created_geometry" and endpoint["status"] == "geometry_unresolved" and feature["status"] == "ok"): raise ValueError(f"status mismatch on {uid}")
        if feature["status"] == "no_spectrum_coverage": raise ValueError(f"cannot edit endpoints without coverage on {uid}")
        if feature["feature_type"] not in manual_fingerprint_types: raise ValueError(f"unsupported feature_type for endpoint import: {feature['feature_type']}")
        source = feature.get("source") or {}; sensor = endpoint.get("sensor") or curve.get("sensor") or source.get("sensor")
        if sensor not in AXES: raise ValueError(f"unsupported official sensor on {uid}: {sensor}")
        official_x = numeric_values(base / AXES[sensor]); record = endpoint.get("record") or curve.get("record") or source.get("record")
        if not record: raise ValueError(f"missing official record on {uid}")
        matches = [p for p in base.rglob(record) if "errorbars" not in p.parts]
        if len(matches) != 1: raise ValueError(f"official record match count on {uid}: {len(matches)}")
        official_y = numeric_values(matches[0])
        if len(official_x) != len(official_y): raise ValueError(f"official axis/data length mismatch on {uid}")
        valid_pairs = [(xv, yv) for xv, yv in zip(official_x, official_y) if np.isfinite(xv) and np.isfinite(yv) and yv > -1e30]
        if len(valid_pairs) < 2: raise ValueError(f"official record has no usable samples on {uid}")
        official_x, official_y = [item[0] for item in valid_pairs], [item[1] for item in valid_pairs]
        valid = list(range(len(official_y)))
        reference_sources[uid] = {"record": record, "meta_html": curve.get("meta_html") or Path(record).with_suffix(".html").name, "sensor": sensor, "measurement": endpoint.get("measurement") or curve.get("measurement") or source.get("measurement") or Path(record).stem.rsplit("_", 1)[-1], "wavelength_range": [official_x[valid[0]], official_x[valid[-1]]]}
        center_tolerance = adjudicated_center_tolerance(endpoint, current[uid], h) if feature["feature_type"] in {"band", "peak"} else None
        if feature["feature_type"] == "peak" and not any("center_tolerance" in candidate for candidate in (endpoint, current[uid], h)):
            center_tolerance = 0.03
        if "center_tolerance" in endpoint or "center_tolerance" in current[uid] or "center_tolerance" in h:
            if center_tolerance is None:
                h.pop("center_tolerance", None)
            else:
                h["center_tolerance"] = center_tolerance
        source_provenance[uid] = {
            "axis": AXES[sensor],
            "axis_sha256": sha(base / AXES[sensor]),
            "record": str(matches[0].relative_to(base)),
            "record_sha256": sha(matches[0]),
            "geometry_algorithm": "fingerprint_truncated_CR_shoulder_morphology_v1" if feature.get("geometry_profile") == "fingerprint_truncated_CR_shoulder_morphology_v1" else "fingerprint_endpoint_linear_CR_shoulder_morphology_v1" if feature.get("geometry_profile") in {"fingerprint_truncated_CR_shoulder_morphology_v1", "fingerprint_endpoint_linear_CR_shoulder_morphology_v1"} else "fingerprint_endpoint_linear_CR_peak_v1" if feature.get("geometry_profile") == "fingerprint_endpoint_linear_CR_peak_v1" else "B033_geometry.peak_geometry_endpoint_cr/v2_linear_endpoint_cr_max" if feature["feature_type"] == "peak" else "B033_geometry.band_geometry/v2_upper_hull" if feature["feature_type"] == "band" and (feature.get("vector") or {}).get("continuum_method") == "upper_hull_v1" else "B033_geometry.linear_endpoint_band_geometry/v2_linear_endpoint_ratio" if feature["feature_type"] == "band" else "B033_geometry.edge_transition_geometry/v2_outside_median_005" if feature["feature_type"] in EDGE_FEATURES else "trend_vector/v1",
            "center_tolerance": center_tolerance,
            "invalid_sentinel_policy": "drop_nonfinite_and_y_le_-1e30",
        }
        if feature["feature_type"] == "peak":
            try:
                if feature.get("geometry_profile") in {"fingerprint_truncated_CR_shoulder_morphology_v1", "fingerprint_endpoint_linear_CR_shoulder_morphology_v1"}:
                    vector = fingerprint_shoulder_geometry(official_x, official_y, feature["wavelength"], left, right)
                else:
                    vector = peak_geometry_endpoint_cr(official_x, official_y, feature["wavelength"], left, right)
            except ValueError as geometry_error:
                if not gates.human_priority:
                    raise
                gates.warnings.append(f"peak geometry computation failed on {uid}: {geometry_error}")
                vector = {}
            if feature["status"] in {"ok", "excluded_sample"}:
                if feature.get("geometry_profile") in {"fingerprint_truncated_CR_shoulder_morphology_v1", "fingerprint_endpoint_linear_CR_shoulder_morphology_v1"}:
                    gates.scientific(not vector or vector["cr_morphology_prominence"] > 0, f"shoulder CR morphology prominence must be positive on {uid}")
                    gates.scientific(not vector or not vector["cr_morphology_max_at_endpoint"], f"shoulder CR morphology maximum remains endpoint-limited on {uid}")
                else:
                    gates.scientific(not vector or abs(vector["peak_pos"] - feature["wavelength"]) <= center_tolerance, f"peak position does not resolve the stated peak center on {uid}")
                    gates.scientific(not vector or vector["prominence"] > 0, f"peak prominence must be positive on {uid}")
                if vector and feature.get("geometry_profile") != "fingerprint_endpoint_linear_CR_shoulder_morphology_v1":
                    vector["fingerprint_interval"] = [official_x[nearest(official_x, left)], official_x[nearest(official_x, right)]]
            else:
                if feature["status"] != "geometry_unresolved" or feature.get("vector"):
                    raise ValueError(f"endpoint import cannot clear or upgrade non-ok peak geometry on {uid}")
                vector = {}
            if feature["status"] == "excluded_sample":
                excluded_reference_vectors[uid] = vector
                vector = {}
            vectors[uid] = vector
            if vector:
                if feature.get("geometry_profile") in {"fingerprint_truncated_CR_shoulder_morphology_v1", "fingerprint_endpoint_linear_CR_shoulder_morphology_v1"}:
                    h.pop("bp", None)
                else:
                    h["bp"] = vector["peak_pos"]
        elif feature["feature_type"] == "band":
            try:
                vector = band_geometry_by_method(
                    official_x, official_y, feature["wavelength"], left, right,
                    (feature.get("vector") or {}).get("continuum_method"),
                )
            except ValueError as geometry_error:
                if not gates.human_priority:
                    raise
                gates.warnings.append(f"band geometry computation failed on {uid}: {geometry_error}")
                vector = {}
            adaptive_requested = verdict.get("operation") == "adaptive_center_refinement" or (endpoint.get("center_adaptive") is not False and (current.get(uid) or {}).get("center_adaptive") is not False and handles[uid].get("center_adaptive") is not False)
            if vector and adaptive_requested and (((feature.get("creation") or {}).get("source") == "user_created") or verdict.get("operation") == "adaptive_center_refinement"):
                requested_center = feature["wavelength"]
                official_center = vector["cr_band_pos"]
                duplicate = any(other_uid != uid and other.get("feature_type") == "band" and other.get("wavelength") == official_center for other_uid, other in features.items())
                if gates.scientific(not duplicate, f"adaptive CR minimum duplicates another stated band on {uid}"):
                    if uid in centers:
                        centers[uid].setdefault("requested_after", requested_center)
                        centers[uid]["after"] = official_center
                    feature["wavelength"] = official_center
                    handles[uid]["wl"] = official_center
                    key = mirror_key(feature)
                    semantic_map[key]["wavelength"] = official_center
                    band_map[key]["wavelength"] = official_center
                    vector["requested_center"] = requested_center
                    vector["center"] = official_center
                    vector["center_offset"] = 0.0
                    vector["center_offset_cr"] = 0.0
                    adaptive_center_updates[uid] = {"before": centers[uid]["before"] if uid in centers else requested_center, "requested_after": requested_center, "after": official_center}
                    source_provenance[uid]["center_refinement"] = "official_cr_minimum"
            if feature["status"] in {"ok", "excluded_sample"} and vector:
                if uid in ratio_component_uids and uid not in availability_uids:
                    old_cr = (feature.get("vector") or {}).get("cr_band_pos")
                    issue, migration = evaluate_ratio_component_cr_migration(feature, features, old_cr, vector["cr_band_pos"])
                    if issue:
                        gates.scientific(False, f"{issue} on {uid}")
                    elif migration:
                        ratio_component_migrations[uid] = migration
                else:
                    gates.scientific(abs(vector["cr_band_pos"] - feature["wavelength"]) <= center_tolerance, f"CR minimum does not resolve the stated band center on {uid}")
                if not left < feature["wavelength"] < right: raise ValueError(f"quoted center outside endpoints on {uid}")
                gates.scientific(vector["depth"] > 0 and vector["cr_depth"] > 0 and vector["endpoint_mean"] > 0, f"edited interval has non-positive band geometry on {uid}")
                gates.scientific(not vector.get("cr_at_endpoint"), f"CR minimum is at an endpoint on {uid}; the absorption is not bracketed")
                if uid not in ratio_component_uids:
                    own_error = abs(vector["cr_band_pos"] - feature["wavelength"])
                    nearest_other = min((abs(vector["cr_band_pos"] - f["wavelength"]) for f in features.values() if f["uid"] != uid and f.get("feature_type") == "band"), default=None)
                    gates.scientific(nearest_other is None or nearest_other > center_tolerance or nearest_other >= own_error, f"cr_band_pos belongs to a neighboring stated band on {uid}")
            elif feature["status"] in {"ok", "excluded_sample"} and not vector:
                pass  # geometry computation already recorded as advisory warning
            else:
                if feature["status"] != "geometry_unresolved" or feature.get("vector"):
                    raise ValueError(f"endpoint import cannot clear or upgrade non-ok band geometry on {uid}")
                if (feature.get("creation") or {}).get("source") == "user_created":
                    provisional_vectors[uid] = copy.deepcopy(vector)
                vector = {}
            if feature["status"] == "excluded_sample":
                excluded_reference_vectors[uid] = vector
                vector = {}
            vectors[uid] = vector
            if vector: h["bp"] = vector["band_pos"]
        elif feature["feature_type"] in EDGE_FEATURES:
            try:
                vector = edge_transition_geometry(official_x, official_y, feature["wavelength"], left, right)
            except ValueError as geometry_error:
                if not gates.human_priority:
                    raise
                gates.warnings.append(f"edge geometry computation failed on {uid}: {geometry_error}")
                vector = {}
            gates.scientific(not vector.get("direction_competing_extreme"), f"edge dominant slope conflicts with platform direction on {uid}")
            if not left < feature["wavelength"] < right:
                raise ValueError(f"quoted center outside endpoints on {uid}")
            gates.scientific(bool(vector) and abs(vector["delta"]) > 0, f"edited edge interval has zero transition on {uid}")
            vectors[uid] = vector
            h.pop("bp", None)
        else:
            if uid not in new_feature_uid_set and uid not in availability_created_uids and uid not in manual_handle_creations and (feature.get("status") not in {"ok", "geometry_unresolved"}
                    or (feature.get("spectral_fingerprint") or {}).get("status") != "recorded"
                    or not (feature.get("spectral_fingerprint") or {}).get("parts")):
                raise ValueError(f"only recorded-fingerprint intervals support endpoint import on {uid}")
            official_left = official_x[nearest(official_x, left)]
            official_right = official_x[nearest(official_x, right)]
            trend = trend_vector(official_x, official_y, official_left, official_right); trends[uid] = trend; h.pop("bp", None)
        h.update({"L": left, "R": right, "curve": curve_index, "status": feature["status"]})
        old_parts = (feature.get("spectral_fingerprint") or {}).get("parts") or []
        part_role = "composite" if len(old_parts) == 1 and old_parts[0].get("role") == "composite" else "interval"
        part, error = make_part(feature, {"handles": handles, "spectra": spectra}, role=part_role)
        if error: raise ValueError(f"fingerprint failed on {uid}: {error}")
        if uid not in exported_fp: raise ValueError(f"missing exported fingerprint on edited endpoint {uid}")
        disabled = uid in availability_uids and not availability[uid]
        if disabled:
            if exported_fp[uid].get("status") != "unavailable" or exported_fp[uid].get("reason") != "disabled_by_user" or exported_fp[uid].get("parts"):
                raise ValueError(f"disabled fingerprint export is inconsistent on {uid}")
        elif uid in exported_fp:
            supplied = exported_fp[uid].get("parts") or []
            if len(supplied) != 1: raise ValueError(f"unexpected fingerprint part count on {uid}")
            expected = stripped_parts([part])
            actual = stripped_parts(supplied)
            if actual != expected: raise ValueError(f"exported fingerprint does not match recomputed interval on {uid}")
        old_fingerprint = feature.get("spectral_fingerprint") or {}
        old_hash = before["card"] if uid in new_feature_uid_set or uid in manual_handle_creations else old_fingerprint.get("source_card_sha256")
        if not isinstance(old_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", old_hash): raise ValueError(f"missing historical source-card hash on {uid}")
        if disabled:
            vectors[uid] = {}
            trends.pop(uid, None)
            h.pop("bp", None)
            changes[uid] = {"part": None, "old_hash": old_hash}
        else:
            changes[uid] = {"part": part, "old_hash": old_hash}
    reviewed_bands = [f for f in features.values() if f.get("feature_type") == "band" and f.get("status") == "ok" and f["uid"] in handles]
    for feature in reviewed_bands:
        for other in reviewed_bands:
            if feature["uid"] >= other["uid"] or feature["uid"] not in modified and other["uid"] not in modified: continue
            if frozenset((feature["uid"], other["uid"])) in ratio_pairs: continue
            a, b = handles[feature["uid"]], handles[other["uid"]]
            if a["curve"] != b["curve"] or min(a["R"], b["R"]) <= max(a["L"], b["L"]): continue
            va = vectors.get(feature["uid"], feature.get("vector") or {})
            vb = vectors.get(other["uid"], other.get("vector") or {})
            if va and vb and abs(va.get("band_pos", -1) - vb.get("band_pos", -2)) < 1e-6 and abs(va.get("cr_band_pos", -1) - vb.get("cr_band_pos", -2)) < 1e-6 and abs(feature["wavelength"] - other["wavelength"]) > 0.02:
                gates.scientific(False, f"edited bands collapse onto the same raw and CR minima: {feature['uid']} / {other['uid']}")
    for uid, fields in edits.items():
        if uid in new_feature_uid_set:
            continue
        if uid not in features: raise ValueError(f"semantic edit on unknown UID: {uid}")
        if not isinstance(fields, dict) or set(fields) - {"semantic", "computed_semantic", "sentence_ids"}: raise ValueError(f"unsupported edited fields on {uid}")
        for field, change in fields.items():
            if field == "sentence_ids":
                if not isinstance(change, dict) or not isinstance(change.get("before"), list) or not isinstance(change.get("after"), list): raise ValueError(f"invalid sentence_ids edit on {uid}")
                after_ids = change["after"]
                if any(not isinstance(value, str) for value in after_ids) or len(set(after_ids)) != len(after_ids): raise ValueError(f"invalid sentence_ids edit on {uid}")
                known_ids = {sentence["id"] for sentence in sample["sentences"]}
                if any(value not in known_ids for value in after_ids): raise ValueError(f"sentence_ids edit references unknown sentence on {uid}")
                if change["before"] != (features[uid].get("sentence_ids") or []): raise ValueError(f"stale sentence_ids edit on {uid}")
                continue
            if not isinstance(change, dict) or not isinstance(change.get("before"), str) or not isinstance(change.get("after"), str): raise ValueError(f"invalid semantic edit on {uid}.{field}")
            current_value = features[uid].get(field)
            if field == "semantic":
                narrative, suffix = split_attribution(current_value)
                current_value = narrative.strip()
                if schema_version == 3:
                    change["after"] = change["after"].strip()
                    if not change["after"] or change["after"] == current_value:
                        raise ValueError(f"empty or no-op semantic correction on {uid}")
                    if "[attribution:" in change["after"]:
                        raise ValueError(f"attribution changes require a separate structured operation on {uid}")
                    if suffix:
                        change["after"] = change["after"].rstrip() + " " + suffix.lstrip()
                elif suffix and "[attribution:" not in change["after"]:
                    change["after"] = change["after"].rstrip() + " " + suffix.lstrip()
            if change["before"] != current_value: raise ValueError(f"stale semantic edit on {uid}.{field}")
    for uid in sorted(set(modified) | set(edits) | set(taxonomy) | set(structure) | set(centers) | set(restore_features)):
        feature = features[uid]; key = mirror_key(feature); field_edits = edits.get(uid, {})
        if uid in trends:
            trend = trends[uid]; update = {"interval": [trend["start"], trend["end"]], "vector": trend, "computed_semantic": provisional_region_computed(trend) if feature.get("feature_type") == "feature_region" and (feature.get("creation") or {}).get("source") == "user_created" and feature["status"] == "geometry_unresolved" else interval_computed(feature, trend, features, (structure.get(uid) or {}).get("after")),
                                           "value_kind": "range_interval", "role": "range"}
            if "semantic" not in field_edits: update["semantic"] = region_semantic(feature["semantic"], trend)
        elif uid in modified:
            vector = vectors[uid]
            update = {"vector": vector}
            if uid in provisional_vectors: update["computed_semantic"] = provisional_band_computed(provisional_vectors[uid])
            if vector and "semantic" not in field_edits: update["semantic"] = replace_semantic_geometry(feature["semantic"], vector)
            if vector and "computed_semantic" not in field_edits:
                if feature["feature_type"] == "peak":
                    update["computed_semantic"] = peak_computed(vector)
                elif feature["feature_type"] == "band" and (uid in centers or uid in adaptive_center_updates or (feature.get("creation") or {}).get("source") == "user_created" and feature["status"] == "ok"):
                    update["computed_semantic"] = band_computed(vector)
                elif feature["feature_type"] == "edge":
                    update["computed_semantic"] = edge_computed(feature, vector)
                elif feature["feature_type"] in EDGE_FEATURES and uid in centers:
                    update["computed_semantic"] = replace_computed_center(feature["computed_semantic"], feature["wavelength"])
                else:
                    update["computed_semantic"] = replace_semantic_geometry(feature["computed_semantic"], vector)
            elif uid in centers and not vector and feature.get("status") == "geometry_unresolved":
                update["computed_semantic"] = f"band feature near {feature['wavelength']:g} microns"
        else:
            update = {}
        if "semantic" in field_edits: update["semantic"] = field_edits["semantic"]["after"]
        if "computed_semantic" in field_edits: update["computed_semantic"] = field_edits["computed_semantic"]["after"]
        if "sentence_ids" in field_edits: update["sentence_ids"] = list(field_edits["sentence_ids"]["after"])
        if uid in taxonomy:
            after_taxonomy = taxonomy[uid]["after"]
            for field in TAXONOMY_FIELDS:
                update[field] = copy.deepcopy(after_taxonomy[field])
            update["semantic"] = with_attribution(update.get("semantic", feature["semantic"]), after_taxonomy["attributions"])
        if uid in structure:
            for field in ("feature_type", "component_uids", "component_roles", "relation", "shape_notes"):
                update[field] = copy.deepcopy(structure[uid]["after"][field])
        disabled = uid in availability_uids and not availability[uid]
        if disabled:
            update["vector"] = {}
            update["computed_semantic"] = "fingerprint_unavailable"
            update["fingerprint_available"] = False
            update["spectral_fingerprint"] = {"status": "unavailable", "reason": "disabled_by_user", "source_card_sha256": changes[uid]["old_hash"], "parts": [], "disabled_from": copy.deepcopy(old_fingerprint)}
        elif uid in changes:
            update["fingerprint_available"] = True
            update["spectral_fingerprint"] = {"status": "recorded", "reason": "excluded_sample_reference_only" if feature.get("status") == "excluded_sample" else None, "source_card_sha256": changes[uid]["old_hash"], "parts": [changes[uid]["part"]]}
        if uid in reference_sources and feature.get("status") != "excluded_sample":
            update["source"] = reference_sources[uid]
        feature.update(copy.deepcopy(update)); semantic_map[key].update(copy.deepcopy(update))
        if uid in availability_uids:
            for field in ("status", "disabled_from_status", "disabled_from_computed_semantic", "fingerprint_available"):
                if field in feature:
                    semantic_map[key][field] = copy.deepcopy(feature[field])
                    band_map[key][field] = copy.deepcopy(feature[field])
                else:
                    semantic_map[key].pop(field, None)
                    band_map[key].pop(field, None)
        if "semantic" in update: band_map[key]["semantic"] = copy.deepcopy(update["semantic"])
        for field in ("feature_type", "interval", "vector", "computed_semantic", "source", "value_kind", "role") + TAXONOMY_FIELDS + ("component_uids", "component_roles", "relation", "shape_notes"):
            if field in update and (field in band_map[key] or field in TAXONOMY_FIELDS or field in {"feature_type", "component_uids", "component_roles", "relation", "shape_notes"} or uid in availability_uids or uid in new_feature_uid_set): band_map[key][field] = copy.deepcopy(update[field])
        if "role" in update and "roles" in band_map[key]: band_map[key]["roles"] = [update["role"]]
    ratio_uids = set()
    if modified:
        card_data = {"handles": handles, "spectra": spectra, "sha256": before["card"]}
        for ratio in sample["features"]:
            if ratio["feature_type"] != "ratio": continue
            old_parts = (ratio.get("spectral_fingerprint") or {}).get("parts") or ((ratio.get("spectral_fingerprint") or {}).get("disabled_from") or {}).get("parts") or []
            if not any(part.get("source_uid") in modified for part in old_parts): continue
            components_enabled = all(availability.get(part.get("source_uid"), fingerprint_available(features[part["source_uid"]], handles.get(part["source_uid"]))) for part in old_parts)
            key = mirror_key(ratio)
            if not components_enabled:
                set_fingerprint_available(ratio, False)
                availability[ratio["uid"]] = False
                update = {"status": ratio["status"], "vector": {}, "computed_semantic": "fingerprint_unavailable", "fingerprint_available": False,
                          "spectral_fingerprint": {"status": "unavailable", "reason": "disabled_by_user", "source_card_sha256": ratio["spectral_fingerprint"]["source_card_sha256"], "parts": [], "disabled_from": copy.deepcopy(ratio["spectral_fingerprint"])}}
                if exported_fp.get(ratio["uid"], {}).get("status") != "unavailable" or exported_fp[ratio["uid"]].get("parts"):
                    raise ValueError(f"disabled dependent ratio export is inconsistent on {ratio['uid']}")
            else:
                set_fingerprint_available(ratio, True)
                availability[ratio["uid"]] = True
                fingerprint = build_feature_fingerprint(ratio, sample["features"], card_data)
                if fingerprint["status"] != "recorded": raise ValueError(f"dependent ratio fingerprint failed on {ratio['uid']}")
                fingerprint["source_card_sha256"] = ratio["spectral_fingerprint"]["source_card_sha256"]
                if ratio["uid"] not in exported_fp or stripped_parts(exported_fp[ratio["uid"]].get("parts", [])) != stripped_parts(fingerprint["parts"]):
                    raise ValueError(f"exported dependent ratio fingerprint is stale on {ratio['uid']}")
                update = {"status": ratio["status"], "vector": copy.deepcopy(ratio.get("vector") or {}), "computed_semantic": ratio.get("computed_semantic") or "geometry_unresolved", "fingerprint_available": True, "spectral_fingerprint": fingerprint}
            for mirror in (ratio, semantic_map[key], band_map[key]):
                mirror.update(copy.deepcopy(update))
            for field in ("disabled_from_status", "disabled_from_computed_semantic"):
                for mirror in (ratio, semantic_map[key], band_map[key]):
                    if field in ratio:
                        mirror[field] = copy.deepcopy(ratio[field])
                    else:
                        mirror.pop(field, None)
            ratio_uids.add(ratio["uid"])
    if restore_features:
        if set(restore_features) != set(modified) | set(edits) | set(taxonomy) | set(structure) | set(centers) | set(restore_features) | ratio_uids:
            raise ValueError("forward revert snapshots do not cover exactly the affected features")
        for uid, snapshot in restore_features.items():
            feature = features[uid]; key = mirror_key(feature)
            feature.clear(); feature.update(copy.deepcopy(snapshot))
            for mirror, restored in ((semantic_map[key], restore_mirrors[uid]["semantic"]), (band_map[key], restore_mirrors[uid]["band"])):
                mirror.clear(); mirror.update(copy.deepcopy(restored))
            if uid in handles:
                handles[uid]["status"] = feature["status"]
                if feature["feature_type"] == "band" and (feature.get("vector") or {}).get("band_pos") is not None:
                    handles[uid]["bp"] = feature["vector"]["band_pos"]
                else:
                    handles[uid].pop("bp", None)
            availability[uid] = fingerprint_available(feature, handles.get(uid))
            availability_uids.add(uid)
    csv_fields, csv_rows = read_csv(paths["semantic_csv"])
    for uid in sorted(set(modified) | set(edits) | set(taxonomy) | set(structure) | set(centers) | set(restore_features)):
        feature = features[uid]
        if uid in new_feature_uid_set:
            row = blank_schema_row(csv_fields, features[uid])
            csv_rows.append(row)
            matches = [row]
        elif "uid" in csv_fields:
            matches = [r for r in csv_rows if r["entry"] == entry and r.get("uid") == uid]
        else:
            matches = [r for r in csv_rows if r["entry"] == entry and r["feature_type"] == feature["feature_type"] and r["wavelength"] and abs(float(r["wavelength"]) - feature["wavelength"]) < 1e-9]
        if len(matches) != 1: raise ValueError(f"semantic CSV identity is missing or ambiguous on {uid}: {len(matches)} rows; a UID-aware CSV migration is required")
        row = matches[0]
        if row["feature_type"] != feature["feature_type"] and row["feature_type"] != sample_features_before[uid]["feature_type"]:
            raise ValueError(f"semantic CSV UID/legacy identity mismatch on {uid}")
        row["feature_type"] = feature["feature_type"]
        if (row["wavelength"] == "") != (feature["wavelength"] is None):
            raise ValueError(f"semantic CSV UID/legacy identity mismatch on {uid}")
        row["semantic"] = feature["semantic"]
        if "wavelength" in row: row["wavelength"] = "" if feature.get("wavelength") is None else str(feature["wavelength"])
        if "computed_semantic" in csv_fields: row["computed_semantic"] = feature.get("computed_semantic", "")
        if "status" in row: row["status"] = feature["status"]
        if "reason" in row: row["reason"] = feature.get("reason", "")
        if "role" in row: row["role"] = feature.get("role", "")
        if "value_kind" in row: row["value_kind"] = feature.get("value_kind", "")
        if uid not in modified: continue
        feature_source = feature.get("source") or {}
        for column, key in (("record", "record"), ("sensor", "sensor"), ("measurement", "measurement")):
            if column in row and feature_source.get(key) is not None: row[column] = feature_source[key]
        if feature["feature_type"] == "feature_region":
            for column in set(BAND_CSV) | set(TREND_CSV):
                if column in row: row[column] = ""
        if uid in restore_features:
            vector = feature.get("vector") or {}
            columns = TREND_CSV if feature["feature_type"] == "feature_region" and vector.get("method") == "trend" else BAND_CSV
            for column in columns: row[column] = str(vector[column]) if vector.get(column) is not None else ""
        elif uid in trends:
            trend = trends[uid]
            for column in TREND_CSV: row[column] = str(trend[column])
        else:
            vector = vectors[uid]
            for column in BAND_CSV: row[column] = str(vector[column]) if vector.get(column) is not None else ""
        vector_for_csv = (feature.get("vector") or {}) if uid in restore_features else (trends[uid] if uid in trends else vectors[uid])
        for column in OTHER_VECTOR_CSV:
            if column in row: row[column] = str(vector_for_csv[column]) if vector_for_csv.get(column) is not None else ""
    for uid in sorted(deletions):
        matches = [row for row in csv_rows if row["entry"] == entry and row.get("uid") == uid]
        if len(matches) != 1:
            raise ValueError(f"deleted semantic CSV identity missing on {uid}")
        row = matches[0]
        row["status"] = "deleted"
        row["reason"] = "deleted_by_user"
    ledger_fields, ledger_rows = read_csv(paths["ledger"])
    ledger_map = {}
    for row in ledger_rows:
        key = (row["entry"], row["uid"])
        if key in ledger_map: raise ValueError(f"duplicate ledger identity: {key}")
        ledger_map[key] = row
    for uid in new_feature_uids:
        row = blank_schema_row(ledger_fields, features[uid])
        ledger_rows.append(row)
        ledger_map[(entry, uid)] = row
    verdict_note = {(r["entry"], r["uid"]): (r.get("verdict"), r.get("note")) for r in ledger_rows}
    adjudication_changes = {}
    if schema_version == 3:
        required_review_fields = {"reviewer", "reviewed_at", "review_confidence", "review_evidence", "source_change_id", "source_export_revision"}
        if not required_review_fields.issubset(ledger_fields):
            raise ValueError("ledger review schema is incomplete")
        review = verdict["review"]
        for uid, current_review in current_adjudications.items():
            row = ledger_map.get((entry, uid))
            if uid in adjudications:
                after_review = adjudications[uid].get("after") or {}
                if current_review.get("verdict", "pending") != after_review.get("verdict") or (current_review.get("rationale") or "") != (after_review.get("rationale") or ""):
                    raise ValueError(f"current/feature adjudication payload disagreement on {uid}")
                continue
            if row is None or (row.get("verdict") or "pending") != current_review.get("verdict", "pending"):
                raise ValueError(f"stale current adjudication baseline on {uid}")
        for uid, change in adjudications.items():
            if not isinstance(change, dict) or not isinstance(change.get("before"), dict) or not isinstance(change.get("after"), dict):
                raise ValueError(f"invalid feature adjudication on {uid}")
            before_review = change["before"]; after_review = change["after"]
            row = ledger_map.get((entry, uid))
            if row is None: raise ValueError(f"ledger identity is missing on {uid}")
            current_value = {"verdict": (row.get("verdict") or "pending"), "rationale": row.get("note") or ""}
            if before_review.get("verdict", "pending") != current_value["verdict"] or (before_review.get("rationale") or "") != current_value["rationale"]:
                raise ValueError(f"stale feature adjudication edit on {uid}")
            if after_review.get("verdict") not in {"pending", "agreed", "corrected", "excluded", "needs_review"}:
                raise ValueError(f"invalid feature adjudication status on {uid}")
            if uid in set(modified) | set(edits) | set(taxonomy) | set(structure) | set(centers) | set(restore_features) and after_review["verdict"] not in {"pending", "corrected"}:
                raise ValueError(f"content correction conflicts with feature adjudication on {uid}")
        targets = {}
        if verdict["verdict"] in {"agreed", "excluded", "needs_review"}:
            targets = {uid: {"verdict": verdict["verdict"], "rationale": review["rationale"]} for uid in features}
        for uid, change in adjudications.items():
            targets[uid] = {"verdict": change["after"]["verdict"], "rationale": change["after"].get("rationale") or review["rationale"]}
        for uid in sorted(set(modified) | set(edits) | set(taxonomy) | set(structure) | set(centers) | set(restore_features)):
            targets[uid] = {"verdict": "corrected", "rationale": (targets.get(uid) or {}).get("rationale") or review["rationale"]}
        for uid in sorted(targets):
            after_review = targets[uid]
            row = ledger_map.get((entry, uid))
            if row is None: raise ValueError(f"ledger identity is missing on {uid}")
            before_review = {"verdict": row.get("verdict") or "pending", "rationale": row.get("note") or ""}
            row.update({
                "verdict": after_review["verdict"],
                "note": after_review["rationale"],
                "reviewer": review["reviewer"],
                "reviewed_at": review["reviewed_at"],
                "review_confidence": review.get("confidence", "not_assessed"),
                "review_evidence": ";".join(review["evidence_refs"]),
                "source_change_id": source_change_id,
                "source_export_revision": str(vc_export["revision"]),
            })
            adjudication_changes[uid] = {"before": before_review, "after": after_review}
    for uid in sorted(set(modified) | set(edits) | set(taxonomy) | set(structure) | set(centers) | set(restore_features)):
        feature = features[uid]; row = ledger_map.get((entry, uid))
        if row is None: raise ValueError(f"ledger identity is missing on {uid}")
        row["expert_semantic"] = feature["semantic"]; row["computed_semantic"] = feature.get("computed_semantic", "")
        row["expert_attributions"] = "|".join(feature.get("attributions") or [])
        row["expert_origin_class"] = "|".join(feature.get("origin_classes") or [])
        row["clark_origin_class"] = "|".join(feature.get("clark_origin_classes") or [])
        row["status"] = feature["status"]; row["reason"] = feature.get("reason", "")
        row["feature_type"] = feature["feature_type"]
        row["wavelength"] = "" if feature.get("wavelength") is None else str(feature["wavelength"])
        row["role"] = feature.get("role", "")
        if "value_kind" in row: row["value_kind"] = feature.get("value_kind", "")
    for uid in sorted(deletions):
        row = ledger_map.get((entry, uid))
        if row is None:
            raise ValueError(f"deleted ledger identity missing on {uid}")
        before_review = {"verdict": row.get("verdict") or "pending", "rationale": row.get("note") or ""}
        row.update({"status": "deleted", "reason": "deleted_by_user", "verdict": "excluded", "note": review["rationale"], "reviewer": review["reviewer"], "reviewed_at": review["reviewed_at"], "review_confidence": review.get("confidence", "not_assessed"), "review_evidence": ";".join(review["evidence_refs"]), "source_change_id": source_change_id, "source_export_revision": str(vc_export["revision"])})
        adjudication_changes[uid] = {"before": before_review, "after": {"verdict": "excluded", "rationale": review["rationale"]}}
    if schema_version == 2 and {(r["entry"], r["uid"]): (r.get("verdict"), r.get("note")) for r in ledger_rows} != verdict_note: raise ValueError("ledger verdict/note changed")
    cluster_results = []
    cluster_membership_updates = []
    cluster_target_uids = set(modified) | set(taxonomy) | set(structure) | set(centers) | set(restore_features)
    if verdict.get("operation") != "expert_semantic_normalization":
        cluster_target_uids |= set(edits)
    for group_name, data in groups.items():
        for uid in sorted(cluster_target_uids):
            if not isinstance(features[uid].get("wavelength"), (int, float)): continue
            candidates = [c for c in data["features"] if entry in c.get("entries", []) and abs(c["center"] - features[uid]["wavelength"]) <= 0.02]
            if not candidates: continue
            cluster = min(candidates, key=lambda c: abs(features[uid]["wavelength"] - c["center"]))
            before_n = cluster["n"]; before_cluster = copy.deepcopy(cluster)
            recompute_nearest_cluster(group_name, cluster, data["features"], semantic["entries"])
            membership_changed = cluster["n"] != before_n or entry not in cluster["entries"]
            if membership_changed:
                detail = {"group": group_name, "center": before_cluster["center"], "uid": uid, "before_n": before_n, "after_n": cluster["n"], "entry_retained": entry in cluster["entries"]}
                if not cluster["entries"] and cluster["n"] == 0:
                    data["features"].remove(cluster)
                    detail["cluster_removed"] = True
                gates.scientific(bool(restore_clusters), f"cluster membership changed on {uid} ({group_name} @ {before_cluster['center']})")
                cluster_membership_updates.append(detail)
            cluster_results.append({"group": group_name, "center": cluster["center"], "uid": uid, "n": cluster["n"]})
    if restore_clusters:
        if {(item["group"], item["center"], item["uid"]) for item in restore_clusters} != {(item["group"], item["center"], item["uid"]) for item in cluster_results}:
            raise ValueError("forward revert cluster snapshots do not cover exactly the affected clusters")
        for item in restore_clusters:
            key = (item["group"], item["center"], item["uid"]); expected = expected_by_key[key]
            old_cluster = next(cluster for cluster in groups_before[item["group"]]["features"] if cluster["center"] == item["center"])
            if old_cluster != expected.get("after"):
                raise ValueError(f"current cluster differs from the event after-state on {key}")
            cluster = next(cluster for cluster in groups[item["group"]]["features"] if cluster["center"] == item["center"])
            cluster.clear(); cluster.update(copy.deepcopy(item["before"]))
    input_rows = [f for f in semantic["entries"] if f["status"] == "ok" and f["feature_type"] == "band" and f.get("polarity") == "present"]; group_meta["groups"] = len(groups); group_meta["features"] = sum(len(g["features"]) for g in groups.values()); group_meta["input_rows"] = len(input_rows); group_meta["spectral_domains"] = dict(collections.Counter(f["spectral_domain"] for f in input_rows))
    if availability_changes or adaptive_center_updates or verdict.get("operation") in {"approve_user_created_geometry", "triplet_structure_adjudication", "composite_structure_adjudication", "adaptive_center_refinement", "delete_features"}:
        if set(group_meta) != set(group_meta_before):
            raise ValueError("group metadata keys changed unexpectedly")
        for key in group_meta:
            if key not in {"input_rows", "spectral_domains"} and group_meta[key] != group_meta_before[key]:
                gates.scientific(bool(restore_clusters), f"group metadata changed unexpectedly: {key}")
    elif group_meta != group_meta_before:
        if gates.human_priority or restore_clusters:
            for key in group_meta:
                if group_meta.get(key) != group_meta_before.get(key):
                    gates.scientific(bool(restore_clusters), f"group metadata changed unexpectedly: {key}")
        else:
            raise ValueError("group metadata changed unexpectedly")
    for name, item in calibration["modifiers"].items():
        rows = [f for f in semantic["entries"] if f["status"] == "ok" and f["feature_type"] == "band" and name in f.get("modifiers", [])]; item["n"] = len(rows)
        for metric in ("depth", "width", "ratio", "abs_slope"):
            values = [f["vector"][metric] for f in rows if isinstance(f.get("vector"), dict) and isinstance(f["vector"].get(metric), (int, float))]
            if values:
                q25, median, q75 = (float(v) for v in np.quantile(values, [0.25, 0.5, 0.75]))
                item["metrics"][metric] = {"n": len(values), "q25": q25, "median": median, "q75": q75}
            else:
                item["metrics"][metric] = {"n": 0, "q25": None, "median": None, "q75": None}
    text = original
    for record in new_sentences:
        sid = record["id"]
        sent_text = record["text"].strip()
        sent_html = f'<div class="sent" data-s="{sid}" onclick="hlSent(\'{sid}\')"><b>{sid}</b> {html.escape(sent_text)}</div>'
        sent_blocks = list(re.finditer(r'<div class="sent[^"]*" data-s="', text))
        if not sent_blocks:
            raise ValueError("card has no sentence block for new sentence insertion")
        idx = sent_blocks[-1].start()
        end = text.find('</div>', idx)
        if end < 0:
            raise ValueError("sentence block not closed")
        end += len('</div>')
        text = text[:end] + '\n' + sent_html + text[end:]
    for sid, change in sentence_edits.items():
        before_html = html.escape(change["before"])
        if text.count(before_html) != 1:
            raise ValueError(f"card sentence occurrence is not unique on {sid}")
        text = text.replace(before_html, html.escape(change["after"]), 1)
    text = insert_new_card_rows(text, features, new_feature_uids)
    removed_region_rectangles = {}
    for uid in sorted(deletions):
        text, deleted_rectangles = remove_card_feature(text, uid)
        if deleted_rectangles:
            if len(deleted_rectangles) != 1:
                raise ValueError(f"ambiguous deleted region rectangles on {uid}")
            removed_region_rectangles[uid] = deleted_rectangles[0]
    if new_feature_uids or deletions:
        text = re.sub(r"特征 \d+ 条", f"特征 {len(sample['features'])} 条", text, count=1)
        index_text = update_index_feature_count(paths["index_readonly"].read_text(encoding="utf-8"), paths["card"].name, len(sample["features"]))
    else:
        index_text = None
    before_visible = {r["uid"]: [" ".join(c.split()) for c in r["cells"]] for r in visible_rows(text)}; expected = copy.deepcopy(before_visible)
    for uid in derived_region_handles + derived_peak_handles + derived_edge_handles + derived_other_handles + sorted(manual_handle_creations):
        if uid in modified:
            text = ensure_endpoint_artifacts(text, uid, features[uid], handles[uid], spectra[handles[uid]["curve"]], bounds)
    for uid in new_feature_uids:
        text = ensure_endpoint_artifacts(text, uid, features[uid], handles[uid], spectra[handles[uid]["curve"]], bounds)
    for uid in sorted(availability_uids):
        if uid not in handles:
            continue
        text = set_endpoint_visibility(text, uid, features[uid], handles[uid], spectra[handles[uid]["curve"]], bounds, availability[uid])
    for uid in sorted(set(modified) | set(edits) | set(taxonomy) | set(structure) | set(centers) | set(restore_features)):
        feature = features[uid]; match = re.search(r'<tr data-fk="' + uid + r'"[^>]*>.*?</tr>', text, re.S)
        if not match: raise ValueError(f"missing card row for {uid}")
        cells = list(CELL_RE.finditer(match.group(0))); badge_match = re.search(r'<span class="semantic-badges">(.*)</span>', cells[4].group(1), re.S); badges = badge_match.group(1) if badge_match else ""
        if uid in taxonomy or uid in structure: badges = taxonomy_badges(feature)
        cells_new = {4: semantic_cell(feature, badges), 5: computed_cell(feature.get("computed_semantic", ""))}
        if "sentence_ids" in (edits.get(uid) or {}) or uid in restore_features:
            cells_new[3] = html.escape(";".join(feature.get("sentence_ids") or []))
            expected[uid][3] = ";".join(feature.get("sentence_ids") or [])
        if uid in centers or uid in adaptive_center_updates:
            cells_new[0] = f"{feature['wavelength']:g}"
            expected[uid][0] = f"{feature['wavelength']:g}"
        expected[uid][4] = " ".join((feature["semantic"] + " " + re.sub(r"<[^>]+>", "", badges)).split()); expected[uid][5] = feature.get("computed_semantic", "")
        if uid in structure and structure[uid]["after"].get("feature_type") != sample_features_before[uid].get("feature_type"):
            cells_new[1] = feature["feature_type"]
            expected[uid][1] = feature["feature_type"]
        if feature["feature_type"] == "feature_region" and (uid in trends or uid in restore_features):
            cells_new[2] = f"{feature['role']}/{feature['polarity']}<br><small>{feature['value_kind']}</small>"
            expected[uid][2] = f"{feature['role']}/{feature['polarity']}{feature['value_kind']}"
        if uid in modified or uid in restore_features:
            if uid in restore_features:
                vector = feature.get("vector") or {}
                if feature["feature_type"] == "feature_region" and (vector.get("method") == "trend" or not vector): geometry = trend_geometry(vector) if vector else "—"
                elif vector and feature["feature_type"] == "peak" and feature.get("geometry_profile") in {"fingerprint_truncated_CR_shoulder_morphology_v1", "fingerprint_endpoint_linear_CR_shoulder_morphology_v1"}: geometry = f"CR_morphology_max={vector['cr_morphology_max_pos']:.4f} range={vector['cr_morphology_range']:.4f}"
                elif vector and feature["feature_type"] == "peak": geometry = f"prominence={vector['prominence']:.3f} width={vector['width']:.3f}"
                elif vector and feature["feature_type"] in EDGE_FEATURES: geometry = f"Δ={vector['delta']:.3f} slope={vector['max_slope']:.1f}@{vector['max_slope_wavelength']:.4f} µm"
                elif vector: geometry = f"depth={vector['depth']:.3f} width={vector['width']:.3f} ratio={vector['ratio']:.3f}"
                else: geometry = "—"
            elif uid in trends:
                geometry = trend_geometry(trends[uid])
            elif vectors[uid] and feature["feature_type"] == "peak" and feature.get("geometry_profile") in {"fingerprint_truncated_CR_shoulder_morphology_v1", "fingerprint_endpoint_linear_CR_shoulder_morphology_v1"}:
                vector = vectors[uid]; geometry = f"CR_morphology_max={vector['cr_morphology_max_pos']:.4f} range={vector['cr_morphology_range']:.4f}"
            elif vectors[uid] and feature["feature_type"] == "peak":
                vector = vectors[uid]; geometry = f"prominence={vector['prominence']:.3f} width={vector['width']:.3f}"
            elif vectors[uid] and feature["feature_type"] in EDGE_FEATURES:
                vector = vectors[uid]; geometry = f"Δ={vector['delta']:.3f} slope={vector['max_slope']:.1f}@{vector['max_slope_wavelength']:.4f} µm"
            elif vectors[uid]:
                vector = vectors[uid]; geometry = f"depth={vector['depth']:.3f} width={vector['width']:.3f} ratio={vector['ratio']:.3f}"
            else:
                geometry = "—"
            cells_new[6] = geometry + details_html(feature)
            expected[uid][6] = geometry + " ".join(html.unescape(re.sub(r"<[^>]+>", "", details_html(feature))).split())
        if uid in availability_uids or feature["status"] != sample_features_before[uid]["status"]:
            status_html = re.sub(r"\s*\|\s*fingerprint_unavailable", "", cells[7].group(1))
            status_html = re.sub(r"^(ok|geometry_unresolved|no_spectrum_coverage|excluded_sample)", feature["status"], status_html)
            if uid in availability_uids and not availability[uid]:
                status_html += " | fingerprint_unavailable"
            cells_new[7] = status_html
            expected[uid][7] = " ".join(html.unescape(re.sub(r"<[^>]+>", "", status_html)).split())
        text = replace_row(text, uid, cells_new)
        if uid in modified:
            if feature["feature_type"] == "feature_region":
                text, removed_rectangle = remove_declared_region_rectangle(text, sample_features_before[uid], bounds)
                if removed_rectangle:
                    removed_region_rectangles[uid] = removed_rectangle
            left, right = modified[uid]["L"], modified[uid]["R"]; xd = bounds["xd"]; px = lambda w: 46 + (w - xd[0]) / (xd[1] - xd[0]) * 724
            for element, attribute, value in ((f'line id="seg-{uid}"', "x1", f"{px(left):.1f}"), (f'line id="seg-{uid}"', "x2", f"{px(right):.1f}"), (f'circle id="h-{uid}-L"', "cx", f"{px(left):.1f}"), (f'circle id="h-{uid}-R"', "cx", f"{px(right):.1f}"), (f'text id="lab-{uid}"', "x", f"{(px(left) + px(right)) / 2:.1f}")):
                text = set_svg_attr(text, element, attribute, value)
    for uid in sorted(ratio_uids):
        feature = features[uid]
        match = re.search(r'<tr data-fk="' + uid + r'"[^>]*>.*?</tr>', text, re.S)
        if not match: raise ValueError(f"missing ratio card row for {uid}")
        cells = list(CELL_RE.finditer(match.group(0)))
        geometry = re.sub(r'<details class="fingerprint-details".*?</details>', "", cells[6].group(1), flags=re.S)
        text = replace_row(text, uid, {6: geometry + details_html(feature)})
        expected[uid][6] = " ".join(html.unescape(re.sub(r"<[^>]+>", "", geometry + details_html(feature))).split())
    handles_to_write = {}
    for uid, handle in handles.items():
        if (uid in derived_region_handles or uid in derived_peak_handles or uid in derived_edge_handles or uid in derived_other_handles) and uid not in modified:
            continue
        saved_handle = copy.deepcopy(handle)
        saved_handle.pop("manual_adjudication_created", None)
        handles_to_write[uid] = saved_handle
    text = replace_baseline_variable(text, "HANDLES", handles_to_write)
    interval_map = {feature["uid"]: region_interval(feature) for feature in sample["features"]
                    if feature.get("value_kind") == "range_interval" and feature.get("fingerprint_available") is not False and region_interval(feature) is not None}
    text = replace_baseline_variable(text, "FEATURE_INTERVALS", interval_map)
    status_map = {feature["uid"]: feature["status"] for feature in sample["features"]}
    text = replace_baseline_variable(text, "FEATURE_STATUSES", status_map)
    polarity_map = {feature["uid"]: feature.get("polarity") for feature in sample["features"]}
    text = replace_baseline_variable(text, "FEATURE_POLARITIES", polarity_map)
    text = replace_baseline_variable(text, "FINGERPRINT_AVAILABILITY", availability)
    component_map = {
        feature["uid"]: {
            "component_uids": copy.deepcopy(feature.get("component_uids") or []),
            "component_roles": copy.deepcopy(feature.get("component_roles") or {}),
            "relation": feature.get("relation"),
            "centers": {uid: features[uid].get("wavelength") for uid in (feature.get("component_uids") or []) if uid in features},
        }
        for feature in sample["features"] if feature.get("component_uids")
    }
    text = replace_baseline_variable(text, "FEATURE_COMPONENTS", component_map)
    text = replace_baseline_variable(text, "DELETED_FEATURE_UIDS", sorted(feature["uid"] for feature in sample.get("deleted_features", []) if isinstance(feature.get("uid"), str)))
    if new_feature_uids or deletions:
        card_index = json_variable(text, "CARD_INDEX")
        for item in card_index:
            if item.get("entry") == entry:
                item["features"] = len(sample["features"])
        text = replace_baseline_variable(text, "CARD_INDEX", card_index)
    after_visible = {r["uid"]: [" ".join(c.split()) for c in r["cells"]] for r in visible_rows(text)}
    if after_visible != expected:
        differences = {uid: {"expected": expected.get(uid), "actual": after_visible.get(uid)} for uid in set(expected) | set(after_visible) if expected.get(uid) != after_visible.get(uid)}
        raise ValueError("card visible mismatch: " + json.dumps(differences, ensure_ascii=False)[:5000])
    for variable in ("SPECTRA", "BOUNDS"):
        if json_variable(original, variable) != json_variable(text, variable): raise ValueError(f"{variable} changed")
    expected_rect_text = original
    for removed in removed_region_rectangles.values():
        if expected_rect_text.count(removed) != 1:
            raise ValueError("region rectangle removal baseline mismatch")
        expected_rect_text = expected_rect_text.replace(removed, "", 1)
    if re.findall(r"<rect\b[^>]*>", expected_rect_text) != re.findall(r"<rect\b[^>]*>", text):
        raise ValueError("unexpected region rectangles changed: " + json.dumps({
            "removed": removed_region_rectangles,
            "expected_remaining": re.findall(r"<rect\b[^>]*>", expected_rect_text),
            "actual_remaining": re.findall(r"<rect\b[^>]*>", text),
        }, ensure_ascii=False)[:5000])
    expected_sentences = copy.deepcopy(sentences_before)
    for sid, change in sentence_edits.items():
        next(sentence for sentence in expected_sentences if sentence["id"] == sid)["text"] = change["after"]
    for record in new_sentences:
        appended = {"id": record["id"], "text": record["text"].strip()}
        if record.get("source_section"):
            appended["source_section"] = record["source_section"]
        expected_sentences.append(appended)
    if sample["sentences"] != expected_sentences: raise ValueError("source sentences changed outside exact sentence_edits")
    target_uids = {(entry, uid) for uid in set(modified) | set(edits) | set(taxonomy) | set(structure) | set(centers) | set(restore_features) | ratio_uids}
    for s in library["samples"]:
        for feature in s["features"]:
            if (feature["entry"], feature["uid"]) not in target_uids and feature.get("spectral_fingerprint") != fingerprints_before[(feature["entry"], feature["uid"])]: raise ValueError(f"non-target fingerprint changed on {feature['entry']}")
    if restore_features:
        refresh_semantic_stats(semantic)
    if band.get("corpus_stats"):
        stats = band["corpus_stats"]
        value_kind_counts = collections.Counter(feature.get("value_kind") for feature in band["expert_entries"])
        stats["discrete_entries"] = value_kind_counts.get("discrete", 0)
        stats["threshold_entries"] = value_kind_counts.get("threshold", 0)
        stats["range_interval_entries"] = value_kind_counts.get("range_interval", 0)
        stats["feature_types"] = dict(collections.Counter(feature["feature_type"] for feature in band["expert_entries"]))
    content_after = {name: content_sha256(data) for name, data in (("library", library), ("band", band), ("semantic", semantic))}
    next_revision = int(library["version_control"].get("revision", 0)) + 1
    core_change_id = f"{entry}-r{next_revision}"
    endpoint_changes = {}
    for uid, endpoint in sorted(modified.items()):
        if uid in new_feature_uid_set or uid in availability_created_uids or uid in manual_handle_creations:
            before_endpoint = {"L": None, "R": None, "curve": None, "sensor": None, "record": None}
        else:
            before_endpoint = {"L": handles_before[uid]["L"], "R": handles_before[uid]["R"], "curve": handles_before[uid]["curve"], "sensor": spectra[handles_before[uid]["curve"]].get("sensor"), "record": spectra[handles_before[uid]["curve"]].get("record")}
        endpoint_changes[uid] = {"before": before_endpoint, "after": {"L": endpoint["L"], "R": endpoint["R"], "curve": handles[uid]["curve"], "sensor": spectra[handles[uid]["curve"]].get("sensor"), "record": spectra[handles[uid]["curve"]].get("record")}}
    change_details = {"effective_operation": "adaptive_center_refinement" if adaptive_center_updates else verdict.get("operation", "adjudication"), "human_adjudication_priority": gates.human_priority, "human_adjudication_basis": gates.authorization["basis"], "human_adjudication_self_asserted": gates.human_adjudication_self_asserted, "human_adjudication_server_verified": gates.human_adjudication_server_verified, "advisory_warnings": list(gates.warnings), "cluster_membership_updates": cluster_membership_updates, "new_sentences": [record["id"] for record in new_sentences], "new_sentence_provenance": new_sentence_provenance, "endpoints": endpoint_changes, "fingerprint_availability": copy.deepcopy(availability), "availability_changes": copy.deepcopy(availability_changes), "availability_rebased_noops": sorted(dropped_availability_noops), "availability_surface_repairs": sorted(availability_surface_repairs), "new_features": copy.deepcopy(new_feature_records), "created_feature_uids": new_feature_uids, "added_feature_region_handles": derived_region_handles, "derived_peak_handles": derived_peak_handles, "derived_edge_handles": derived_edge_handles, "derived_other_handles": derived_other_handles, "manual_fingerprint_handle_creations": sorted(manual_handle_creations), "removed_region_rectangles": removed_region_rectangles, "feature_edits": copy.deepcopy(edits), "taxonomy_edits": copy.deepcopy(taxonomy), "structure_edits": copy.deepcopy(structure), "center_edits": copy.deepcopy(centers), "sentence_edits": copy.deepcopy(sentence_edits), "adaptive_center_updates": copy.deepcopy(adaptive_center_updates), "delete_features": copy.deepcopy(deletions), "deleted_snapshots": copy.deepcopy(deleted_snapshots), "deleted_mirror_snapshots": copy.deepcopy(deleted_mirror_snapshots), "deleted_cluster_snapshots": copy.deepcopy(deletion_cluster_results), "adjudications": copy.deepcopy(adjudication_changes), "dependent_ratio_fingerprints": sorted(ratio_uids), "source_provenance": source_provenance, "excluded_reference_vectors": excluded_reference_vectors, "ratio_component_migrations": ratio_component_migrations}
    review_metadata = build_review_metadata(verdict, gates)
    server_digest = os.environ.get("SPECTRAL_WRITEBACK_EXPORT_SHA256")
    if server_digest:
        if not SHA256_HEX_RE.match(server_digest):
            raise ValueError("invalid server-computed export sha256")
        export_digest = server_digest
    else:
        export_digest = export_payload_sha256(verdict)
    for data, name in ((library, "library"), (band, "band"), (semantic, "semantic")):
        vc = ensure_vc(data); revision = int(vc.get("revision", len(vc["history"]))) + 1; previous_change = vc["history"][-1]["change_id"] if vc["history"] else None
        if revision != next_revision: raise ValueError("core JSON revision counters are not synchronized")
        vc["revision"] = revision; vc["previous_sha256"] = content_before[name]; vc["previous_change_id"] = previous_change
        vc["history"].append({"change_id": core_change_id, "revision": revision, "previous_change_id": previous_change, "applied_at": applied_at, "operation": verdict.get("operation", "adjudication"), "revert_of": verdict.get("revert_of"), "verdict": verdict["verdict"], "review": copy.deepcopy(review_metadata), "source_sample": entry, "source_export_revision": vc_export["revision"], "source_change_id": source_change_id, "source_export_sha256": export_digest, "previous_sha256": content_before[name], "new_sha256": content_after[name], "sha256_scope": "json_content_excluding_version_control", "journal_event_id": core_change_id, "changes": {"endpoints": sorted(modified), "new_features": new_feature_uids, "availability_changes": sorted(availability_changes), "feature_edits": sorted(edits), "taxonomy_edits": sorted(taxonomy), "structure_edits": sorted(structure), "center_edits": sorted(centers), "sentence_edits": sorted(sentence_edits), "delete_features": sorted(deletions), "dependent_ratio_fingerprints": sorted(ratio_uids), "adjudications": sorted(adjudication_changes)}, "change_details": change_details})
    if "last_change_id" in csv_fields:
        for uid in sorted(set(modified) | set(edits) | set(taxonomy) | set(structure) | set(centers) | set(restore_features) | set(deletions) | ratio_uids):
            matches = [r for r in csv_rows if r["entry"] == entry and r.get("uid") == uid]
            if len(matches) != 1: raise ValueError(f"semantic CSV identity is missing or ambiguous on {uid}")
            row = matches[0]
            row["last_change_id"] = core_change_id
    existing_review = None
    try:
        existing_review = json_variable(original, "REVIEW_BASELINE").get("sample") or {}
    except ValueError:
        pass
    if schema_version == 3: existing_review = {"verdict": verdict["verdict"], **review_metadata}
    baseline = review_baseline(sample, ledger_rows, text, core_change_id, existing_review, source_export_revision=vc_export["revision"])
    text = replace_baseline_variable(text, "REVIEW_BASELINE", baseline)
    final_capabilities = endpoint_capabilities(sample, handles_to_write)
    for uid in sorted(availability_uids):
        if not availability[uid]:
            final_capabilities[uid] = {"editable": False, "reason": "disabled_by_user"}
    text = replace_baseline_variable(text, "ENDPOINT_CAPABILITIES", final_capabilities)
    writes = {paths["library"]: json.dumps(library, ensure_ascii=False, indent=1) + "\n", paths["band"]: json.dumps(band, ensure_ascii=False, indent=1) + "\n", paths["semantic"]: json.dumps(semantic, ensure_ascii=False, indent=1) + "\n", paths["semantic_csv"]: write_csv(csv_fields, csv_rows), paths["ledger"]: write_csv(ledger_fields, ledger_rows), paths["groups"]: json.dumps(groups, ensure_ascii=False, indent=1) + "\n", paths["group_meta"]: json.dumps(group_meta, ensure_ascii=False, indent=1) + "\n", paths["calibration"]: json.dumps(calibration, ensure_ascii=False, indent=1) + "\n", paths["card"]: text}
    if index_text is not None:
        writes[paths["index_readonly"]] = index_text
    after = {name: hashlib.sha256(writes[path].encode("utf-8")).hexdigest() if path in writes else before[name] for name, path in paths.items() if name != "journal"}
    if journal is not None:
        previous_event = journal["events"][-1] if journal["events"] else None
        original_library = json.loads(paths["library"].read_text(encoding="utf-8"))
        original_sample = next(s for s in original_library["samples"] if s["entry"] == entry)
        journal_changes = copy.deepcopy(change_details)
        journal_changes["feature_snapshots"] = {uid: {"before": None if uid in new_feature_uid_set else copy.deepcopy(sample_features_before[uid]), "after": copy.deepcopy(features[uid])} for uid in sorted(set(modified) | set(edits) | set(taxonomy) | set(structure) | set(centers) | set(restore_features) | ratio_uids)}
        journal_changes["mirror_snapshots"] = {uid: {"before": {"semantic": copy.deepcopy(semantic_mirror_before[uid]), "band": copy.deepcopy(band_mirror_before[uid])}, "after": {"semantic": copy.deepcopy(semantic_map[mirror_key(features[uid])]), "band": copy.deepcopy(band_map[mirror_key(features[uid])])}} for uid in sorted(set(modified) | set(edits) | set(taxonomy) | set(structure) | set(centers) | set(restore_features) | ratio_uids)}
        journal_changes["cluster_snapshots"] = [{"group": item["group"], "center": item["center"], "uid": item["uid"], "before": copy.deepcopy(next(cluster for cluster in groups_before[item["group"]]["features"] if cluster["center"] == item["center"])), "after": copy.deepcopy(next(cluster for cluster in groups[item["group"]]["features"] if cluster["center"] == item["center"]))} for item in sorted(cluster_results, key=lambda value: (value["group"], value["center"], value["uid"]))]
        journal_changes["deleted_features"] = {uid: {"before": copy.deepcopy(deleted_snapshots[uid]), "after": None, "mirrors": copy.deepcopy(deleted_mirror_snapshots[uid])} for uid in sorted(deletions)}
        event = {"format": 1, "event_type": "adjudication", "operation": verdict.get("operation", "adjudication"), "revert_of": verdict.get("revert_of"), "event_id": core_change_id, "revision": len(journal["events"]) + 1, "parent_event_id": previous_event.get("event_id") if previous_event else None, "previous_event_sha256": previous_event.get("event_sha256") if previous_event else None, "sample": entry, "verdict": verdict["verdict"], "review": copy.deepcopy(review_metadata), "applied_at": applied_at, "source_export": {"schema_version": schema_version, "revision": vc_export["revision"], "change_id": source_change_id, "sha256": export_digest}, "base": {"source_change_id": (verdict.get("baseline") or {}).get("source_change_id"), "sample_sha256": sample_sha256(original_sample), "card_payload_sha256": card_payload_sha256(original), "core_content_sha256": content_before}, "changes": journal_changes, "surface_sha256_before": {name: value for name, value in before.items() if name != "journal"}, "surface_sha256_after": after}
        event["event_sha256"] = event_sha256(event)
        journal["events"].append(event); journal["revision"] = len(journal["events"]); journal["previous_event_sha256"] = event["event_sha256"]
        writes[paths["journal"]] = json.dumps(journal, ensure_ascii=False, indent=1) + "\n"
        after["journal"] = hashlib.sha256(writes[paths["journal"]].encode("utf-8")).hexdigest()
    plan_input = {"source_export_sha256": export_digest, "applied_at": applied_at, "changes": change_details, "content_sha256_after": content_after, "sha256_after": after}
    plan_id = hashlib.sha256(canonical(plan_input).encode("utf-8")).hexdigest()
    if args.expect_plan and args.expect_plan != plan_id:
        mismatch_path = args.report.with_name(args.report.name + ".mismatch.json")
        mismatch_path.write_text(json.dumps({"expected_plan": args.expect_plan, "computed_plan": plan_id, "plan_input": plan_input}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        raise ValueError(f"plan ID mismatch: expected {args.expect_plan}, computed {plan_id}; snapshot={mismatch_path}")
    report = {"mode": "applied" if args.apply else "dry-run", "stage": "expert_adjudication_import_v3" if schema_version == 3 else "post_415_versioned_verdict_import", "plan_id": plan_id, "change_id": core_change_id, "schema_version": schema_version, "verdict": verdict["verdict"], "review": review_metadata, "recovered_transactions": recovered_transactions, "sample": entry, "modified_endpoints": sorted(modified), "new_features": new_feature_uids, "availability_changes": sorted(availability_changes), "feature_edits": sorted(edits), "taxonomy_edits": sorted(taxonomy), "structure_edits": sorted(structure), "center_edits": sorted(centers), "deleted_features": sorted(deletions), "feature_adjudications": sorted(adjudication_changes), "dependent_ratio_fingerprints": sorted(ratio_uids), "diff": change_details, "vectors": vectors, "trends": trends, "cluster_rebuilds": cluster_results, "counts": {"fingerprints": fingerprint_totals(library), "risks": risk_distribution(ledger_rows)}, "version_control": {name: data["version_control"] for name, data in (("library", library), ("band", band), ("semantic", semantic))}, "content_sha256_before": content_before, "content_sha256_after": content_after, "sha256_before": before, "sha256_after": after, "technical_validation_only": True}
    args.report.parent.mkdir(parents=True, exist_ok=True)
    report_bytes = (json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    report_temp = args.report.with_name(args.report.name + ".tmp-" + uuid.uuid4().hex)
    with report_temp.open("wb") as stream:
        stream.write(report_bytes); stream.flush(); os.fsync(stream.fileno())
    committed = False
    try:
        if args.apply:
            atomic_write_many(writes)
            if {name: sha(path) for name, path in paths.items()} != after: raise ValueError("post-write hash mismatch")
            committed = True
        os.replace(report_temp, args.report)
    finally:
        if report_temp.exists() and not committed: report_temp.unlink()
    print(json.dumps({"mode": report["mode"], "sample": entry, "verdict": verdict["verdict"], "plan_id": plan_id, "modified_endpoints": sorted(modified), "feature_edits": sorted(edits), "taxonomy_edits": sorted(taxonomy), "structure_edits": sorted(structure), "center_edits": sorted(centers), "deleted_features": sorted(deletions), "feature_adjudications": sorted(adjudication_changes), "counts": report["counts"]}, ensure_ascii=True, indent=2))


if __name__ == "__main__": main()
