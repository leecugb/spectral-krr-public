"""Cross-layer tests for expert constraints, geometry protocols and interval-first retrieval."""
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_synergistic_reasoning as T
import test_fingerprint_match as TF
import checked_spectrum_query as Q
import expert_reasoning as ER
import spectral_proposition_engine as SPE
from card_audit.audit_synergy_consistency import audit


class IntegratedTests(unittest.TestCase):
    def test_unassigned_preserves_observation_and_labels_without_group(self):
        f = T.feature("F010", 1.4135, attributions=["dickite", "muscovite"])
        f.update(semantic="an unassigned absorption at 1.4135 µm", attribution_modes=["and"])
        result = T.run([f])
        self.assertFalse(result["groups"])
        self.assertEqual(result["summary"]["ungrouped_valid_present_features"], [{"entry": "A", "uid": "F010"}])
        self.assertEqual(result["summary"]["attribution_scope_restrictions"][0]["attribution_scope"]["labels"],
                         ["dickite", "muscovite"])

    def test_competing_labels_cannot_supply_additional_support_or_hunt_trigger(self):
        fs = [T.feature("F001", 1.4154), T.feature("F002", 2.216, attributions=["kaolinite", "dickite"])]
        rows = [T.clay_band(fs[0]), T.clay_band(fs[1], "AlOH_combination_pair", ["kaolinite"])]
        fs[1]["attribution_modes"] = ["or"]
        restricted = T.run(fs, rows)
        self.assertTrue(all(g["overall_genetic_confidence"]["level"] == 1 for g in restricted["groups"]))
        self.assertTrue(all(g["records"][0]["unresolved_source_uids"] == ["F002"] for g in restricted["groups"]))
        self.assertTrue(all(not g["records"][0]["joint_hunt_clark_rule_ids"] for g in restricted["groups"]))
        fs[1]["attribution_modes"] = ["and"]
        group = next(g for g in T.run(fs, rows)["groups"] if g["source_label"] == "kaolinite")
        self.assertEqual(group["overall_genetic_confidence"]["level"], 4)
        self.assertFalse(group["records"][0]["members"][1]["attribution_scope"]["coexistence_proven"])

    def test_iron_related_is_a_carrier_only(self):
        result = T.run([T.feature("F001", 0.46, attributions=["epidote", "chlorite", "fe-related"])])
        self.assertEqual({g["source_label"] for g in result["groups"]}, {"epidote", "chlorite"})

    def test_imt_nested_pair_is_one_unit_and_incomplete_model(self):
        fs = [T.feature("F003", 2.26, attributions=["illite"]), T.feature("F006", 2.21, attributions=["illite"])]
        sample = {"entry": "Illite IMt-1", "features": fs, "sentences": [], "groups": []}
        lib = {"samples": [sample], "version_control": {"revision": 1}}
        refs, cal, native = [[make(f) for f in fs] for make in (T.reference, T.calibration, T.native)]
        for row in refs + cal + native:
            row["identity"]["entry"] = sample["entry"]
        result = T.SR.evaluate_synergy(lib, refs, cal, native)
        for g in result["groups"]:
            self.assertEqual(g["selected_record_evidence_unit_count"], 1)
            self.assertEqual(g["overall_genetic_confidence"]["level"], 2)
        model = next(g for g in result["groups"] if g["model_id"])
        coverage = model["records"][0]["model_role_coverage"]
        self.assertIn("F004", coverage["missing_on_this_record"])
        self.assertFalse(coverage["role_coverage_complete"])
        def issues():
            return audit(lib, refs, cal, native, result["groups"], result["summary"])["issues"]
        self.assertFalse(issues())
        model["records"][0]["supporting_uids"].clear()
        self.assertIn("source_support_scope_mismatch", {x["code"] for x in issues()})

    def test_wrong_record_and_null_statistics_cannot_qualify_saturation(self):
        f = T.feature("F001", 0.44)
        f.update(feature_type="feature_region", interval=[0.3, 0.55], semantic="saturated features")
        sample = {"entry": "A", "features": [f], "sentences": [], "groups": []}
        packet = SPE.SS.build_packet(sample, f)
        records = [{"record": "R1", "statistics": None, "observation_qualified": False},
                   {"record": "R2", "statistics": {"linear_slope": 0.2}, "observation_qualified": True}]
        def status():
            ctx = ER.evaluate_expert_context(sample, f, packet, evaluation={"records": records})
            return next(x["status"] for x in ctx["guards"] if x["rule_id"] == "saturation_region_renyolds")
        self.assertEqual(status(), "evidence_missing")
        records[0].update(statistics={"linear_slope": 0.2}, observation_qualified=True)
        self.assertEqual(status(), "satisfied")

    def test_saved_interval_cannot_replace_declared_interval(self):
        f = T.feature("F001", 0.42)
        f["vector"] = {"start": 0.31, "end": 0.54}
        f["spectral_fingerprint"]["parts"][0].update(left=0.31, right=0.54)
        packet = {"source_proposition": {"target": {"interval": [0.3, 0.55]}}}
        curves = {"R1": {"sensor": "ASDFR", "x": [i / 100 for i in range(31, 55)],
                         "y": [0.2 + i / 1000 for i in range(24)]}}
        result = SPE.evaluate_region(packet, curves)
        SPE._review_saved_region(f, packet, curves, result, 3)
        self.assertEqual(result["state"], "region_unresolved_no_usable_coverage")
        self.assertTrue(result["saved_interval_review"]["records"][0]["observation_qualified"])
        self.assertFalse(result["saved_interval_review"]["satisfies_full_extent"])

    def test_saved_peak_protocol_and_explicit_shoulder_precedence(self):
        f = T.feature("F004", 0.56)
        f.update(feature_type="peak", vector={"geometry_model": "endpoint_linear_continuum_cr_max"})
        packet = {"source_proposition": {"type": "peak_observation", "target": {"wavelength": 0.56}}}
        self.assertEqual(ER.execution_scope({"entry": "A"}, f, packet)["execution_type"],
                         "fingerprint_endpoint_linear_CR_peak")
        missing = SPE.evaluate_fingerprint_endpoint_peak(f, packet, {"R2": {"sensor": "ASDFR"}})
        self.assertFalse(missing["records"][0]["observation_qualified"])
        f["geometry_profile"] = "fingerprint_truncated_CR_shoulder_morphology_v1"
        self.assertEqual(ER.execution_scope({"entry": "A"}, f, packet)["execution_type"],
                         "fingerprint_truncated_CR_shoulder")


