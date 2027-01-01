#!/usr/bin/env python3
"""Offline regression tests for the four-skill integration adapter."""
import dataclasses
import json
from pathlib import Path
import sys
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import spectral_skill_integration as S


@dataclasses.dataclass
class FakeFeature:
    center: float = 2.205
    discrete: float = 2.204
    correction: float = 0.001
    n_points: int = 201
    sampling: float = 0.001
    vertex_used: bool = True
    continuum: bool = True
    depth: float = 0.2
    edge_pinned: bool = False

    @property
    def reliable(self):
        return (self.vertex_used and abs(self.correction) < self.sampling
                and not self.edge_pinned)


class FakeSpectrum:
    def __init__(self, feature):
        self.feature = feature
        self.calls = []

    def absorption_feature(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        return self.feature


@dataclasses.dataclass
class FakeUSGSRecord:
    name: str
    sample_id: str
    category: str
    sensor: str
    quality: str
    mtype: str
    location: Path
    group: str = "Mica"
    sensor_key: str = "ASD"
    meta_filename: str = "sample.html"


@dataclasses.dataclass
class FakeEcoRecord:
    name: str
    sample_no: str
    category: str
    mclass: str
    subclass: str
    grain: str
    wrange: str
    owner: str
    instrument: str
    measurement: str
    location: Path
    ancillary: Path

    @property
    def sample_id(self):
        return self.sample_no


@dataclasses.dataclass
class FakeRelabRecord:
    spec_id: str
    specimen_id: str
    name: str
    material_type: str
    mineral_type: str
    mineral_subtype: str
    rock_type: str
    instrument: str
    geometry: str
    subdir: str
    group: str
    range_um: tuple = (0.35, 2.6)


def write_source(path, text="0.0\n"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


class SkillIntegrationRegression(unittest.TestCase):
    def test_project_assets_and_shared_protocols_are_aligned(self):
        names = ("usgs-splib", "ecospeclib", "relab", "spectral-diagnosis")
        for name in names:
            self.assertTrue((S.SKILL_ROOT / name / "SKILL.md").is_file())
        feature_paths = (
            S.SKILL_ROOT / "usgs-splib/package/usgs_splib/features.py",
            S.SKILL_ROOT / "ecospeclib/package/ecospeclib/features.py",
            S.SKILL_ROOT / "relab/package/relablib/features.py",
        )
        self.assertEqual(len({path.read_bytes() for path in feature_paths}), 1)
        for name in (
            "band-protocol.md", "cross-lib-models.md", "structural-formula.md",
            "splib07-ds1035.md", "band-specs.md",
        ):
            copies = [(S.SKILL_ROOT / skill / "references" / name).read_bytes()
                      for skill in names]
            self.assertEqual(len(set(copies)), 1, name)
        self.assertFalse(any((S.SKILL_ROOT / "spectral-diagnosis").glob("*.zip")))
        # The distribution ships a single unpacked, reviewed copy of the cards.
        cards = S.ROOT / "sample_parse_cards_20261022" / "sample_parse_cards"
        self.assertEqual(len(list(cards.glob("[0-9][0-9][0-9]_*.html"))), 415)
        self.assertTrue((cards / "index.html").is_file())
        self.assertFalse((S.SKILL_ROOT / "spectral-diagnosis/package" /
                          "kb.pre_v3_20261018.py").exists())

    def test_feature_imports_are_pinned_to_project_copies(self):
        for relative in (
            "ecospeclib/package/ecospeclib/models.py",
            "relab/package/relablib/models.py",
        ):
            text = (S.SKILL_ROOT / relative).read_text(encoding="utf-8")
            self.assertNotIn("from usgs_splib", text)
            self.assertIn("SpectralKRR integration", text)

    def test_protocol_is_explicit_and_validated(self):
        protocol = S.validate_protocol((2.1, 2.3), (2.19, 2.23), True)
        self.assertEqual(protocol["mode"], "CR")
        self.assertTrue(protocol["user_confirmed_three_elements"])
        for window, valid, continuum in (
            (None, (2.19, 2.23), True),
            ((2.1, 2.3), None, True),
            ((2.1, 2.3), (2.19, 2.23), None),
            ((2.3, 2.1), (2.19, 2.23), True),
            ((2.1, 2.3), (2.0, 2.23), True),
        ):
            with self.assertRaises(ValueError):
                S.validate_protocol(window, valid, continuum)

    def test_json_is_strict_and_candidate_ids_are_deterministic(self):
        value = {"feature": FakeFeature(center=float("nan")),
                 "path": Path("record.txt")}
        normalized = S.jsonable(value)
        self.assertIsNone(normalized["feature"]["center"])
        self.assertEqual(normalized["path"], "record.txt")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "value.json"
            S.write_json(path, value)
            self.assertNotIn("NaN", path.read_text(encoding="utf-8"))
        first = S.stable_id("usgs", "GDS1", {"window": [2.1, 2.3]})
        second = S.stable_id("usgs", "GDS1", {"window": [2.1, 2.3]})
        self.assertEqual(first, second)
        self.assertNotEqual(first, S.stable_id("relab", "GDS1", {"window": [2.1, 2.3]}))

    def test_diagnosis_snapshot_is_frozen_not_host_revision(self):
        snapshot = S.diagnosis_snapshot()
        self.assertEqual(snapshot["engine_version"], "0.5.0")
        self.assertEqual(snapshot["band_kb_version"], "0.3.0")
        self.assertEqual(snapshot["library_revision"], 1103)
        host = json.loads((ROOT / "sample_parse_library.json").read_text(encoding="utf-8"))
        self.assertIsInstance(host["version_control"]["revision"], int)
        self.assertNotEqual(snapshot["library_revision"], host["version_control"]["revision"])
        self.assertEqual(len(snapshot["files"]), 4)

    def test_existing_output_is_rejected_before_loading_a_library(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "existing"
            out.mkdir()
            with self.assertRaises(FileExistsError):
                S.run_search("usgs", out, root=tmp)

    def _usgs_fixture(self, root, feature=None, ambiguous=False):
        location = write_source(root / "record.txt", "2.2\n")
        axis = write_source(root / "axis.txt", "2.2\n")
        metadata = write_source(root / "HTMLmetadata" / "sample.html", "TITLE: sample\n")
        record = FakeUSGSRecord("Muscovite_GDS1", "GDS1", "Minerals", "ASDFR",
                                "a", "AREF", location)
        records = [record, record] if ambiguous else [record]
        spectrum = FakeSpectrum(feature or FakeFeature())

        class Metadata:
            def entry(self, name):
                return {"oxides": {"Al2O3": 30.0}, "traces_ppm": {},
                        "oxides_nd": {}, "archive": name}

        class Library:
            def __init__(self, path, cache_metadata=True):
                if cache_metadata:
                    raise AssertionError("USGS metadata cache must be disabled")
                self.records = list(records)
                self.sensor_wavelengths = {"ASD": axis}
                self.metadata = Metadata()

            def search(self, keyword=None, group=None, category=None):
                return [r for r in self.records
                        if (not keyword or keyword.lower() in r.name.lower())
                        and (not group or r.group == group)
                        and (not category or r.category == category)]

            def load(self, record):
                return spectrum

        module = SimpleNamespace(USGSLibrary=Library, __version__="1.3.0")
        return module, spectrum, metadata

    def test_usgs_search_band_provenance_and_no_writeback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            module, spectrum, _ = self._usgs_fixture(root)
            search_out = root / "search"
            summary = S.run_search("usgs", search_out, root=root, query="muscovite",
                                   group="Mica", mineral_only=True, module=module)
            self.assertEqual(summary["total_matches"], 1)
            records = json.loads((search_out / "search.json").read_text(encoding="utf-8"))
            self.assertEqual(records["records"][0]["record_id"], "GDS1")
            self.assertFalse(records["writeback_eligible"])

            out = root / "band"
            summary = S.run_band(
                "usgs", "GDS1", out, root=root, sensor="ASDFR",
                window=(2.10, 2.30), valid=(2.19, 2.23), continuum=True,
                include_chemistry=True, module=module,
            )
            result = json.loads((out / "candidate.json").read_text(encoding="utf-8"))
            self.assertEqual(summary["B_state"], "B_observation_available_for_review")
            self.assertEqual(result["measured_observation"]["center_um"], 2.205)
            self.assertEqual(result["protocol"]["mode"], "CR")
            self.assertEqual(spectrum.calls[0][0], (2.10, 2.30))
            self.assertEqual(spectrum.calls[0][1]["valid"], (2.19, 2.23))
            self.assertEqual({f["role"] for f in result["source"]["files"]},
                             {"record", "wavelength_axis", "metadata"})
            self.assertEqual(result["chemistry"]["entry"]["oxides"]["Al2O3"], 30.0)
            self.assertFalse(result["evidence_relation"]["qualified_negative"])
            self.assertFalse(result["writeback_eligible"])
            self.assertFalse(result["main_library_modified"])

    def test_ambiguous_usgs_record_fails_without_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            module, _, _ = self._usgs_fixture(root, ambiguous=True)
            out = root / "ambiguous"
            with self.assertRaises(ValueError):
                S.run_band("usgs", "GDS1", out, root=root, sensor="ASDFR",
                           window=(2.1, 2.3), valid=(2.19, 2.23),
                           continuum=True, module=module)
            self.assertFalse(out.exists())

    def test_eco_cache_is_suppressed_and_full_chemistry_is_retained(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            location = write_source(root / "mineral.test.spectrum.txt", "10.7 0.5\n")
            ancillary = write_source(root / "mineral.test.ancillary.txt", "MgO: 50\n")
            record = FakeEcoRecord("Olivine", "olivine_1", "mineral", "Silicate",
                                   "Nesosilicate", "fine", "tir", "JHU", "nicolet",
                                   "Bidirectional reflectance", location, ancillary)
            spectrum = FakeSpectrum(FakeFeature(center=10.7, discrete=10.701,
                                                correction=-0.001))

            class Library:
                def __init__(self, path):
                    self.root = Path(path)
                    self.records = [record]
                    self._save(["mineral.test.spectrum.txt"])

                def _save(self, files):
                    (self.root / ".eco_cache.json").write_text("cache", encoding="utf-8")

                def save(self):
                    self._save([])

                def search(self, keyword=None, category=None, sample=None, **kwargs):
                    return [r for r in self.records
                            if (not sample or r.sample_id == sample)
                            and (not category or r.category == category)
                            and (not keyword or keyword.lower() in r.name.lower())]

                def load(self, value):
                    return spectrum

                def chemistry_full(self, value):
                    return {"oxides": {"MgO": 50.0}, "blocks": [{"context": "whole"}]}

                def formula(self, value):
                    return {"Mg": 1.8}

            module = SimpleNamespace(EcoLibrary=Library, __version__="1.3.0")
            out = root / "eco"
            S.run_band("eco", "olivine_1", out, root=root, grain="fine", wrange="tir",
                       window=(10.0, 11.0), valid=(10.1, 10.9), continuum=True,
                       include_chemistry=True, module=module)
            self.assertFalse((root / ".eco_cache.json").exists())
            result = json.loads((out / "candidate.json").read_text(encoding="utf-8"))
            self.assertEqual(result["chemistry"]["full"]["blocks"][0]["context"], "whole")
            self.assertEqual(result["chemistry"]["formula"]["Mg"], 1.8)
            self.assertEqual({f["role"] for f in result["source"]["files"]},
                             {"spectrum", "ancillary"})

    def test_relab_cache_pds4_hashes_and_filter_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            base = root / "data_reflectance" / "bdr2" / "c1"
            write_source(base.with_suffix(".tab"), "1\n2200 0.5\n")
            write_source(base.with_suffix(".xml"), "<Product/>\n")
            record = FakeRelabRecord("c1", "SPEC-1", "Muscovite", "Mineral",
                                     "Phyllosilicate", "Muscovite", "", "RELAB",
                                     "Bidirectional", "bdr2", "mica")

            class Library:
                def __init__(self, path, use_cache=True):
                    self.root = Path(path)
                    if use_cache:
                        raise AssertionError("RELAB cache must be disabled")
                    self.records = [record]

                def search(self, text="", group="", mineral=False, **kwargs):
                    return [record]

                def get(self, value):
                    if value != "c1":
                        raise KeyError(value)
                    return record

                def load(self, value):
                    return FakeSpectrum(FakeFeature())

                def chemistry_rows(self, value):
                    return [{"phase": "mica", "oxides": {"Al2O3": 33.0}}]

            module = SimpleNamespace(RelabLibrary=Library, __version__="1.2.0")
            out = root / "relab"
            S.run_band("relab", "C1", out, root=root,
                       window=(2.1, 2.3), valid=(2.19, 2.23), continuum=True,
                       include_chemistry=True, module=module)
            self.assertFalse((root / ".relab_cache.json").exists())
            result = json.loads((out / "candidate.json").read_text(encoding="utf-8"))
            self.assertEqual({f["role"] for f in result["source"]["files"]},
                             {"tab", "pds4_label"})
            self.assertEqual(result["chemistry"]["rows"][0]["phase"], "mica")
            with self.assertRaises(ValueError):
                S.run_band("relab", "c1", root / "bad", root=root, sensor="x",
                           window=(2.1, 2.3), valid=(2.19, 2.23),
                           continuum=True, module=module)

    def test_nonfinite_and_edge_pinned_features_remain_unresolved(self):
        for feature, state in (
            (FakeFeature(center=float("nan"), discrete=float("nan"),
                         correction=float("nan"), sampling=float("nan"),
                         vertex_used=False), "B_unresolved_geometry"),
            (FakeFeature(edge_pinned=True), "B_unresolved_edge_pinned"),
        ):
            with self.subTest(state=state), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                module, _, _ = self._usgs_fixture(root, feature=feature)
                out = root / "band"
                summary = S.run_band("usgs", "GDS1", out, root=root, sensor="ASDFR",
                                     window=(2.1, 2.3), valid=(2.19, 2.23),
                                     continuum=True, module=module)
                self.assertEqual(summary["B_state"], state)
                text = (out / "candidate.json").read_text(encoding="utf-8")
                self.assertNotIn("NaN", text)
                result = json.loads(text)
                self.assertFalse(result["evidence_relation"]["qualified_negative"])
                self.assertFalse(result["evidence_relation"]["physical_absence_proven"])

    def test_fake_diagnosis_end_to_end_preserves_snapshot_and_candidates(self):
        class Engine:
            __version__ = "0.5.0"

            def load_spectrum(self, path):
                return [0.4, 2.2], [0.8, 0.5]

            def analyze_spectrum(self, wavelength, reflectance, **kwargs):
                return {
                    "kb_version": "0.3.0", "n_bands": 1,
                    "bands": [{"wavelength": 2.2, "depth": float("nan")}],
                    "candidates": [{"entry": "Example", "score": 10}],
                    "similarity": [], "insights": {},
                }

            def format_report(self, result, path=None):
                return "# Candidate report\n\nNot an identification."

        snapshot = {"engine_version": "0.5.0", "band_kb_version": "0.3.0",
                    "library_revision": 1103}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = write_source(root / "spectrum.csv", "0.4,0.8\n2.2,0.5\n")
            out = root / "diagnosis"
            summary = S.run_diagnosis(source, out, engine=Engine(), snapshot=snapshot)
            self.assertEqual(summary["knowledge_library_revision"], 1103)
            self.assertEqual(summary["n_bands"], 1)
            self.assertTrue((out / "report.md").is_file())
            text = (out / "diagnosis.json").read_text(encoding="utf-8")
            self.assertNotIn("NaN", text)
            result = json.loads(text)
            self.assertIsNone(result["analysis"]["bands"][0]["depth"])
            self.assertTrue(result["analysis"]["bands"][0]["candidate_id"].startswith("skc_"))
            self.assertTrue(result["six_step_expert_review_required"])
            self.assertFalse(result["independent_validation"])
            self.assertFalse(result["writeback_eligible"])
            with self.assertRaises(FileExistsError):
                S.run_diagnosis(source, out, engine=Engine(), snapshot=snapshot)


    def test_diagnosis_sources_compile_and_cli_loads_in_isolated_mode(self):
        directory = S.SKILL_ROOT / "spectral-diagnosis/package/spectral_analyst"
        sources = sorted(directory.glob("*.py"))
        self.assertTrue(sources)
        for path in sources:
            compile(path.read_text(encoding="utf-8"), str(path), "exec")
        completed = subprocess.run(
            [sys.executable, "-I", str(ROOT / "spectral_skill_integration.py"), "--help"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        for command in ("status", "search", "band", "diagnose"):
            self.assertIn(command, completed.stdout)

    def test_status_reports_all_four_skills_without_indexing(self):
        versions = {"usgs-splib": "1.3.0", "ecospeclib": "1.3.0", "relab": "1.2.0"}
        snapshot = {"engine_version": "0.5.0", "band_kb_version": "0.3.0",
                    "library_revision": 1103}
        with tempfile.TemporaryDirectory() as tmp:
            roots = {name: tmp for name in S.LIBRARIES}
            with mock.patch.object(
                S, "import_project_module",
                side_effect=lambda skill, name: SimpleNamespace(__version__=versions[skill]),
            ), mock.patch.object(
                S, "load_diagnosis_engine",
                return_value=SimpleNamespace(__version__="0.5.0"),
            ), mock.patch.object(S, "diagnosis_snapshot", return_value=snapshot):
                summary = S.run_status(Path(tmp) / "status", roots=roots)
            self.assertTrue(summary["ready"])
            self.assertEqual(len(summary["skills"]), 4)
            self.assertEqual(summary["skills"][-1]["library"], "diagnosis")
            status = json.loads((Path(tmp) / "status" / "status.json").read_text(encoding="utf-8"))
            self.assertTrue(all(row["index_state"] == "not_requested_by_status"
                                for row in status["skills"][:3]))
            self.assertFalse((Path(tmp) / ".eco_cache.json").exists())
            self.assertFalse((Path(tmp) / ".relab_cache.json").exists())
            self.assertFalse((Path(tmp) / ".meta_cache.json").exists())


if __name__ == "__main__":
    unittest.main()
