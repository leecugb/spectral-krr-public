#!/usr/bin/env python3
"""Read-only integration with the four project-local spectral skills.

The three library adapters reuse their upstream search/load/feature APIs.  The
spectral-diagnosis adapter keeps its frozen rev1103 knowledge snapshot.  Every
result is a candidate: no expert proposition, mineral identity, probability or
library writeback is manufactured here.
"""
import argparse
import dataclasses
import hashlib
import importlib
import json
import math
import os
from pathlib import Path
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
import reasoning_run_manifest as RRM

SKILL_ROOT = ROOT / ".claude" / "skills"
CANDIDATE_SCHEMA = "spectral-skill-candidate/1.0"
SEARCH_SCHEMA = "spectral-skill-search/1.0"
STATUS_SCHEMA = "spectral-skill-status/1.0"
DIAGNOSIS_REVISION = 1103
DIAGNOSIS_KB_VERSION = "0.3.0"
DIAGNOSIS_ENGINE_VERSION = "0.5.0"

LIBRARIES = {
    "usgs": {
        "skill": "usgs-splib", "package": "usgs_splib", "class": "USGSLibrary",
        "env": "USGS_SPLIB", "source_library": "usgs_splib07",
    },
    "eco": {
        "skill": "ecospeclib", "package": "ecospeclib", "class": "EcoLibrary",
        "env": "ECOSPECLIB", "source_library": "ecostress",
    },
    "relab": {
        "skill": "relab", "package": "relablib", "class": "RelabLibrary",
        "env": "RELAB", "source_library": "relab",
    },
}


def jsonable(value):
    """Convert upstream values to strict JSON, mapping nonfinite floats to null."""
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if dataclasses.is_dataclass(value):
        return jsonable(dataclasses.asdict(value))
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(key): jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(item) for item in value]
    if hasattr(value, "tolist"):
        return jsonable(value.tolist())
    if hasattr(value, "item"):
        return jsonable(value.item())
    raise TypeError("unsupported JSON value: " + type(value).__name__)


def write_json(path, value):
    with Path(path).open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(
            jsonable(value), ensure_ascii=False, indent=2, allow_nan=False,
        ) + "\n")


def write_text(path, text):
    with Path(path).open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def ensure_absent(path):
    path = Path(path)
    if path.exists():
        raise FileExistsError("output directory already exists: " + str(path))
    return path


def create_output(path):
    path = ensure_absent(path)
    path.mkdir(parents=True, exist_ok=False)
    return path


def stable_id(*parts):
    raw = json.dumps(jsonable(parts), ensure_ascii=False, sort_keys=True,
                     separators=(",", ":"), allow_nan=False)
    return "skc_" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def source_digest(files):
    payload = {item["role"]: item["sha256"] for item in files}
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def package_dir(skill):
    path = SKILL_ROOT / skill / "package"
    if not path.is_dir():
        raise FileNotFoundError("project skill package is missing: " + str(path))
    return path


def _within(path, root):
    try:
        Path(path).resolve().relative_to(Path(root).resolve())
        return True
    except ValueError:
        return False


def import_project_module(skill, module_name):
    """Import a project-local package without accepting an external name clash."""
    directory = package_dir(skill)
    existing = sys.modules.get(module_name)
    if existing is not None:
        origin = getattr(existing, "__file__", None)
        if not origin or not _within(origin, directory):
            raise ImportError(
                "%s is already loaded from outside %s" % (module_name, directory)
            )
        return existing
    sys.path.insert(0, str(directory))
    try:
        module = importlib.import_module(module_name)
    finally:
        if sys.path and sys.path[0] == str(directory):
            sys.path.pop(0)
        else:
            try:
                sys.path.remove(str(directory))
            except ValueError:
                pass
    origin = getattr(module, "__file__", None)
    if not origin or not _within(origin, directory):
        raise ImportError("loaded %s from an unexpected path" % module_name)
    return module