class QueryTests(unittest.TestCase):
    def setUp(self):
        fixture = TF.FingerprintMatchRegression("runTest")
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        self.x, self.y = fixture.x, fixture.y
        self.part = Q.FM.feature_fingerprints(fixture.feature)[0]
        self.protocol = "BECK/AREF/band/endpoint_windows"
        self.rules = {self.protocol: fixture.constraints}
        self.row = {"entry": "Synthetic", "uid": "F001", "unit_id": "unit1", "sensor": "BECK",
                    "measurement": "AREF", "interval_um": [0.90, 1.05], "reference_center_um": 0.954,
                    "protocol": self.protocol, "source_record": "reference", "card": "001_Synthetic.html",
                    "source_ids": ["attribution:test"], "attribution_scope": {"source_support_allowed": True}}
        self.index = {"rows": [(self.part, self.row)], "checked_count": 1,
                      "library_revision": 1, "reference_sha256": "test"}

    def query(self, **options):
        kwargs = dict(sensor="BECK", measurement="AREF", policies=self.rules, index=self.index)
        kwargs.update(options)
        return Q.query(self.x, self.y, [], **kwargs)

    def test_direct_match_without_free_detections(self):
        result = self.query()
        self.assertEqual(result["accepted_count"], 1)
        self.assertFalse(result["candidates"][0]["free_detector_nearby"])
        self.assertFalse(result["reference_level_inherited"])
        self.assertEqual(result["source_candidates"][0]["distinct_pair_count"], 1)
        self.assertEqual(self.query(exclude_entry="synthetic")["accepted_count"], 0)

    def test_missing_or_incompatible_protocol_is_never_a_match(self):
        for args in ({"policies": {}}, {"sensor": None}, {"measurement": None}, {"sensor": "ASDFR"},
                     {"measurement": "RREF"}, {"policies": {"ASDFR": self.rules[self.protocol]}}):
            self.assertEqual(self.query(**args)["accepted_count"], 0)
        self.assertEqual(self.query(policies={})["candidates"][0]["reason"], "constraints_not_declared")
        with self.assertRaises(ValueError):
            self.query(policies={self.protocol: {"fit_constraint": "x"}})

    def test_flat_spectrum_or_gap_yields_no_support(self):
        old = self.y
        self.y = [0.5] * len(self.x)
        self.assertFalse(self.query()["candidates"])
        self.y = [None if 0.93 < x < 0.98 else y for x, y in zip(self.x, old)]
        self.assertEqual(self.query()["state"], "invalid_target_record")
        self.y = [float("nan") if 0.93 < x < 0.98 else y for x, y in zip(self.x, old)]
        result = self.query()
        self.assertEqual(result["accepted_count"], 0)
        self.assertEqual(result["review_trace"][0]["constraint_result"], "evidence_missing_coverage")

    def test_declared_end_between_channels_uses_common_samples(self):
        self.part["x"] = self.part["x"][self.part["x"] <= 1.045]
        self.part["y"] = self.part["y"][:len(self.part["x"])]
        result = self.query()
        self.assertEqual(result["accepted_count"], 1)
        self.assertAlmostEqual(result["candidates"][0]["compared_interval_um"][1], 1.045)
        self.assertEqual(result["candidates"][0]["interval_um"], [0.9, 1.05])

    def test_same_target_cannot_support_two_reference_units(self):
        other = dict(self.row, uid="F002", unit_id="unit2")
        self.index["rows"].append((self.part, other))
        self.assertEqual(self.query()["source_candidates"][0]["distinct_pair_count"], 1)
        self.row["attribution_scope"]["source_support_allowed"] = False
        self.assertFalse(self.query()["source_candidates"])

    def test_batch_matches_single_record_evaluator(self):
        raw = {"sensor": "BECK", "measurement": "AREF", "x": self.x, "y": self.y}
        matcher = Q.FM.TargetMatcher("R", raw)
        for rules in (None, {}, self.rules[self.protocol]):
            self.assertEqual(matcher.evaluate(self.part, constraints=rules),
                             Q.FM.evaluate_fingerprint_part(self.part, "R", raw, constraints=rules))

    def test_stale_or_partial_index_is_not_silently_used(self):
        with mock.patch.object(Q, "current_index", side_effect=ValueError("stale")):
            result = self.query(index=None)
        self.assertEqual(result["state"], "reference_compilation_unresolved")
        self.assertFalse(result["candidates"])


if __name__ == "__main__":
    unittest.main()
