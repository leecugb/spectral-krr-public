"""Same-record clay decisions and their interaction with the Hunt/Clark gate."""
import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_synergistic_reasoning as T
import clay_structural_inference as CSI
from card_audit.audit_synergy_consistency import audit


def pair(label="kaolinite", wavelengths=(1.4154, 2.216), rule="AlOH_combination_pair", **kw):
    fs = [T.feature("F001", wavelengths[0], attributions=[label]),
          T.feature("F002", wavelengths[1], attributions=[label], **kw)]
    return fs, [T.clay_band(fs[0]), T.clay_band(fs[1], rule)]


def record(result):
    return result["groups"][0]["records"][0]


def decision(result):
    return record(result)["clay_structural_decision"]


def guard(row, name):
    return next(g for g in row["clark_context"]["guards"] if g["rule_id"] == name)


class ClayStructuralInferenceTests(unittest.TestCase):
    def test_registry_contract_and_unresolved_mir(self):
        definitions = {r["feature_id"]: r for r in T.CIR.load_registry()["features"]}
        self.assertEqual(len({p[0] for p in CSI.PROFILES}), len(CSI.PROFILES))
        for _, labels, _, first, second in CSI.PROFILES:
            self.assertTrue(set(labels) <= CSI.CLAY_LABELS)
            for code in first + second:
                self.assertEqual(definitions[code]["assignment_status"], "literature_assignment")
                self.assertEqual(definitions[code]["regime"], "NIR")
        fs, rows = pair()
        result = T.run(fs, rows)
        self.assertEqual(record(result)["level"], 4)
        self.assertEqual(decision(result)["state"], "qualified_nir_candidate")
        self.assertEqual(decision(result)["mir_state"], "unresolved_missing_independent_endpoints")
        self.assertFalse(decision(result)["site_occupancy_proven"])
        self.assertEqual(decision(result)["site_class_hypothesis"], "dioctahedral")
        self.assertFalse(any(r["physical_absence_inferred"] for r in result["clay_records"][0]["mir_nir_relations"]))
        rows[0].pop("clay_ir_context")
        self.assertEqual(record(T.run(fs, rows))["level"], 3)

    def test_aloh_outside_guard_requires_explicit_shortwave_result(self):
        fs, rows = pair()
        cross = guard(rows[1], "band_2p3_cross_family_disambiguation")
        cross.update(status="not_applicable", state="outside_2.3um_cross_family_window")
        companion = {"state": "satisfied", "alternatives": [
            {"record": "R1", "state": "satisfied", "band_pos": 2.30}]}
        rows[1]["hunt_context"]["candidates"][0]["records"][0]["trace_by_id"] = {
            "companion_near_2p3_or_2p4": companion}
        self.assertEqual(record(T.run(fs, rows))["level"], 3)
        companion["alternatives"].append({"record": "R2", "state": "satisfied", "band_pos": 2.40})
        self.assertEqual(record(T.run(fs, rows))["level"], 3)
        companion["alternatives"][1]["record"] = "R1"
        self.assertEqual(record(T.run(fs, rows))["level"], 4)
        for key, value in (("status", "evidence_missing"), ("state", "other")):
            old = cross[key]
            cross[key] = value
            self.assertEqual(record(T.run(fs, rows))["level"], 3)
            cross[key] = old
        rows[1]["clay_ir_context"]["declared_target_um"] = 2.30
        self.assertEqual(record(T.run(fs, rows))["level"], 3)

    def test_independent_mir_and_nir_endpoints(self):
        fs, rows = pair("pyrophyllite", (1.3937, 2.1668))
        fs.append(T.feature("F003", 2.7218, attributions=["pyrophyllite"]))
        rows.append(T.clay_band(fs[-1]))
        result = T.run(fs, rows)
        self.assertEqual(len(decision(result)["mir_nir_witnesses"]), 2)
        self.assertEqual(decision(result)["mir_state"], "qualified_relation_not_confirmation")
        self.assertFalse(result["clay_records"][0]["mineral_identity_proven"])
        fs[-1]["parent_uid"] = "F001"
        self.assertEqual(len(decision(T.run(fs, rows))["mir_nir_witnesses"]), 1)
        fs[-1]["source"]["record"] = "R2"
        rows[-1] = T.clay_band(fs[-1])
        self.assertEqual(T.run(fs, rows)["summary"]["clay_independent_MIR_NIR_witnesses"], 0)

    def test_synthetic_curve_reaches_l4_only_without_structural_ambiguity(self):
        import math
        from types import SimpleNamespace
        from test_hunt_rules import qualified_metadata
        import spectral_proposition_engine as SPE

        meta = qualified_metadata()
        meta.update(fwhm_um=0.004, spectral_sampling_um=0.001, snr=200, wavelength_calibration={
            "source": "synthetic", "method": "centroid", "independent_standard_scan": True,
            "valid_range_um": [0.35, 2.5], "standards": [{
                "standard_record": "STD", "independent_of_target": True,
                "reference_um": 0.5, "measured_um": 0.5001, "uncertainty_um": 0.0002,
            }],
        })
        x = [0.35 + i * 0.001 for i in range(2151)]
        for center, expected in ((2.216, 4), (2.209, 3)):
            fs, _ = pair(wavelengths=(1.4154, center))
            for f in fs:
                f.pop("spectral_fingerprint")
            sample = {"entry": "A", "features": fs, "groups": ["kaolinite"], "sentences": []}
            y = [0.65 - sum(0.10 * math.exp(-((w-t)/0.008)**2)
                            for t in (1.4154, 1.902, center, 2.40)) for w in x]
            curves = {"R1": {"sensor": "ASDFR", "measurement": "AREF", "x": x, "y": y}}
            repo = SimpleNamespace(curves=lambda _: {"curves": curves, "card": "synthetic.html"})
            rows = [SPE.evaluate_feature(sample, f, repo, measurement_metadata=meta) for f in fs]
            result = T.run(fs, rows)
            self.assertIn("AlOH_combination_pair", record(result)["hunt_supported_rule_ids"])
            self.assertEqual(record(result)["level"], expected)
            self.assertFalse(result["groups"][0]["mineral_identity_proven"])
            link = next(v for v in record(result)["hunt_source_compatibility_rows"]
                        if v["rule_id"] == "AlOH_combination_pair")
            self.assertEqual(link["clay_profiles"], ["kaolinite_inner_OH"] if expected == 4 else [])
            check = audit({"samples": [sample], "version_control": {"revision": 1}},
                          [T.reference(f) for f in fs], [T.calibration(f) for f in fs],
                          rows, result["groups"], result["summary"], result["clay_records"])
            self.assertFalse(check["issues"])

    def test_record_unit_source_and_same_trigger_are_required(self):
        for kw in ({"parent": "F001"}, {"record": "R2"}, {"polarity": "absent"}):
            fs, rows = pair(**kw)
            self.assertEqual(T.run(fs, rows)["summary"]["clay_nir_pair_count"], 0)
        fs, rows = pair()
        rows[0] = T.clay_band(fs[0], "AlOH_combination_pair")
        rows[1] = T.clay_band(fs[1])
        self.assertEqual(record(T.run(fs, rows))["level"], 3)
        fs[0]["attributions"] = ["muscovite"]
        result = T.run(fs, rows)
        self.assertTrue(result["clay_records"][0]["nir_pairs"])
        self.assertFalse(any(r["clay_structural_decision"]["nir_candidates"]
                             for g in result["groups"] for r in g["records"]))

    def test_saved_expert_semantics_cannot_be_replaced_by_current_card_label(self):
        fs, rows = pair()
        refs = [T.reference(f) for f in fs]
        refs[1]["source_proposition"]["attribution_candidates"][0]["label"] = "dickite"
        sample = {"entry": "A", "features": fs, "groups": ["kaolinite"], "sentences": []}
        result = T.SR.evaluate_synergy({"version_control": {"revision": 1}, "samples": [sample]},
                                      refs, [T.calibration(f) for f in fs], rows)
        self.assertTrue(result["clay_records"][0]["nir_pairs"])
        self.assertFalse(decision(result)["nir_candidates"])
        self.assertEqual(record(result)["level"], 3)

    def test_unchecked_stale_endpoint_or_mismatch_never_votes(self):
        fs, rows = pair()
        for mode in ("unchecked", "stale", "endpoint", "measured", "duplicate", "position"):
            refs, copy_rows = [T.reference(f) for f in fs], copy.deepcopy(rows)
            obs = copy_rows[0]["evaluation"]["records"][0]
            if mode == "unchecked":
                refs[0]["fingerprint_available_checkbox_checked"] = False
            elif mode == "stale":
                copy_rows[0]["clay_ir_registry_sha256"] = "x"
            elif mode == "endpoint":
                obs["cr_at_endpoint"] = True
            elif mode == "measured":
                obs["cr_band_pos"] = 1.55
            elif mode == "duplicate":
                copy_rows[0]["evaluation"]["records"].append(obs)
            else:
                obs["position_compatible"] = False
            trace = CSI.evaluate_records(refs, {("A", f["uid"]): f["uid"] for f in fs},
                                         {("A", r["identity"]["uid"]): r for r in copy_rows}, {})
            self.assertFalse(trace["A", "R1"]["nir_pairs"], mode)

    def test_measurement_and_replay_missing_do_not_remove_expert_pairs(self):
        fs, rows = pair()
        for name in ("water_hydroxyl_pair", "wavelength_axis_calibration_guard"):
            test = copy.deepcopy(rows)
            guard(test[0], name)["status"] = "evidence_missing"
            result = T.run(fs, test)
            self.assertEqual(record(result)["level"], 3)
            self.assertIn("clark:" + name, decision(result)["nir_candidates"][0]["blocking_reasons"])
        result = T.run(fs, rows, [T.calibration(fs[0], True), T.calibration(fs[1])])
        self.assertEqual(record(result)["level"], 3)
        self.assertEqual(decision(result)["state"], "nir_pair_pending_measurement")

    def test_competing_oh_and_site_profiles_block_promotion(self):
        fs, rows = pair(wavelengths=(1.4154, 2.209))
        result = T.run(fs, rows)
        self.assertEqual(decision(result)["state"], "competing_structural_profiles")
        self.assertEqual(record(result)["level"], 3)
        fs, rows = pair("talc", (1.3916, 2.3127), "MgOH_combination_pair")
        result = T.run(fs, rows)
        self.assertEqual(decision(result)["state"], "competing_cation_sites")
        self.assertEqual(decision(result)["site_class_hypothesis"], "trioctahedral")
        self.assertEqual(record(result)["level"], 3)
        fs, rows = pair("montmorillonite", (1.417, 2.2124))
        result = T.run(fs, rows)
        self.assertTrue({"AlMgOH", "AlFe3+OH"} <= set(decision(result)["nir_candidates"][0]["site_alternatives"]))
        self.assertEqual(record(result)["level"], 3)

    def test_water_is_not_a_metal_oh_pair(self):
        fs, rows = pair("sepiolite", (1.4085, 1.9179), "MgOH_combination_pair")
        result = T.run(fs, rows)
        self.assertEqual(decision(result)["state"], "competing_water_environments")
        self.assertEqual(decision(result)["nir_candidates"][0]["carrier"], "H2O")
        self.assertEqual(decision(result)["mir_state"], "no_registered_relation")
        self.assertLess(record(result)["level"], 4)
        fs, rows = pair("montmorillonite", (1.462, 1.9048))
        self.assertIn("interlayer_hydrogen_bonded",
                      decision(T.run(fs, rows))["nir_candidates"][0]["water_environments"])
        fs, rows = pair("halloysite", (1.3899, 1.9131))
        result = T.run(fs, rows)
        self.assertIn("adsorbed", result["clay_records"][0]["observations"][1]["water_environments"])
        self.assertFalse(decision(result)["nir_candidates"])

    def test_debated_and_proposed_assignments_excluded(self):
        for label, value, code in (("kaolinite", 1.385, "KAO-025"), ("chlorite", 2.31, "CHL-013")):
            f = T.feature("F001", value, attributions=[label])
            trace = T.run([f], [T.clay_band(f)])["clay_records"][0]["observations"][0]
            self.assertIn(code, trace["review_only_ids"])
            self.assertNotIn(code, trace["matched_ids"])

    def test_audit_replays_source_and_disallows_forged_support(self):
        fs, rows = pair()
        result = T.run(fs, rows)
        sample = {"entry": "A", "features": fs, "groups": [], "sentences": []}
        def issues():
            report = audit({"samples":[sample], "version_control":{"revision":1}},
                           [T.reference(f) for f in fs], [T.calibration(f) for f in fs], rows,
                           result["groups"], result["summary"], result["clay_records"])
            return {i["code"] for i in report["issues"]}
        self.assertFalse(issues())
        decision(result)["nir_candidates"].clear()
        result["clay_records"][0]["nir_pairs"].clear()
        record(result)["hunt_source_compatibility_rows"][0]["clay_profiles"] = ["invented"]
        self.assertTrue({"clay_record_trace_mismatch", "clay_source_decision_mismatch",
                         "invalid_joint_constraints"} <= issues())


if __name__ == "__main__":
    unittest.main()