def resolve_library_root(library, explicit=None):
    config = LIBRARIES[library]
    value = explicit or os.environ.get(config["env"])
    if not value:
        raise ValueError(
            "%s data root required: pass --root or set %s" %
            (library, config["env"])
        )
    root = Path(value).expanduser().resolve()
    if not root.is_dir():
        raise FileNotFoundError("spectral library root is not a directory: " + str(root))
    return root


def validate_protocol(window, valid, continuum):
    if window is None or valid is None or len(window) != 2 or len(valid) != 2:
        raise ValueError("explicit window, valid and raw/CR mode are required")
    window = tuple(float(value) for value in window)
    valid = tuple(float(value) for value in valid)
    if not all(math.isfinite(value) for value in window + valid):
        raise ValueError("window and valid values must be finite")
    if not window[0] < window[1] or not valid[0] < valid[1]:
        raise ValueError("window and valid must be increasing two-element intervals")
    if not window[0] <= valid[0] < valid[1] <= window[1]:
        raise ValueError("valid must be contained in window")
    if not isinstance(continuum, bool):
        raise ValueError("raw versus CR must be explicit")
    return {
        "window_um": list(window), "valid_um": list(valid),
        "continuum": continuum, "mode": "CR" if continuum else "raw",
        "user_confirmed_three_elements": True,
    }


def finite(value):
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def relative_path(path, root):
    try:
        return str(Path(path).resolve().relative_to(Path(root).resolve()))
    except ValueError:
        return str(Path(path))


def source_file(role, path, root):
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError("source %s is missing: %s" % (role, path))
    return {
        "role": role, "relative_path": relative_path(path, root),
        "sha256": RRM.file_sha256(path),
    }


def normalize_record(library, record, root):
    if library == "usgs":
        value = {
            "record_id": record.sample_id, "sample_id": record.sample_id,
            "record_name": record.name, "category": record.category,
            "sensor": record.sensor, "measurement": record.mtype,
            "quality": record.quality, "group": record.group,
        }
    elif library == "eco":
        value = {
            "record_id": record.sample_id, "sample_id": record.sample_id,
            "record_name": record.name, "category": record.category,
            "sensor": record.instrument, "measurement": record.measurement,
            "grain": record.grain, "wavelength_range": record.wrange,
            "class": record.mclass, "subclass": record.subclass,
            "owner": record.owner,
        }
    elif library == "relab":
        value = {
            "record_id": record.spec_id, "sample_id": record.specimen_id,
            "record_name": record.name, "category": record.material_type,
            "mineral_type": record.mineral_type,
            "mineral_subtype": record.mineral_subtype,
            "rock_type": record.rock_type, "sensor": record.instrument,
            "geometry": record.geometry, "subdir": record.subdir,
            "group": record.group, "range_um": list(record.range_um),
        }
    else:
        raise ValueError("unsupported library: " + library)
    value["source_library"] = LIBRARIES[library]["source_library"]
    value["relative_path"] = relative_path(record.location, root) if hasattr(record, "location") else (
        "data_reflectance/%s/%s.tab" % (record.subdir, record.spec_id)
    )
    return jsonable(value)


