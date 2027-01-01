#!/usr/bin/env python3
"""Regression controls for card-only evidence display; never writes the library."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
CARD = ROOT / "sample_parse_cards_20261022" / "sample_parse_cards" / "174_Goethite_MPCMA2-C_M-Crsgrad2.html"
ILLITE_CARD = ROOT / "sample_parse_cards_20261022" / "sample_parse_cards" / "026_Illite_IMt-1.html"
SCRIPT = ROOT / "card_audit" / "workbench" / "verdict.js"
sys.path.insert(0, str(ROOT / "card_audit"))
import card_writeback_service as service


def js_function(source, name):
    start = source.index(f"function {name}(")
    brace = source.index("{", start)
    depth = 0
    for index in range(brace, len(source)):
        if source[index] == "{":
            depth += 1
        elif source[index] == "}":
            depth -= 1
            if depth == 0:
                return source[start:index + 1]
    raise AssertionError(f"unterminated JavaScript function: {name}")


def run_js(function_source, expression, argument):
    program = function_source + "\nconst a=JSON.parse(process.argv[1]);console.log(JSON.stringify((" + expression + ")(...(Array.isArray(a)?a:[a]))));"
    result = subprocess.run(
        ["node", "-e", program, json.dumps(argument, ensure_ascii=False)],
        check=True, capture_output=True, text=True, encoding="utf-8",
    )
    return json.loads(result.stdout)


class CardEvidenceDisplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = SCRIPT.read_text(encoding="utf-8")
        cls.card = CARD.read_text(encoding="utf-8")
        cls.handles = json.loads(re.search(r"var HANDLES = (.*?);", cls.card, re.S).group(1))
        cls.spectra = json.loads(re.search(r"var SPECTRA = (.*?);", cls.card, re.S).group(1))

    def test_f009_uses_declared_left_endpoint_and_internal_minimum(self):
        handle = self.handles["F009"]
        program = js_function(self.source, "crMin") + "\n" + (
            "const a=JSON.parse(process.argv[1]);"
            "console.log(JSON.stringify(crMin(a.curve,a.L,a.R)));"
        )
        completed = subprocess.run(
            ["node", "-e", program, json.dumps({**handle, "curve": self.spectra[handle["curve"]]})],
            check=True, capture_output=True, text=True, encoding="utf-8",
        )
        result = json.loads(completed.stdout)
        self.assertAlmostEqual(result["pos"], 2.265, places=7)
        self.assertAlmostEqual(result["rawPos"], 2.265, places=7)
        self.assertAlmostEqual(result["depth"], 0.00974571908994204, places=12)
        self.assertFalse(result["rawAtEnd"])
        self.assertFalse(result["crAtEnd"])

    def test_goethite_and_jarosite_hints_preserve_candidates(self):
        source = js_function(self.source, "mechHint")
        goethite = run_js(source, "mechHint", [0.957, "absorption [attribution: goethite]"])
        jarosite = run_js(source, "mechHint", [2.265, "weak absorption; may indicate jarosite"])
        self.assertIn("Fe³⁺", goethite)
        self.assertNotIn("Fe²⁺", goethite)
        self.assertIn("非唯一", jarosite)

    def test_transmission_edges_fail_closed_instead_of_band_depth(self):
        marker = "if(kind==='edge'||kind==='transmission_edge'||kind==='inflection')"
        start = self.source.index(marker)
        branch = self.source[start:self.source.index("var g=crMin", start)]
        self.assertIn("CR depth 不适用", branch)
        self.assertIn("geometry_unresolved", branch)
        self.assertIn("return;", branch)
        self.assertNotIn("mechHint", branch)

    def test_imt1_peak_uses_prominence_not_absorption_minimum(self):
        card = ILLITE_CARD.read_text(encoding="utf-8")
        handles = json.loads(re.search(r"var HANDLES = (.*?);", card, re.S).group(1))
        spectra = json.loads(re.search(r"var SPECTRA = (.*?);", card, re.S).group(1))
        handle = handles["F004"]
        program = js_function(self.source, "crPeak") + "\n" + (
            "const a=JSON.parse(process.argv[1]);"
            "console.log(JSON.stringify(crPeak(a.curve,a.L,a.R)));"
        )
        completed = subprocess.run(
            ["node", "-e", program, json.dumps({**handle, "curve": spectra[handle["curve"]]})],
            check=True, capture_output=True, text=True, encoding="utf-8",
        )
        result = json.loads(completed.stdout)
        # The card embeds rounded axes/reflectance; the official stored vector is 0.557/0.555 µm.
        self.assertAlmostEqual(result["pos"], 0.558, places=7)
        self.assertAlmostEqual(result["rawPos"], 0.554, places=7)
        self.assertAlmostEqual(result["prominence"], 0.30564797924461073, places=4)
        self.assertFalse(result["rawAtEnd"])
        self.assertFalse(result["crAtEnd"])

    def test_peak_branch_and_fe_valence_boundary_are_explicit(self):
        marker = "if(kind==='peak')"
        start = self.source.index(marker)
        branch = self.source[start:self.source.index("var g=crMin", start)]
        self.assertIn("CR prominence", branch)
        self.assertIn("不使用吸收带 CR depth", branch)
        self.assertNotIn("mechHint", branch)
        self.assertIn("候选 H，非实测 Fe 价态", self.source)

    def test_empty_origin_fields_do_not_show_overtone_as_data(self):
        self.assertNotIn("'1st OH overtone'", self.source)
        self.assertIn("未声明；留空不等于 overtone", self.source)
        library = json.loads((ROOT / "sample_parse_library.json").read_text(encoding="utf-8"))
        sample = next(row for row in library["samples"] if row["entry"] == "Illite IMt-1")
        for feature in sample["features"]:
            self.assertEqual(feature["origin_classes"], [])
            self.assertEqual(feature["clark_origin_classes"], [])
        self.assertIn("Fe2+", sample["features"][0]["attributions"])

    def test_asset_versions_track_content_and_are_idempotent(self):
        payload = b'<script src="/static/wb/verdict.js?v=3d0d0dc60f7fe57d"></script>'
        rendered = service.inject_workbench_asset_versions(payload).decode("utf-8")
        expected = hashlib.sha256(SCRIPT.read_bytes()).hexdigest()[:16]
        self.assertIn(f'/static/wb/verdict.js?v={expected}', rendered)
        self.assertNotIn("3d0d0dc60f7fe57d", rendered)
        self.assertEqual(rendered, service.inject_workbench_asset_versions(rendered.encode("utf-8")).decode("utf-8"))

    def test_stored_f009_geometry_remains_internal_and_unmodified(self):
        library = json.loads((ROOT / "sample_parse_library.json").read_text(encoding="utf-8"))
        sample = next(row for row in library["samples"] if row["entry"] == "Goethite MPCMA2-C M-Crsgrad2")
        feature = next(row for row in sample["features"] if row["uid"] == "F009")
        self.assertEqual(feature["status"], "ok")
        self.assertFalse(feature["vector"]["raw_at_endpoint"])
        self.assertFalse(feature["vector"]["cr_at_endpoint"])
        self.assertAlmostEqual(feature["vector"]["cr_band_pos"], 2.2650001)


if __name__ == "__main__":
    unittest.main()
