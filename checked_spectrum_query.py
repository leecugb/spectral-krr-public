"""Read-only retrieval of checked, same-row expert references on one target spectrum."""
from collections import Counter, defaultdict
from functools import lru_cache
import json
import math
from pathlib import Path

import numpy as np

import expert_calibration as EC
import expert_evidence as EE
import expert_reasoning as ER
import fingerprint_match as FM
import synergistic_reasoning as SR

ROOT = Path(__file__).resolve().parent
LIBRARY = ROOT / "sample_parse_library.json"
LEDGER = ROOT / "parse_review_ledger.csv"
CARDS = ROOT / "sample_parse_cards_20261022" / "sample_parse_cards"
SCHEMA = "checked-spectrum-query/1.0"


def _stamp():
    def stat(p):
        s = p.stat()
        return p.name, s.st_size, s.st_mtime_ns
    return stat(LIBRARY), stat(LEDGER), tuple(stat(p) for p in sorted(CARDS.glob("*.html")))


@lru_cache(maxsize=1)
def _current(stamp):
    library = json.loads(LIBRARY.read_bytes())
    compiled = EC.compile_references(library, LEDGER, cards_dir=CARDS)
    if _stamp() != stamp:
        raise ValueError("reference_files_changed_during_compilation")
    return build_index(library, compiled)


def current_index():
    """Cache only within one process. Rebuild on card, ledger or library changes."""
    return _current(_stamp())


def build_index(library, compiled):
    if compiled["context_errors"] or compiled["library_revision"] != library["version_control"]["revision"]:
        raise ValueError("reference_revision_or_context_unresolved")
    references = compiled["references"]
    if compiled["baseline_sha256"] != EC._sha256(references):
        raise ValueError("checked_reference_digest_mismatch")
    by_entry = defaultdict(dict)
    samples = {s["entry"]: s for s in library["samples"]}
    for r in references:
        entry, uid = r["identity"]["entry"], r["identity"]["uid"]
        if (uid in by_entry[entry] or r.get("fingerprint_available_checkbox_checked") is not True
                or r.get("expert_feature_validity") != "valid_spectral_feature"
                or r.get("expert_semantic_validity") != "valid_expert_semantics"
                or r.get("feature_validity_unresolved") or r.get("semantic_validity_unresolved")
                or not r["fingerprint_integrity"]["all_recorded_and_hash_valid"]):
            raise ValueError("duplicate_or_invalid_reference")
        by_entry[entry][uid] = r
    counts = Counter()
    registry = ER.ERR.load_registry(ER.DEFAULT_REGISTRY)
    rows = []
    for entry, refs in by_entry.items():
        sample = samples[entry]
        features = {f["uid"]: f for f in sample["features"]}
        units, _ = SR.structural_units(sample, [features[uid] for uid in refs])
        for uid, r in refs.items():
            feature = features[uid]
            prop = r["source_proposition"]
            vector = r.get("reference_vector") or {}
            if prop["polarity"] != "present":
                counts["negative_constraint"] += 1
                continue
            if (prop["type"] != "band_observation" or prop["feature_type"] != "band"
                    or vector.get("method") != "endpoint_windows" or feature.get("geometry_profile")
                    or ER.execution_scope(sample, feature, {"source_proposition": prop}, registry)["execution_type"] != "band_observation"
                    or EE.structure_parent(sample, feature) or feature.get("parent_uid")
                    or feature.get("component_uids") or feature.get("truncation_relation")
                    or feature.get("slope_break_relation") or feature.get("masking")):
                counts["other_or_specialist_protocol"] += 1
                continue
            parts = FM.feature_fingerprints(feature)
            if (len(parts) != 1 or parts[0].get("status") != "recorded" or len(r["fingerprint_parts"]) != 1
                    or parts[0].get("part_sha256") != r["fingerprint_parts"][0]["sha256"]):
                raise ValueError("reference_fingerprint_changed")
            part = parts[0]
            sensor = FM.canonical_sensor(part.get("sensor"))
            source_sensor = FM.canonical_sensor(r["source_record"].get("sensor"))
            measurement = (feature.get("source") or {}).get("measurement")
            center = vector.get("cr_band_pos")
            if (not sensor or sensor != source_sensor or not measurement or not _positive(center)
                    or not part["left"] < center < part["right"] or vector.get("cr_at_endpoint")
                    or part.get("source_uid") not in (None, uid)):
                counts["reference_geometry_or_instrument_unresolved"] += 1
                continue
            scope = EE.scope(feature)
            sources = [m["source_id"] for m in SR.source_memberships(sample, feature)
                       if m["source_kind"] == "expert_feature_attribution"]
            rows.append((part, {
                "entry": entry, "uid": uid, "card": compiled["cards_by_entry"][entry],
                "source_record": r["source_record"]["record"], "unit_id": units[uid],
                "reference_center_um": center, "interval_um": [part["left"], part["right"]],
                "reference_sha256": part["part_sha256"], "sensor": sensor, "measurement": measurement,
                "protocol": sensor + "/" + measurement + "/band/endpoint_windows",
                "attribution_scope": scope, "expert_semantic": feature.get("semantic"),
                "sentence_ids": list(feature.get("sentence_ids") or []), "source_ids": sources,
            }))
            counts["regular_absorption_band"] += 1
    return {"library_revision": compiled["library_revision"], "reference_sha256": compiled["baseline_sha256"],
            "checked_count": len(references), "reference_partition": dict(counts), "rows": rows}