class LibraryAdapter:
    def __init__(self, library, root=None, module=None):
        if library not in LIBRARIES:
            raise ValueError("unsupported library: " + str(library))
        self.library = library
        self.config = LIBRARIES[library]
        self.root = resolve_library_root(library, root)
        self.module = module or import_project_module(
            self.config["skill"], self.config["package"]
        )
        self.lib = self._open()

    def _open(self):
        cls = getattr(self.module, self.config["class"])
        if self.library == "usgs":
            return cls(str(self.root), cache_metadata=False)
        if self.library == "relab":
            return cls(str(self.root), use_cache=False)

        class ReadOnlyEcoLibrary(cls):
            def _read_cache(inner):
                return None

            def _save(inner, files):
                return None

            def save(inner):
                return None

        return ReadOnlyEcoLibrary(str(self.root))

    def search(self, query="", group=None, mineral_only=False):
        if self.library == "usgs":
            return self.lib.search(
                keyword=query or None, group=group,
                category="Minerals" if mineral_only else None,
            )
        if self.library == "eco":
            return self.lib.search(
                keyword=query or None, group=group,
                category="mineral" if mineral_only else None,
            )
        return self.lib.search(
            query or "", group=group or "", mineral=bool(mineral_only),
        )

    def resolve_record(self, record_id, sensor=None, grain=None, wrange=None):
        if self.library == "usgs":
            if not sensor:
                raise ValueError("USGS band extraction requires --sensor")
            records = [
                record for record in self.lib.records
                if record.sample_id == record_id and record.sensor == sensor
            ]
        elif self.library == "eco":
            records = self.lib.search(
                sample=record_id, grain=grain, wrange=wrange,
            )
        else:
            if sensor is not None or grain is not None or wrange is not None:
                raise ValueError("sensor/grain/wrange filters do not apply to RELAB")
            try:
                return self.lib.get(record_id.lower())
            except KeyError:
                raise ValueError("RELAB record not found: " + record_id) from None
        if len(records) != 1:
            raise ValueError(
                "%s record must resolve uniquely; got %d matches for %s" %
                (self.library, len(records), record_id)
            )
        return records[0]

    def source_files(self, record):
        if self.library == "usgs":
            files = [source_file("record", record.location, self.root)]
            axis = self.lib.sensor_wavelengths.get(record.sensor_key)
            if axis is None:
                raise FileNotFoundError("USGS wavelength axis missing for " + record.sensor)
            files.append(source_file("wavelength_axis", axis, self.root))
            metadata = self.root / "HTMLmetadata" / record.meta_filename
            if metadata.is_file():
                files.append(source_file("metadata", metadata, self.root))
            return files
        if self.library == "eco":
            files = [source_file("spectrum", record.location, self.root)]
            if record.ancillary is not None:
                files.append(source_file("ancillary", record.ancillary, self.root))
            return files
        base = self.root / "data_reflectance" / record.subdir / record.spec_id
        return [
            source_file("tab", base.with_suffix(".tab"), self.root),
            source_file("pds4_label", base.with_suffix(".xml"), self.root),
        ]

    def chemistry(self, record):
        if self.library == "usgs":
            return {
                "entry": self.lib.metadata.entry(record.meta_filename),
                "archive_review_required": True,
                "note": "Full XRD, purity, grain and discussion remain archive evidence; detection limits are not measurements.",
            }
        if self.library == "eco":
            return {
                "full": self.lib.chemistry_full(record),
                "formula": self.lib.formula(record),
                "note": "Preserve all analysis blocks, bounds and formula provenance; name labels are not chemistry.",
            }
        return {
            "rows": self.lib.chemistry_rows(record),
            "note": "All analysed phase rows are retained; calculated composition is not an independent measurement.",
        }


def run_search(library, out, root=None, query="", group=None,
               mineral_only=False, limit=50, module=None):
    out = ensure_absent(out)
    if limit < 1:
        raise ValueError("limit must be positive")
    adapter = LibraryAdapter(library, root=root, module=module)
    records = adapter.search(query=query, group=group, mineral_only=mineral_only)
    normalized = [normalize_record(library, record, adapter.root) for record in records]
    normalized.sort(key=lambda row: (
        row.get("record_id") or "", row.get("sensor") or "",
        row.get("record_name") or "", row.get("relative_path") or "",
    ))
    total = len(normalized)
    normalized = normalized[:limit]
    output = {
        "schema": SEARCH_SCHEMA,
        "source_library": adapter.config["source_library"],
        "skill": adapter.config["skill"],
        "skill_version": getattr(adapter.module, "__version__", None),
        "root_environment_variable": adapter.config["env"],
        "query": query, "group": group, "mineral_only": bool(mineral_only),
        "filter_semantics": {
            "usgs": "archive-native exact group; name/metadata substring query",
            "eco": "expanded mineral group; name substring query",
            "relab": "token-wise curated group; metadata substring query",
        }[library],
        "total_matches": total, "returned": len(normalized),
        "records": normalized, "truncated": total > len(normalized),
        "candidate_only": True, "writeback_eligible": False,
        "main_library_modified": False,
        "boundary": "Record检索结果不是矿物鉴定；组分类和描述性命中需回查原始档案。",
    }
    directory = create_output(out)
    write_json(directory / "search.json", output)
    summary = {key: output[key] for key in (
        "schema", "source_library", "total_matches", "returned", "truncated",
        "main_library_modified", "writeback_eligible",
    )}
    return summary


