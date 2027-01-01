#!/usr/bin/env python3
"""Regression tests for expert-valid same-record genetic synergy."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import synergistic_reasoning as SR
import clay_ir_reasoning as CIR


def feature(uid, wavelength, record="R1", parent=None, attributions=None, polarity="present", sentences=None):
    return {
        "uid": uid, "feature_type": "band", "wavelength": wavelength,
        "polarity": polarity, "attributions": attributions if attributions is not None else ["kaolinite"],
        "sentence_ids": sentences or [], "parent_uid": parent,
        "source": {"record": record, "sensor": "ASDFR"},
        "spectral_fingerprint": {"status": "recorded", "parts": [{
            "left": wavelength - 0.03, "right": wavelength + 0.03,
            "sensor": "ASDFR", "source_uid": None,
        }]},
    }


def reference(f):
    return {
        "identity": {"entry": "A", "uid": f["uid"]},
        "source_record": {"record": f["source"]["record"]},
        "fingerprint_available_checkbox_checked": True,
        "source_proposition": {
            "polarity": f["polarity"],
            "attribution_candidates": [
                {"label": label, "expert_semantic_validity": "valid_expert_semantics"}
                for label in f["attributions"]
            ],
        },
        "reference_vector": f.get("vector", {}),
        "expert_feature_validity": "valid_spectral_feature",
        "expert_semantic_validity": "valid_expert_semantics",
    }


def calibration(f, unresolved=False, state=None):
    return {
        "identity": {"entry": "A", "uid": f["uid"]},
        "calibration_class": "noise_threshold_unresolved" if unresolved else "concordant_positive_observation",
        "algorithmic_replay_unresolved": unresolved,
        "declared_record_state": state or ("unresolved_no_qualified_record" if unresolved else "support_on_qualified_record"),
    }


def native(f, hunt_state=None, hunt_rule="AlOH_combination_pair", clark=True, competition=False):
    records = [f["source"]["record"]] if hunt_state else []
    candidates = []
    if hunt_state:
        candidates.append({
            "rule_id": hunt_rule, "state": hunt_state, "compatible_records": records,
            "measurement_scope": {"status": "satisfied"},
            "records": [{"record": name, "state": hunt_state, "B_availability_state": "satisfied"}
                        for name in records],
        })
    if competition:
        candidates.append({"rule_id": hunt_rule, "state": "unresolved_competing_mechanisms", "compatible_records": []})
    return {
        "identity": {"entry": "A", "uid": f["uid"]},
        "execution_type": "band_observation",
        "evaluation": {"records": [{"record": f["source"]["record"], "status": "ok", "position_compatible": True}]},
        "hunt_context": {"candidates": candidates},
        "clark_context": {"guards": [
            {"rule_id": name, "status": "satisfied" if clark else "evidence_missing"}
            for name in ("continuum_division", "measurement_preconditions",
                         "wavelength_axis_calibration_guard", "band_2p3_cross_family_disambiguation")
        ]},
    }


def clay_band(f, rule=None, families=None):
    f["status"] = "ok"
    f["vector"] = {"cr_band_pos": f["wavelength"]}
    sample = {"entry": "A", "groups": families or f["attributions"]}
    row = native(f, "candidate_supported_not_confirmed" if rule else None, hunt_rule=rule)
    row["polarity"] = f["polarity"]
    row["clay_ir_context"] = CIR.feature_context(sample, f)
    row["clay_ir_registry_sha256"] = CIR.load_registry()["_source_sha256"]
    row["evaluation"]["records"][0]["cr_band_pos"] = f["wavelength"]
    for name in ("reference_standard_artifact_guard", "water_hydroxyl_pair",
                 "observing_condition_diagnostic_availability"):
        row["clark_context"]["guards"].append({"rule_id": name, "status": "satisfied"})
    return row


def run(features, natives=None, calibrations=None):
    sample = {"entry": "A", "features": features, "groups": [], "sentences": []}
    library = {"version_control": {"revision": 1}, "samples": [sample]}
    refs = [reference(f) for f in features]
    cal = calibrations or [calibration(f) for f in features]
    native_rows = natives or [native(f) for f in features]
    return SR.evaluate_synergy(library, refs, cal, native_rows)


class SynergyTests(unittest.TestCase):
    def test_multi_region_same_record_reaches_L3_without_probability(self):
        result = run([feature("F001", 1.0), feature("F002", 2.2)])
        group = result["groups"][0]
        self.assertEqual(group["overall_genetic_confidence"]["level"], 3)
        self.assertEqual(group["selected_record_evidence_unit_count"], 2)
        self.assertEqual(len(group["selected_record_region_ids"]), 2)
        self.assertIsNone(group["overall_genetic_confidence"]["posterior_probability"])
        self.assertFalse(group["genetic_origin_proven"])

    def test_parent_shoulder_is_structured_L2_not_multi_unit_L3(self):
        result = run([feature("F001", 1.4), feature("F002", 2.2, parent="F001")])
        group = result["groups"][0]
        self.assertEqual(group["overall_genetic_confidence"]["level"], 2)
        self.assertEqual(group["selected_record_fingerprint_count"], 2)
        self.assertEqual(group["selected_record_evidence_unit_count"], 1)

    def test_slope_break_parent_relation_is_one_structural_unit(self):
        features = [feature("F001", 2.20), feature("F002", 2.17)]
        features[1]["slope_break_relation"] = {"parent_uid": "F001", "shoulder_uid": "F002"}
        result = run(features)
        group = result["groups"][0]
        self.assertEqual(group["overall_genetic_confidence"]["level"], 2)
        self.assertEqual(group["selected_record_fingerprint_count"], 2)
        self.assertEqual(group["selected_record_evidence_unit_count"], 1)

    def test_cross_record_features_never_add_support(self):
        result = run([feature("F001", 1.0, record="R1"), feature("F002", 2.2, record="R2")])
        group = result["groups"][0]
        self.assertEqual(group["overall_genetic_confidence"]["level"], 1)
        self.assertEqual(len(group["records"]), 2)
        self.assertFalse(group["cross_record_support_added"])

    def test_Hunt_and_Clark_same_record_constraints_reach_L4_once(self):
        features = [feature("F001", 1.4154), feature("F002", 2.216)]
        natives = [clay_band(features[0]), clay_band(features[1], "AlOH_combination_pair")]
        result = run(features, natives=natives)
        group = result["groups"][0]
        self.assertEqual(group["overall_genetic_confidence"]["level"], 4)
        self.assertEqual(group["records"][0]["hunt_supported_rule_ids"], ["AlOH_combination_pair"])

    def test_real_pipeline_requires_measured_band_and_calibrated_record_for_L4(self):
        import math
        from types import SimpleNamespace
        import spectral_proposition_engine as SPE
        from card_audit.audit_synergy_consistency import audit

        x = [0.35 + i * 0.001 for i in range(1551)]
        y = [0.6 - 0.18 * math.exp(-((w - 0.80) / 0.012)**2)
             - 0.1 * math.exp(-((w - 1.48) / 0.015)**2) for w in x]
        curves = {"R1": {"sensor": "ASDFR", "measurement": "AREF", "x": x, "y": y}}
        repo = SimpleNamespace(curves=lambda _: {"curves": curves, "card": "synthetic.html"})
        fs = [feature("F001", 0.8, attributions=["malachite"]),
              feature("F002", 1.48, attributions=["malachite"])]
        for f in fs:
            f["status"] = "ok"
            f.pop("spectral_fingerprint")
        sample = {"entry": "A", "features": fs, "groups": [], "sentences": []}
        meta = {
            "acquisition_context": "laboratory", "fwhm_um": 0.004, "spectral_sampling_um": 0.001,
            "snr": 200, "wavelength_calibration": {
                "source": "synthetic", "method": "centroid", "independent_standard_scan": True,
                "valid_range_um": [0.35, 1.9],
                "standards": [{"standard_record": "STD", "independent_of_target": True,
                               "reference_um": 0.5, "measured_um": 0.5001, "uncertainty_um": 0.0002}],
            },
        }
        for metadata, mismatch, expected in ((meta, False, 4), ({}, False, 3), (meta, True, 3)):
            rows = [SPE.evaluate_feature(sample, f, repo, measurement_metadata=metadata) for f in fs]
            if mismatch:
                rows[0]["evaluation"]["records"][0]["position_compatible"] = False
            result = run(fs, rows)
            self.assertEqual(result["groups"][0]["overall_genetic_confidence"]["level"], expected)
            report = audit({"samples": [sample], "version_control": {"revision": 1}},
                           [reference(f) for f in fs], [calibration(f) for f in fs],
                           rows, result["groups"], result["summary"])
            self.assertEqual(report["issues"], [])

    def test_unrelated_Hunt_carrier_cannot_boost_mineral_source(self):
        features = [feature("F001", 1.0), feature("F002", 2.2)]
        natives = [native(f, hunt_state="candidate_supported_not_confirmed", hunt_rule="Cu2_crystal_field_band") for f in features]
        result = run(features, natives=natives)
        record = result["groups"][0]["records"][0]
        self.assertEqual(result["groups"][0]["overall_genetic_confidence"]["level"], 3)
        self.assertEqual(record["hunt_supported_rule_ids"], [])
        self.assertEqual(record["hunt_unassigned_supported_rule_ids"], ["Cu2_crystal_field_band"])
        self.assertFalse(record["unrelated_hunt_support_boosts_source_confidence"])

    def test_elemental_sulfur_edge_cannot_promote_sulfates(self):
        for label in ("Jarosite", "K-jarosite", "gypsum", "alunite", "sulfate", "sulfur-bearing"):
            self.assertFalse(SR.hunt_source_compatibility("sulfur_conduction_edge", label)["compatible"])
        self.assertTrue(SR.hunt_source_compatibility("sulfur_conduction_edge", "native sulfur")["compatible"])
        self.assertTrue(SR.hunt_source_compatibility("cinnabar_conduction_edge", "Cinnabar")["compatible"])
        self.assertFalse(SR.hunt_source_compatibility("Cu2_crystal_field_band", "copperplate")["compatible"])
        features = [feature("F001", 0.44, attributions=["jarosite"]), feature("F002", 2.26, attributions=["jarosite"])]
        result = run(features, [native(f, "candidate_supported_not_confirmed", "sulfur_conduction_edge") for f in features])
        group = result["groups"][0]
        self.assertEqual(group["records"][0]["hunt_unassigned_supported_rule_ids"], ["sulfur_conduction_edge"])
        self.assertEqual(group["overall_genetic_confidence"]["level"], 3)

    def test_L4_requires_joint_evidence_not_complementary_rows_or_geometry_alone(self):
        features = [feature("F001", 2.3), feature("F002", 1.4)]
        for missing in ("measurement_preconditions", "wavelength_axis_calibration_guard",
                        "band_2p3_cross_family_disambiguation", "continuum_division"):
            rows = [native(features[0], "candidate_supported_not_confirmed"), native(features[1])]
            guards = rows[0]["clark_context"]["guards"]
            guards[:] = [g for g in guards if g["rule_id"] != missing]
            group = run(features, rows)["groups"][0]
            self.assertEqual(group["overall_genetic_confidence"]["level"], 3)
            link = group["records"][0]["hunt_source_compatibility_rows"][0]
            self.assertIn("missing_on_record:" + missing, link["blocking_reasons"])
            self.assertEqual(link["uid"], "F001")
        rows = [native(features[0], "candidate_supported_not_confirmed"), native(features[1])]
        rows[0]["hunt_context"]["candidates"][0]["records"][0]["B_availability_state"] = "evidence_missing"
        self.assertEqual(run(features, rows)["groups"][0]["overall_genetic_confidence"]["level"], 3)

    def test_noise_replay_unresolved_does_not_remove_expert_synergy(self):
        features = [feature("F001", 1.0), feature("F002", 2.2)]
        cal = [calibration(features[0]), calibration(features[1], unresolved=True)]
        result = run(features, calibrations=cal)
        group = result["groups"][0]
        self.assertEqual(group["overall_genetic_confidence"]["level"], 3)
        self.assertEqual(group["records"][0]["algorithmic_replay_unresolved_uids"], ["F002"])

    def test_competing_mechanisms_prevent_L4(self):
        features = [feature("F001", 1.0), feature("F002", 2.2)]
        natives = [native(features[0], hunt_state="candidate_supported_not_confirmed", competition=True), native(features[1])]
        result = run(features, natives=natives)
        self.assertEqual(result["groups"][0]["overall_genetic_confidence"]["level"], 3)

    def test_absent_and_process_only_features_do_not_form_positive_group(self):
        features = [feature("F001", 1.9, polarity="absent"), feature("F002", 1.0, attributions=["Fe2+"])]
        result = run(features)
        self.assertEqual(result["groups"], [])
        self.assertEqual(len(result["summary"]["valid_absent_features_kept_as_constraints"]), 1)
        self.assertEqual(len(result["summary"]["ungrouped_valid_present_features"]), 1)

    def test_REE_and_electronic_process_labels_are_not_mineral_source_groups(self):
        features = [feature("F001", 1.0, attributions=["REE"]), feature("F002", 0.7, attributions=["f-f"])]
        result = run(features)
        self.assertEqual(result["groups"], [])
        self.assertEqual(len(result["summary"]["ungrouped_valid_present_features"]), 2)
        self.assertFalse(result["summary"]["carrier_only_labels_form_mineral_source_groups"])

    def test_case_aliases_share_one_group_and_preserve_source_spellings(self):
        features = [feature("F001", 1.0, attributions=["Chlorite"]), feature("F002", 2.2, attributions=["chlorite"])]
        result = run(features)
        self.assertEqual(len(result["groups"]), 1)
        self.assertEqual(result["groups"][0]["overall_genetic_confidence"]["level"], 3)
        self.assertEqual(result["groups"][0]["source_label_aliases"], ["Chlorite", "chlorite"])

    def test_alternative_valence_spelling_is_still_carrier_only(self):
        features = [feature("F001", 1.0, attributions=["Fe+2"])]
        result = run(features)
        self.assertEqual(result["groups"], [])
        self.assertEqual(len(result["summary"]["ungrouped_valid_present_features"]), 1)

    def test_multi_attribution_is_not_independent_fingerprint_evidence(self):
        features = [feature("F001", 1.0, attributions=["kaolinite", "muscovite"])]
        result = run(features)
        self.assertEqual(len(result["groups"]), 2)
        self.assertEqual(result["summary"]["unique_grouped_fingerprint_count"], 1)
        self.assertEqual(result["summary"]["source_membership_count"], 2)

    def test_invalid_reference_fails_closed(self):
        features = [feature("F001", 1.0)]
        refs = [reference(features[0])]
        refs[0]["expert_feature_validity"] = "invalid"
        library = {"version_control": {"revision": 1}, "samples": [{"entry": "A", "features": features, "groups": [], "sentences": []}]}
        with self.assertRaisesRegex(ValueError, "invalid feature reference"):
            SR.evaluate_synergy(library, refs, [calibration(features[0])], [native(features[0])])

    def test_Clark_evidence_does_not_leak_between_records(self):
        features = [
            feature("F001", 1.4154, record="R1"), feature("F002", 2.216, record="R1"),
            feature("F003", 1.4154, record="R2"), feature("F004", 2.216, record="R2"),
        ]
        natives = []
        for f in features:
            row = clay_band(f, "AlOH_combination_pair" if f["wavelength"] > 2 else None)
            row["evaluation"]["records"] = [
                {"record": name, "status": "ok", "position_compatible": True,
                 "cr_band_pos": f["wavelength"]} for name in ("R1", "R2")
            ]
            for guard in row["clark_context"]["guards"]:
                guard["record_evidence_review"] = [{
                    "record": "R1", "satisfied": ["observed"], "missing": [],
                }]
            natives.append(row)
        result = run(features, natives=natives)
        group = result["groups"][0]
        records = {row["record"]: row for row in group["records"]}
        self.assertEqual(records["R1"]["level"], 4)
        self.assertEqual(records["R2"]["level"], 3)
        self.assertEqual(records["R2"]["clark_physical_satisfied_rule_ids"], [])
        self.assertEqual(records["R2"]["clark_unassigned_satisfied_rule_ids"],
                         ["band_2p3_cross_family_disambiguation", "continuum_division", "water_hydroxyl_pair"])

    def test_expert_model_can_raise_same_region_multi_unit_to_L3(self):
        features = [
            feature("F001", 2.20, attributions=[], sentences=["S01"]),
            feature("F002", 2.21, attributions=[], sentences=["S02"]),
        ]
        features[0]["entry"] = features[1]["entry"] = "Kaol+Musc_intimate CU93-5C"
        sample = {"entry": "Kaol+Musc_intimate CU93-5C", "features": features, "groups": [], "sentences": []}
        library = {"version_control": {"revision": 1}, "samples": [sample]}
        refs = []
        for f in features:
            row = reference(f)
            row["identity"]["entry"] = sample["entry"]
            refs.append(row)
        cal = []
        natives = []
        for f in features:
            c, n = calibration(f), native(f)
            c["identity"]["entry"] = n["identity"]["entry"] = sample["entry"]
            cal.append(c)
            natives.append(n)
        result = SR.evaluate_synergy(library, refs, cal, natives)
        model = next(group for group in result["groups"] if group["source_kind"] == "expert_genetic_model")
        self.assertEqual(model["overall_genetic_confidence"]["level"], 3)


if __name__ == "__main__":
    unittest.main()
