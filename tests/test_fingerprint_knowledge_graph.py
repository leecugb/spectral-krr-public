#!/usr/bin/env python3
"""Regression tests for source-mineral and mechanism fingerprint links."""
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import fingerprint_knowledge_graph as FKG
import fingerprint_reasoning as FR
import spectral_semantics as SS
from test_fingerprint_reasoning import feature_result, rule


class FingerprintKnowledgeGraphRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.library = json.loads((ROOT / "sample_parse_library.json").read_text(encoding="utf-8"))

    def sample(self, entry):
        return next(sample for sample in self.library["samples"] if sample["entry"] == entry)

    def test_source_mineral_is_provenance_not_target_identity(self):
        sample = self.sample("Goethite MPCMA2-C M-Crsgrad2")
        feature = next(row for row in sample["features"] if row["uid"] == "F009")
        context = FKG.feature_context(sample, feature)
        self.assertEqual(context["source_mineral"]["id"], "goethite")
        self.assertEqual(context["source_mineral"]["basis"], "reviewed_library_sample_groups")
        self.assertFalse(context["source_mineral"]["target_sample_mineral_inherited"])
        self.assertEqual(context["attribution_candidates"][0]["label"], "jarosite")
        self.assertFalse(context["target_H_inheritance_allowed"])
        self.assertFalse(context["writeback_eligible"])

    def test_expert_mechanism_links_and_membership_scope_are_preserved(self):
        sample = self.sample("Illite IMt-1")
        graph = FKG.build_sample_graph(sample)
        f006 = next(row for row in graph["feature_contexts"] if row["identity"]["uid"] == "F006")
        self.assertEqual(f006["mechanism_memberships"][0]["model_id"], "illite_imt1_fe_rich_model")
        self.assertEqual(f006["mechanism_memberships"][0]["membership_scope"], "diagnostic_combination_member")
        self.assertIn("parent_nested_long_side_FeOH_shoulder", {
            link["type"] for link in f006["mechanism_links"]
        })
        self.assertIn("expert_given_mechanism_link", {edge["type"] for edge in graph["edges"]})
        self.assertFalse(graph["summary"]["target_mineral_inheritance_allowed"])

    def test_card_level_model_does_not_imply_diagnostic_membership(self):
        sample = self.sample("Goethite MPCMA2-C M-Crsgrad2")
        feature = next(row for row in sample["features"] if row["uid"] == "F009")
        context = FKG.feature_context(sample, feature)
        membership = context["mechanism_memberships"][0]
        self.assertEqual(membership["membership_scope"], "card_level_source_context")
        self.assertFalse(membership["diagnostic_combination_member"])

    def test_combination_reports_connections_without_changing_H(self):
        results = {}
        for uid in ("F001", "F002"):
            result = feature_result(uid, {"R1": "fingerprint_present_on_qualified_record"})
            result["knowledge_context"] = {
                "source_mineral": {"label": "goethite", "id": "goethite"},
                "mechanism_memberships": [{"model_id": "layered_transmission_goethite"}],
                "mechanism_links": [{"from": ["F001"], "to": ["F002"], "type": "coexisting", "basis": "expert_given", "support_effect": "mechanistic_coherence"}],
            }
            results[uid] = result
        result = FR.evaluate_rule(rule(), results)
        profile = result["records"][0]["source_knowledge_profile"]
        self.assertEqual(profile["compatible_source_mineral_group_count"], 1)
        self.assertEqual(profile["source_mineral_groups"][0]["compatible_uids"], ["F001", "F002"])
        self.assertEqual(profile["compatible_mechanism_model_ids"], ["layered_transmission_goethite"])
        self.assertEqual(profile["source_mechanism_link_count"], 1)
        coherence = result["records"][0]["mechanistic_coherence"]
        self.assertEqual(coherence["status"], "strengthened_by_qualified_declared_relation")
        self.assertEqual(coherence["qualified_relation_count"], 1)
        self.assertEqual(coherence["support_scale"], "ordinal_mechanistic_coherence_only")
        self.assertFalse(coherence["statistical_confidence_computed"])
        self.assertFalse(coherence["independent_evidence_established"])
        self.assertFalse(coherence["candidate_state_changed"])
        self.assertTrue(profile["source_context_only_not_target_attribution"])
        self.assertEqual(result["state"], "candidate_supported_not_confirmed")
        self.assertEqual(result["H_state"], "candidate_not_independently_confirmed")
        blocked = FR.evaluate_rule(rule(required_external_evidence=["independent_phase_evidence"]), results)
        self.assertEqual(blocked["state"], "unresolved_required_evidence_missing")
        self.assertEqual(
            blocked["records"][0]["mechanistic_coherence"]["status"],
            "strengthened_by_qualified_declared_relation",
        )

    def test_missing_context_does_not_block_existing_combination(self):
        result = FR.evaluate_rule(rule(), {
            "F001": feature_result("F001", {"R1": "fingerprint_present_on_qualified_record"}),
            "F002": feature_result("F002", {"R1": "fingerprint_present_on_qualified_record"}),
        })
        profile = result["records"][0]["source_knowledge_profile"]
        self.assertEqual(profile["source_context_supplied_uid_count"], 0)
        self.assertEqual(profile["compatible_source_mineral_group_count"], 0)
        self.assertEqual(result["state"], "candidate_supported_not_confirmed")

    def test_semantic_projection_exposes_source_graph_edges(self):
        sample = self.sample("Goethite MPCMA2-C M-Crsgrad2")
        feature = next(row for row in sample["features"] if row["uid"] == "F001")
        packet = SS.build_packet(sample, feature)
        self.assertEqual(packet["source_knowledge"]["source_mineral"]["id"], "goethite")
        edge_types = {edge["type"] for edge in SS.build_edges(packet)}
        self.assertIn("has_source_mineral_context", edge_types)
        self.assertIn("has_expert_mechanism_model_context", edge_types)
        self.assertIn("expert_given_mechanism_link", edge_types)

    def test_all_card_level_source_labels_are_preserved_without_feature_attribution(self):
        sample = self.sample("Alum. 33+ Kaol. 33+ Musc. 33 AMX2")
        graph = FKG.build_sample_graph(sample)
        context = graph["feature_contexts"][0]
        source = context["source_mineral"]
        self.assertEqual(source["ids"], ["muscovite", "kaolinite", "alunite"])
        self.assertTrue(source["multi_source_context"])
        self.assertEqual(
            source["membership_scope"],
            "card_level_source_context_not_feature_specific_attribution",
        )
        feature_node = f"{sample['entry']}:{context['identity']['uid']}"
        destinations = {
            edge["to"] for edge in graph["edges"]
            if edge["from"] == feature_node and edge["type"] == "has_source_mineral_context"
        }
        self.assertEqual(destinations, {
            "source_mineral:muscovite", "source_mineral:kaolinite", "source_mineral:alunite",
        })
        packet = SS.build_packet(sample, sample["features"][0])
        semantic_destinations = {
            edge["to"] for edge in SS.build_edges(packet)
            if edge["type"] == "has_source_mineral_context"
        }
        self.assertEqual(semantic_destinations, destinations)
        self.assertFalse(source["target_sample_mineral_inherited"])

    def test_multi_source_context_is_not_support_independence_or_candidate_ranking(self):
        results = {}
        for uid, labels, ids in (
            ("F001", ["muscovite", "kaolinite"], ["muscovite", "kaolinite"]),
            ("F002", ["muscovite"], ["muscovite"]),
        ):
            result = feature_result(uid, {"R1": "fingerprint_present_on_qualified_record"})
            result["knowledge_context"] = {"source_mineral": {"labels": labels, "ids": ids}}
            results[uid] = result
        result = FR.evaluate_rule(rule(), results)
        profile = result["records"][0]["source_knowledge_profile"]
        self.assertEqual(result["state"], "candidate_supported_not_confirmed")
        self.assertEqual(profile["compatible_source_mineral_group_count"], 2)
        self.assertFalse(profile["source_mineral_diversity_is_independence"])
        self.assertFalse(profile["source_mineral_group_count_is_evidence_count"])
        self.assertEqual(
            result["records"][0]["mechanistic_coherence"]["status"],
            "not_established",
        )
        contract = result["hypothesis_contract"]
        self.assertFalse(contract["source_network_selects_candidates"])
        self.assertFalse(contract["source_network_adds_support"])
        self.assertFalse(contract["candidate_ranking_performed"])
        self.assertEqual(contract["outside_registry_hypotheses"], "not_evaluated_not_disproven")

    def test_source_network_cannot_rescue_required_missing_evidence(self):
        results = {}
        for uid, state in (
            ("F001", "fingerprint_present_on_qualified_record"),
            ("F002", "evidence_missing"),
        ):
            result = feature_result(uid, {"R1": state})
            result["knowledge_context"] = {
                "source_mineral": {"labels": ["goethite"], "ids": ["goethite"]},
                "mechanism_memberships": [{"model_id": "candidate_only"}],
            }
            results[uid] = result
        result = FR.evaluate_rule(rule(), results)
        self.assertEqual(result["state"], "unresolved_required_evidence_missing")
        self.assertEqual(result["records"][0]["missing_uids"], ["F002"])
        self.assertEqual(result["hypothesis_contract"]["ordered_observations"], [
            "fingerprint:F001", "fingerprint:F002",
        ])

    def test_incomplete_and_cross_record_relations_do_not_strengthen_coherence(self):
        link = {
            "from": ["F001"], "to": ["F002"], "type": "coexisting",
            "basis": "expert_given", "support_effect": "mechanistic_coherence",
        }
        cases = {
            "missing_endpoint": (
                {"R1": "fingerprint_present_on_qualified_record"},
                {"R1": "evidence_missing"},
            ),
            "cross_record": (
                {"R1": "fingerprint_present_on_qualified_record"},
                {"R2": "fingerprint_present_on_qualified_record"},
            ),
        }
        for name, (first_states, second_states) in cases.items():
            with self.subTest(name=name):
                results = {}
                for uid, states in (("F001", first_states), ("F002", second_states)):
                    result = feature_result(uid, states)
                    result["knowledge_context"] = {"mechanism_links": [link]}
                    results[uid] = result
                evaluated = FR.evaluate_rule(rule(), results)
                self.assertEqual(evaluated["state"], "unresolved_required_evidence_missing")
                for record in evaluated["records"]:
                    coherence = record["mechanistic_coherence"]
                    self.assertEqual(coherence["status"], "not_established")
                    self.assertEqual(coherence["qualified_relation_count"], 0)

    def test_symbolic_endpoints_and_untyped_links_cannot_add_coherence(self):
        links = (
            {
                "from": ["goethite_coating"], "to": ["underlying_jarosite"],
                "type": "masking", "basis": "expert_given",
                "support_effect": "mechanistic_coherence",
                "expected_status": "context_only_not_all_endpoints_are_rule_observations",
            },
            {
                "from": ["F001"], "to": ["F002"], "type": "competition",
                "basis": "expert_given", "support_effect": None,
                "expected_status": "context_only_support_effect_not_declared",
            },
        )
        for link in links:
            with self.subTest(status=link["expected_status"]):
                expected_status = link["expected_status"]
                link = {key: value for key, value in link.items() if key != "expected_status"}
                results = {}
                for uid in ("F001", "F002"):
                    result = feature_result(uid, {"R1": "fingerprint_present_on_qualified_record"})
                    result["knowledge_context"] = {"mechanism_links": [link]}
                    results[uid] = result
                evaluated = FR.evaluate_rule(rule(), results)
                coherence = evaluated["records"][0]["mechanistic_coherence"]
                self.assertEqual(coherence["status"], "not_established")
                self.assertEqual(coherence["relation_traces"][0]["status"], expected_status)
                self.assertEqual(evaluated["state"], "candidate_supported_not_confirmed")

    def test_valence_labels_do_not_collapse_to_same_identifier(self):
        self.assertNotEqual(FKG.normalize_identifier("Fe2+"), FKG.normalize_identifier("Fe3+"))
        self.assertEqual(FKG.normalize_identifier("针铁矿 goethite"), "goethite")


if __name__ == "__main__":
    unittest.main()