def run_band(library, record_id, out, root=None, window=None, valid=None,
             continuum=None, sensor=None, grain=None, wrange=None,
             include_chemistry=False, module=None):
    out = ensure_absent(out)
    protocol = validate_protocol(window, valid, continuum)
    adapter = LibraryAdapter(library, root=root, module=module)
    record = adapter.resolve_record(record_id, sensor=sensor, grain=grain, wrange=wrange)
    files = adapter.source_files(record)
    digest = source_digest(files)
    candidate_id = stable_id(
        adapter.config["source_library"], normalize_record(library, record, adapter.root),
        protocol, digest,
    )
    spectrum = adapter.lib.load(record)
    feature = spectrum.absorption_feature(
        *protocol["window_um"], valid=tuple(protocol["valid_um"]),
        continuum=protocol["continuum"],
    )
    raw = jsonable(feature)
    center = finite(getattr(feature, "center", None))
    edge_pinned = getattr(feature, "edge_pinned", None)
    if center is None:
        state = "B_unresolved_geometry"
    elif edge_pinned:
        state = "B_unresolved_edge_pinned"
    else:
        state = "B_observation_available_for_review"
    observation = {
        "state": state, "center_um": center,
        "discrete_um": finite(getattr(feature, "discrete", None)),
        "correction_um": finite(getattr(feature, "correction", None)),
        "sampling_um": finite(getattr(feature, "sampling", None)),
        "depth": finite(getattr(feature, "depth", None)),
        "n_points": getattr(feature, "n_points", None),
        "vertex_used": getattr(feature, "vertex_used", None),
        "reliable": getattr(feature, "reliable", None),
        "edge_pinned": edge_pinned,
        "raw_feature": raw,
        "reliable_is_not_mineral_identity": True,
        "unresolved_is_not_negative": True,
    }
    output = {
        "schema": CANDIDATE_SCHEMA,
        "candidate_kind": "library_band_observation",
        "identity": {
            "candidate_id": candidate_id,
            "source_library": adapter.config["source_library"],
            "record_id": normalize_record(library, record, adapter.root)["record_id"],
            "identity_rule": "external candidate only; no main-library (entry,uid) is fabricated",
        },
        "skill": adapter.config["skill"],
        "skill_version": getattr(adapter.module, "__version__", None),
        "source": {
            "record": normalize_record(library, record, adapter.root),
            "root_environment_variable": adapter.config["env"],
            "files": files, "source_sha256": digest,
            "basis": "external_official_record_candidate_reanalysis",
        },
        "protocol": protocol,
        "measured_observation": observation,
        "evidence_relation": {
            "B_state": state, "H_state": "not_independently_evaluated",
            "B_does_not_imply_unique_H": True,
            "qualified_negative": False, "physical_absence_proven": False,
        },
        "adjudication": {
            "expert_confirmation_required": True,
            "writeback_eligible": False, "main_library_modified": False,
        },
        "H_state": "not_independently_evaluated",
        "posterior_probability_computed": False,
        "mineral_attribution_accuracy_established": False,
        "writeback_eligible": False, "main_library_modified": False,
        "boundary": "带位/深度仅为指定记录与window/valid/raw-CR口径下的候选观察，不是矿物或成分结论。",
    }
    if include_chemistry:
        output["chemistry"] = jsonable(adapter.chemistry(record))
    directory = create_output(out)
    write_json(directory / "candidate.json", output)
    summary = {
        "schema": CANDIDATE_SCHEMA, "candidate_id": candidate_id,
        "source_library": adapter.config["source_library"],
        "record_id": output["identity"]["record_id"], "B_state": state,
        "center_um": center, "protocol": protocol,
        "writeback_eligible": False, "main_library_modified": False,
    }
    write_json(directory / "summary.json", summary)
    return summary


