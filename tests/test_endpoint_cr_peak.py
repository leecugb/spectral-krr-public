#!/usr/bin/env python3
"""Regression for the adjudicated fingerprint-endpoint CR peak protocol."""
import json
import math
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import fingerprint_knowledge_graph as FKG
import mechanism_audit as mechanism
import spectral_proposition_engine as SPE
from card_audit.B033_geometry import peak_geometry_endpoint_cr


class EndpointLinearCRPeakRegression(unittest.TestCase):
    def test_endpoint_linear_peak_uses_cr_maximum(self):
        x = [0.4 + 0.01 * index for index in range(41)]
        y = [0.2 + 0.01 * (value - 0.4) + 0.1 * math.exp(-((value - 0.6) / 0.05) ** 2) for value in x]
        vector = peak_geometry_endpoint_cr(x, y, 0.6, 0.4, 0.8)
        self.assertEqual(vector["continuum_method"], "fingerprint_endpoint_linear_v1")
        self.assertAlmostEqual(vector["peak_pos"], 0.6)
        self.assertGreater(vector["prominence"], 0.2)
        self.assertFalse(vector["cr_at_endpoint"])
        self.assertEqual(vector["method"], "peak")

    def test_f009_card_profile_recomputes_official_peak(self):
        library = json.loads((ROOT / "sample_parse_library.json").read_text(encoding="utf-8"))
        sample = next(sample for sample in library["samples"] if sample["entry"] == "Chlorite+Muscovite CU93-65A")
        feature = next(feature for feature in sample["features"] if feature["uid"] == "F009")
        self.assertEqual(feature.get("geometry_profile"), "fingerprint_endpoint_linear_CR_peak_v1")
        result = SPE.evaluate_feature(sample, feature, SPE.CardRepository(mechanism.CARD_DIR))
        self.assertEqual(result["execution_type"], "fingerprint_endpoint_linear_CR_peak")
        self.assertEqual(result["evaluation_method"], "fingerprint_endpoint_linear_CR_peak_v1")
        self.assertEqual(result["evaluation"]["state"], "peak_observation_available_for_review")
        record = result["evaluation"]["records"][0]
        self.assertAlmostEqual(record["peak_pos"], 0.56599998)
        self.assertAlmostEqual(record["raw_peak_pos"], 0.56699997, delta=0.0011)
        self.assertAlmostEqual(record["prominence"], 0.2070690385, places=6)
        self.assertTrue(record["observation_qualified"])
        self.assertFalse(record["cr_at_endpoint"])
        self.assertFalse(result["evaluation"]["mechanism_evaluated"])
        self.assertFalse(result["evaluation"]["absorption_center_implied"])
        self.assertEqual(feature["vector"]["continuum_method"], "fingerprint_endpoint_linear_v1")
        self.assertAlmostEqual(feature["vector"]["peak_pos"], record["peak_pos"])

    def test_f009_mechanism_links_are_not_components_or_proof(self):
        library = json.loads((ROOT / "sample_parse_library.json").read_text(encoding="utf-8"))
        sample = next(sample for sample in library["samples"] if sample["entry"] == "Chlorite+Muscovite CU93-65A")
        graph = FKG.build_sample_graph(sample)
        links = [
            edge for edge in graph["edges"]
            if edge.get("type") == "expert_given_mechanism_link"
            and edge.get("to") == "Chlorite+Muscovite CU93-65A:F009"
        ]
        self.assertEqual({edge["from"] for edge in links}, {
            "Chlorite+Muscovite CU93-65A:F008",
            "Chlorite+Muscovite CU93-65A:Clark_charge_transfer_UV_center_visible_wing",
        })
        self.assertTrue(all(edge["support_effect"] == "mechanistic_coherence" for edge in links))
        self.assertTrue(all(edge["independently_verified"] is False for edge in links))
        feature = next(feature for feature in sample["features"] if feature["uid"] == "F009")
        self.assertIsNone(feature.get("parent_uid"))
        self.assertFalse(feature.get("component_uids"))

    def test_serpentine_f008_uses_peak_protocol_and_existing_s05(self):
        library = json.loads((ROOT / "sample_parse_library.json").read_text(encoding="utf-8"))
        sample = next(sample for sample in library["samples"] if sample["entry"] == "Serpentine HS8")
        feature = next(feature for feature in sample["features"] if feature["uid"] == "F008")
        self.assertEqual(feature.get("geometry_profile"), "fingerprint_endpoint_linear_CR_peak_v1")
        self.assertEqual(feature.get("sentence_ids"), ["S05"])
        self.assertIn("combined effect of the ferric ion band", sample["sentences"][4]["text"])
        result = SPE.evaluate_feature(sample, feature, SPE.CardRepository(mechanism.CARD_DIR))
        self.assertEqual(result["evaluation_method"], "fingerprint_endpoint_linear_CR_peak_v1")
        self.assertEqual(result["evaluation"]["state"], "peak_observation_available_for_review")
        record = result["evaluation"]["records"][0]
        # Official full-resolution geometry is 0.504/0.513 µm; the card's
        # two-sample-decimated display grid may move each maximum by one 0.002 µm step.
        self.assertAlmostEqual(record["peak_pos"], 0.50400001, delta=0.0021)
        self.assertAlmostEqual(record["raw_peak_pos"], 0.51300001, delta=0.0021)
        self.assertAlmostEqual(record["prominence"], 0.0838775222, delta=0.0001)
        self.assertAlmostEqual(feature["vector"]["peak_pos"], 0.50400001)
        self.assertAlmostEqual(feature["vector"]["raw_peak_pos"], 0.51300001)
        self.assertTrue(record["observation_qualified"])
        self.assertFalse(result["evaluation"]["mechanism_evaluated"])

    def test_serpentine_shares_clark_edge_without_inheriting_f009_saturation(self):
        library = json.loads((ROOT / "sample_parse_library.json").read_text(encoding="utf-8"))
        sample = next(sample for sample in library["samples"] if sample["entry"] == "Serpentine HS8")
        graph = FKG.build_sample_graph(sample)
        links = [
            edge for edge in graph["edges"]
            if edge.get("type") == "expert_given_mechanism_link"
            and edge.get("to") == "Serpentine HS8:F008"
        ]
        self.assertIn("ferric_NIR_band_and_blue_falloff_shape_visible_peak", {edge["relation_type"] for edge in links})
        shared = next(edge for edge in links if edge.get("relation_type") == "shared_charge_transfer_wing_forms_blue_absorption_edge")
        self.assertEqual(shared["from"], "Serpentine HS8:Clark_charge_transfer_UV_center_visible_wing")
        self.assertTrue(all("F008_saturation" not in (edge.get("relation_type") or "") for edge in links))
        self.assertTrue(all(edge["independently_verified"] is False for edge in links))

    def test_peak_follows_own_saved_model_without_inheriting_another_cards_profile(self):
        library = json.loads((ROOT / "sample_parse_library.json").read_text(encoding="utf-8"))
        sample = next(sample for sample in library["samples"] if sample["entry"] == "Cobalt_violet GDS803")
        feature = sample["features"][0]
        self.assertNotEqual(feature.get("geometry_profile"), "fingerprint_endpoint_linear_CR_peak_v1")
        result = SPE.evaluate_feature(sample, feature, SPE.CardRepository(mechanism.CARD_DIR))
        self.assertEqual(feature["vector"]["geometry_model"], "endpoint_linear_continuum_cr_max")
        self.assertEqual(result["evaluation_method"], "fingerprint_endpoint_linear_CR_peak_v1")
        # The embedded card uses rounded channels. Recompute on that axis,
        # without treating the saved official-spectrum position as the answer.
        raw = SPE.CardRepository(mechanism.CARD_DIR).curves(sample["entry"])["curves"][feature["source"]["record"]]
        x, y, _ = SPE.A.clean_with_qa(raw["x"], raw["y"])
        part = feature["spectral_fingerprint"]["parts"][0]
        expected = peak_geometry_endpoint_cr(x, y, feature["wavelength"], part["left"], part["right"])
        self.assertAlmostEqual(result["evaluation"]["records"][0]["peak_pos"], expected["peak_pos"])
        self.assertAlmostEqual(result["evaluation"]["records"][0]["prominence"], expected["prominence"])
        legacy = dict(feature, vector={k: v for k, v in feature["vector"].items() if k != "geometry_model"})
        fallback = SPE.evaluate_feature(sample, legacy, SPE.CardRepository(mechanism.CARD_DIR))
        self.assertEqual(fallback["evaluation_method"], "raw_lower_hull_CR_peak_v2")


if __name__ == "__main__":
    unittest.main()