def _positive(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v > 0


def _interval_geometry(part, axis):
    """Descriptive endpoint CR difference, independent of the pass/fail policy."""
    x, y, _ = axis
    tol = max(1e-9, 1e-6 * max(1.0, abs(part["left"]), abs(part["right"])))
    # The declared window may end between channels. Check its full coverage in
    # TargetMatcher first, then fit only the points present on both axes.
    left, right = max(part["left"], part["x"][0]), min(part["right"], part["x"][-1])
    chosen = (x >= left - tol) & (x <= right + tol)
    x, y = x[chosen], y[chosen]
    if len(x) < 3:
        return None
    ref = np.interp(x, part["x"], part["y"])

    def divide(v):
        continuum = np.interp(x, [x[0], x[-1]], [v[0], v[-1]])
        if np.any(continuum <= 0):
            return None
        return v / continuum

    a, b = divide(y), divide(ref)
    if a is None or b is None:
        return None
    trough = int(np.argmin(a))
    error = float(np.sqrt(np.mean((a - b) ** 2)))
    if not math.isfinite(error):
        return None
    return (float(x[trough]), float(1 - a[trough]), error, trough in (0, len(a) - 1),
            [float(x[0]), float(x[-1])])


def _supports(rows):
    """Conservative one-use counting on both sides of a comparison."""
    by_source = defaultdict(list)
    for r in rows:
        if not r["accepted"] or not r["attribution_scope"]["source_support_allowed"]:
            continue
        for source in r["source_ids"]:
            by_source[r["entry"], r["source_record"], source].append(r)
    groups = []
    for (entry, record, source), candidates in sorted(by_source.items()):
        seen_targets, seen_units, selected = set(), set(), []
        for r in candidates:
            if r["target_center_um"] in seen_targets or r["unit_id"] in seen_units:
                continue
            seen_targets.add(r["target_center_um"])
            seen_units.add(r["unit_id"])
            selected.append(r["uid"])
        groups.append({"entry": entry, "source_record": record, "source_id": source, "uids": selected,
                       "distinct_pair_count": len(selected), "source_confirmed": False})
    return sorted(groups, key=lambda g: -g["distinct_pair_count"])


def query(x, y, bands, *, sensor=None, measurement=None, target_record="input", exclude_entry=None,
          policies=None, index=None, center_tolerance_um=0.02):
    """Test eligible reference windows independently of the free detector."""
    if not _positive(center_tolerance_um) or (policies is not None and not isinstance(policies, dict)):
        raise ValueError("invalid center tolerance or protocol map")
    for protocol, constraints in (policies or {}).items():
        if not isinstance(constraints, dict) or FM.constraint_validation_error(constraints):
            raise ValueError("invalid constraints for " + str(protocol))
    sensor = FM.canonical_sensor(sensor)
    measurement = str(measurement or "").strip().upper() or None
    base = {"schema": SCHEMA, "target_record": target_record, "sensor": sensor, "measurement": measurement,
            "exclude_entry": exclude_entry, "center_tolerance_um": center_tolerance_um,
            "candidates": [], "source_candidates": [], "accepted_count": 0,
            "H_state": "not_independently_evaluated", "reference_level_inherited": False,
            "physical_absence_inferred": False, "writeback_eligible": False}
    if index is None:
        try:
            index = current_index()
        except (OSError, ValueError, KeyError) as error:
            return dict(base, state="reference_compilation_unresolved", reason=str(error))
    base.update({k: v for k, v in index.items() if k != "rows"})
    centers = sorted(set(float(b.get("center", b.get("wavelength"))) for b in bands
                         if _positive(b.get("center", b.get("wavelength"))) and _positive(b.get("depth"))
                         and b.get("status") in (None, "ok") and not b.get("cr_at_endpoint")))
    try:
        matcher = FM.TargetMatcher(target_record, {"x": x, "y": y, "sensor": sensor, "measurement": measurement})
    except (KeyError, TypeError, ValueError, OverflowError) as error:
        return dict(base, state="invalid_target_record", reason=str(error))
    if len(matcher.axis[0]) < 3:
        return dict(base, state="insufficient_target_points")
    y_values = list(matcher.axis[1])
    median = abs(sorted(y_values)[len(y_values) // 2]) or 1.0
    noise_floor = float(max(0.003, 3.0 * FM.A.noise_sigma(y_values) / median))
    counts = Counter()
    base.update(retrieval="reference_intervals_first", free_detection_required=False,
                relative_depth_floor=noise_floor, assessed_intervals=0, review_trace=[])
    results = []
    for part, row in index["rows"]:
        if exclude_entry and row["entry"].casefold() == exclude_entry.casefold():
            counts["excluded_entry"] += 1
            continue
        if (sensor and sensor != row["sensor"]) or (measurement and measurement != row["measurement"]):
            counts["incompatible_instrument_or_measurement"] += 1
            continue
        rules = (policies or {}).get(row["protocol"])
        decision = matcher.evaluate(part, constraints=rules if sensor and measurement else {})
        base["assessed_intervals"] += 1
        geom = None if decision["state"] == "evidence_missing_coverage" else _interval_geometry(part, matcher.axis)
        trace = {k: row[k] for k in ("entry", "uid", "card", "interval_um", "source_record")}
        trace.update(accepted=False, constraint_result=decision["state"], constraint_reason=decision.get("reason"))
        base["review_trace"].append(trace)
        if geom is None:
            trace["reason"] = decision.get("reason") if decision["state"] == "evidence_missing_coverage" else "endpoint_geometry_unresolved"
            counts[trace["reason"]] += 1
            continue
        center, depth, error, endpoint, overlap = geom
        distance = abs(center - row["reference_center_um"])
        trace.update(target_center_um=center, measured_depth=depth, compared_interval_um=overlap)
        if endpoint or depth < noise_floor or distance > center_tolerance_um:
            trace["reason"] = ("cr_minimum_at_endpoint" if endpoint else "below_noise_floor"
                               if depth < noise_floor else "center_position_mismatch")
            counts[trace["reason"]] += 1
            continue
        reason = decision.get("reason")
        if not sensor or not measurement:
            reason = "target_sensor_or_measurement_missing"
        elif decision.get("low_dof_review_required"):
            reason = "low_dof_review_required"
        accepted = bool(decision.get("accepted") and sensor and measurement
                        and not decision.get("low_dof_review_required"))
        reason = "declared_constraints_passed" if accepted else reason or decision["state"]
        trace.update(accepted=accepted, reason=reason)
        counts[reason] += 1
        results.append(dict(row, target_center_um=center, target_record=target_record, measured_depth=depth,
                            compared_interval_um=overlap,
                            free_detector_nearby=any(abs(c - center) <= center_tolerance_um for c in centers),
                            center_distance_um=distance, endpoint_cr_rmse=error, accepted=accepted, reason=reason,
                            match_state=decision["state"] if accepted or not decision.get("accepted") else "evidence_missing",
                            fit_r2=decision.get("r2"), fitted_depth=decision.get("depth")))
    results.sort(key=lambda r: (not r["accepted"], r["endpoint_cr_rmse"] is None, r["endpoint_cr_rmse"],
                                r["center_distance_um"], r["entry"], r["uid"]))
    return dict(base, state="review_candidates" if results else "no_compatible_reference",
                policy_by_protocol=policies or {}, counts=dict(counts), candidates=results,
                accepted_count=sum(r["accepted"] for r in results), source_candidates=_supports(results))


def summary(result):
    return {
        "state": result["state"], "revision": result.get("library_revision"),
        "reference_sha256": result.get("reference_sha256"), "checked_count": result.get("checked_count"),
        "nearby_references": len(result["candidates"]), "shape_candidates_passing": result["accepted_count"],
        "source_candidates": len(result["source_candidates"]), "reason": result.get("reason"),
    }


def markdown(result):
    info = summary(result)
    lines = ["", "", "## 当前解析卡勾选指纹复核", ""]
    if not info["reference_sha256"]:
        lines.append("勾选基准未能完整编译。详情见输出中的 checked_reference_query。")
    else:
        lines.append(f"r{info['revision']} 共 {info['checked_count']} 条参考。"
                     f"检索到 {info['nearby_references']} 条带位线索，"
                     f"其中 {info['shape_candidates_passing']} 条通过显式形状约束。")
        lines.append("只比较普通吸收带。缺少条件时保留待核状态。来源候选需要另行核实。")
        if result["candidates"]:
            lines.extend(["", "| 参考卡 | 指纹 | 目标带位 µm | 参考带位 µm | 判定依据 |",
                          "|---|---|---:|---:|---|"])
            for r in result["candidates"][:12]:
                lines.append(f"| {r['card'][:3]} {r['entry'].replace('|', '／')} | {r['uid']} | "
                             f"{r['target_center_um']:.4f} | {r['reference_center_um']:.4f} | {r['reason']} |")
            lines.append("\n表内最多列 12 条。完整的参考记录、指纹区间和专家语义见 diagnosis.json。")
    return "\n".join(lines) + "\n"