def diagnosis_snapshot(engine_version=DIAGNOSIS_ENGINE_VERSION):
    directory = package_dir("spectral-diagnosis")
    band_kb_path = directory / "band_kb.json"
    library_path = directory / "sample_parse_library.json"
    band_kb = json.loads(band_kb_path.read_text(encoding="utf-8"))
    library = json.loads(library_path.read_text(encoding="utf-8"))
    kb_version = band_kb.get("meta", {}).get("version")
    revision = library.get("version_control", {}).get("revision")
    if engine_version != DIAGNOSIS_ENGINE_VERSION:
        raise ValueError("unexpected spectral_analyst version: " + str(engine_version))
    if kb_version != DIAGNOSIS_KB_VERSION or revision != DIAGNOSIS_REVISION:
        raise ValueError(
            "diagnosis knowledge snapshot changed; explicit review required: %s/%s" %
            (kb_version, revision)
        )
    files = []
    for name, role in (
        ("band_kb.json", "band_kb"),
        ("sample_parse_library.json", "frozen_library"),
        ("mechanism_audit_library.json", "mechanism_audit"),
        ("usgs_full_bands.json", "full_band_index"),
    ):
        path = directory / name
        if path.is_file():
            files.append({
                "role": role, "path": ".claude/skills/spectral-diagnosis/package/" + name,
                "sha256": RRM.file_sha256(path),
            })
    return {
        "engine": "spectral_analyst", "engine_version": engine_version,
        "band_kb_version": kb_version, "library_revision": revision,
        "snapshot_policy": "frozen_upstream_skill_assets_not_replaced_by_host_library",
        "files": files,
    }


def load_diagnosis_engine():
    package = import_project_module("spectral-diagnosis", "spectral_analyst")
    analyze = import_project_module("spectral-diagnosis", "spectral_analyst.analyze")
    return SimpleNamespace(
        load_spectrum=analyze.load_spectrum,
        analyze_spectrum=package.analyze_spectrum,
        format_report=analyze.format_report,
        __version__=package.__version__,
    )


def run_diagnosis(input_path, out, depth_min=0.02, exclude_entry=None,
                  engine=None, snapshot=None, *, sensor=None, measurement=None, fingerprint_policies=None):
    import checked_spectrum_query as CQ
    out = ensure_absent(out)
    input_path = Path(input_path)
    if not input_path.is_file():
        raise FileNotFoundError("diagnosis input is missing: " + str(input_path))
    engine = engine or load_diagnosis_engine()
    snapshot = snapshot or diagnosis_snapshot(engine.__version__)
    input_sha256 = RRM.file_sha256(input_path)
    wavelength, reflectance = engine.load_spectrum(str(input_path))
    result = engine.analyze_spectrum(
        wavelength, reflectance, depth_min=depth_min, exclude_entry=exclude_entry,
    )
    analysis = jsonable(result)
    if result.get("kb_version") != snapshot["band_kb_version"]:
        raise ValueError("running KB version differs from the frozen snapshot")
    for index, band in enumerate(analysis.get("bands") or []):
        band["candidate_id"] = stable_id(
            input_sha256, snapshot["engine_version"], snapshot["library_revision"],
            "band", index, band.get("wavelength"), band.get("depth"),
        )
    for index, candidate in enumerate(analysis.get("candidates") or []):
        candidate["candidate_id"] = stable_id(
            input_sha256, snapshot["engine_version"], snapshot["library_revision"],
            "diagnosis", index, candidate.get("entry"), candidate.get("score"),
        )
    checked = CQ.query(wavelength, reflectance, analysis.get("bands") or [], sensor=sensor,
                       measurement=measurement, target_record=input_path.name, exclude_entry=exclude_entry,
                       policies=fingerprint_policies)
    output = {
        "schema": CANDIDATE_SCHEMA, "candidate_kind": "spectral_diagnosis",
        "checked_reference_query": checked,
        "input": {
            "name": input_path.name, "sha256": input_sha256,
            "points": len(wavelength), "parser": "spectral_analyst.load_spectrum",
        },
        "parameters": {
            "depth_min": depth_min, "wl_min_um": 0.30, "wl_max_um": 2.50,
            "exclude_entry": exclude_entry,
        },
        "knowledge_snapshot": snapshot,
        "analysis": analysis,
        "H_state": "not_independently_evaluated",
        "candidate_only": True, "six_step_expert_review_required": True,
        "posterior_probability_computed": False,
        "independent_validation": False,
        "external_generalization_established": False,
        "writeback_eligible": False, "main_library_modified": False,
        "boundary": "检测、排序、相似度和机理洞察均为候选；启发式分数不是后验概率，最终诊断需六步复核与专家裁定。",
    }
    report = engine.format_report(result, path=input_path.name) + CQ.markdown(checked)
    directory = create_output(out)
    write_json(directory / "diagnosis.json", output)
    write_text(directory / "report.md", report + ("" if report.endswith("\n") else "\n"))
    summary = {
        "schema": CANDIDATE_SCHEMA,
        "input_sha256": input_sha256, "points": len(wavelength),
        "n_bands": analysis.get("n_bands"),
        "candidate_count": len(analysis.get("candidates") or []),
        "similarity_count": len(analysis.get("similarity") or []),
        "engine_version": snapshot["engine_version"],
        "band_kb_version": snapshot["band_kb_version"],
        "knowledge_library_revision": snapshot["library_revision"],
        "checked_references": CQ.summary(checked),
        "independent_validation": False,
        "writeback_eligible": False, "main_library_modified": False,
    }
    write_json(directory / "summary.json", summary)
    return summary


def parse_root_assignments(values):
    roots = {}
    for value in values or []:
        if "=" not in value:
            raise ValueError("status roots must use LIBRARY=PATH")
        library, path = value.split("=", 1)
        if library not in LIBRARIES:
            raise ValueError("unknown status library: " + library)
        roots[library] = path
    return roots


def run_status(out, roots=None):
    out = ensure_absent(out)
    roots = roots or {}
    rows = []
    for library, config in LIBRARIES.items():
        root_value = roots.get(library) or os.environ.get(config["env"])
        root = Path(root_value).expanduser() if root_value else None
        row = {
            "library": library, "skill": config["skill"],
            "package_dir_present": package_dir(config["skill"]).is_dir(),
            "skill_md_present": (SKILL_ROOT / config["skill"] / "SKILL.md").is_file(),
            "root_environment_variable": config["env"],
            "root_supplied": bool(root_value),
            "root_valid": bool(root and root.is_dir()),
            "cache_policy": "disabled_for_project_adapter",
            "index_state": "not_requested_by_status",
        }
        try:
            module = import_project_module(config["skill"], config["package"])
            row["package_status"] = "importable"
            row["skill_version"] = getattr(module, "__version__", None)
        except Exception as error:
            row["package_status"] = "unavailable"
            row["error"] = "%s: %s" % (type(error).__name__, error)
        rows.append(row)
    diagnosis = {
        "library": "diagnosis", "skill": "spectral-diagnosis",
        "package_dir_present": package_dir("spectral-diagnosis").is_dir(),
        "skill_md_present": (SKILL_ROOT / "spectral-diagnosis" / "SKILL.md").is_file(),
        "external_data_root_required": False,
    }
    try:
        engine = load_diagnosis_engine()
        diagnosis["package_status"] = "importable"
        diagnosis["snapshot"] = diagnosis_snapshot(engine.__version__)
    except Exception as error:
        diagnosis["package_status"] = "unavailable"
        diagnosis["error"] = "%s: %s" % (type(error).__name__, error)
    rows.append(diagnosis)
    output = {
        "schema": STATUS_SCHEMA, "skills": rows,
        "ready": all(
            row.get("package_status") == "importable" and
            (row["library"] == "diagnosis" or row.get("root_valid"))
            for row in rows
        ),
        "candidate_only": True, "main_library_modified": False,
        "boundary": "状态检查不建立索引、不写缓存，也不构成真实库科学验证。",
    }
    directory = create_output(out)
    write_json(directory / "status.json", output)
    return {
        "schema": STATUS_SCHEMA, "ready": output["ready"],
        "skills": [{key: row.get(key) for key in (
            "library", "package_status", "root_supplied", "root_valid", "error",
        ) if key in row} for row in rows],
        "main_library_modified": False,
    }


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    status = commands.add_parser("status")
    status.add_argument("--root", action="append", default=[], metavar="LIBRARY=PATH")
    status.add_argument("--out", required=True)

    search = commands.add_parser("search")
    search.add_argument("--library", choices=sorted(LIBRARIES), required=True)
    search.add_argument("--root")
    search.add_argument("--query", default="")
    search.add_argument("--group")
    search.add_argument("--mineral-only", action="store_true")
    search.add_argument("--limit", type=int, default=50)
    search.add_argument("--out", required=True)

    band = commands.add_parser("band")
    band.add_argument("--library", choices=sorted(LIBRARIES), required=True)
    band.add_argument("--root")
    band.add_argument("--record", required=True)
    band.add_argument("--sensor")
    band.add_argument("--grain")
    band.add_argument("--wrange")
    band.add_argument("--window", type=float, nargs=2, required=True, metavar=("LO", "HI"))
    band.add_argument("--valid", type=float, nargs=2, required=True, metavar=("LO", "HI"))
    mode = band.add_mutually_exclusive_group(required=True)
    mode.add_argument("--cr", dest="continuum", action="store_true")
    mode.add_argument("--raw", dest="continuum", action="store_false")
    band.add_argument("--include-chemistry", action="store_true")
    band.add_argument("--out", required=True)

    diagnose = commands.add_parser("diagnose")
    diagnose.add_argument("--input", required=True)
    diagnose.add_argument("--depth-min", type=float, default=0.02)
    diagnose.add_argument("--exclude-entry")
    diagnose.add_argument("--sensor")
    diagnose.add_argument("--measurement")
    diagnose.add_argument("--fingerprint-policies", type=Path)
    diagnose.add_argument("--out", required=True)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "status":
            summary = run_status(args.out, parse_root_assignments(args.root))
        elif args.command == "search":
            summary = run_search(
                args.library, args.out, root=args.root, query=args.query,
                group=args.group, mineral_only=args.mineral_only, limit=args.limit,
            )
        elif args.command == "band":
            summary = run_band(
                args.library, args.record, args.out, root=args.root,
                window=args.window, valid=args.valid, continuum=args.continuum,
                sensor=args.sensor, grain=args.grain, wrange=args.wrange,
                include_chemistry=args.include_chemistry,
            )
        else:
            summary = run_diagnosis(
                args.input, args.out, depth_min=args.depth_min,
                exclude_entry=args.exclude_entry, sensor=args.sensor, measurement=args.measurement,
                fingerprint_policies=(json.loads(args.fingerprint_policies.read_bytes())
                                      if args.fingerprint_policies else None),
            )
    except (OSError, ValueError, ImportError, KeyError) as error:
        parser.exit(1, "error: %s\n" % error)
    print(json.dumps(jsonable(summary), ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
