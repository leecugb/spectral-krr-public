"""Explicit spectral/chemistry record resolution for auditable model datasets."""
import json
from pathlib import Path

import spectral_skill_integration as S

SCHEMA = "spectral-model-record-manifest/1.0"


def load_manifest(path):
    path = Path(path)
    value = json.loads(path.read_text(encoding="utf-8"))
    if value.get("schema") != SCHEMA:
        raise ValueError("unsupported model record manifest schema")
    if not value.get("protocols") or not value.get("datasets"):
        raise ValueError("manifest requires protocols and datasets")
    for name, dataset in value["datasets"].items():
        records = dataset.get("records") or []
        expanded = []
        defaults = dataset.get("defaults") or {}
        for original in records:
            base = value.get("record_library", {}).get(original.get("ref"), {}) if original.get("ref") else {}
            if original.get("ref") and not base:
                raise ValueError("unknown record reference: " + original["ref"])
            row = {**base, **defaults, **original}
            row.pop("ref", None)
            expanded.append(row)
        dataset["records"] = expanded
        records = expanded
        samples = [row.get("sample") for row in records]
        if len(samples) != len(set(samples)):
            raise ValueError("duplicate sample within dataset: " + name)
        for row in records:
            if not row.get("sample") or not row.get("library"):
                raise ValueError("every model record needs sample and library")
            row.setdefault("specimen_key", row["sample"])
    return value


class RecordResolver:
    def __init__(self, adapters, record_library=None):
        self.adapters = adapters
        self.record_library = record_library or {}

    def expand(self, spec):
        if spec.get("ref"):
            if spec["ref"] not in self.record_library:
                raise ValueError("unknown record reference: " + spec["ref"])
            return {**self.record_library[spec["ref"]], **spec}
        return spec

    def resolve(self, spec):
        spec = self.expand(spec)
        library = spec.get("library")
        if library not in self.adapters:
            raise ValueError("unsupported or unavailable library: " + str(library))
        lib = self.adapters[library].lib
        if library == "relab":
            try:
                record = lib.get(spec["spec_id"].lower())
            except KeyError:
                raise ValueError("RELAB product not found: " + str(spec.get("spec_id"))) from None
            for field, key in (("record_name", "name"), ("geometry", "geometry"),
                               ("subdir", "subdir")):
                if spec.get(field) is not None and getattr(record, key) != spec[field]:
                    raise ValueError("RELAB %s mismatch for %s" % (field, spec["spec_id"]))
            return record
        records = list(lib.records)
        for field, attribute in (
            ("record_name", "name"), ("sample_id", "sample_id"),
            ("sensor", "sensor"), ("instrument", "instrument"),
            ("quality", "quality"), ("mtype", "mtype"),
            ("grain", "grain"), ("wrange", "wrange"),
        ):
            if spec.get(field) is not None:
                records = [row for row in records if getattr(row, attribute) == spec[field]]
        if len(records) != 1:
            raise ValueError(
                "record must resolve uniquely: %s/%s produced %d matches" %
                (library, spec.get("record_name") or spec.get("sample_id"), len(records))
            )
        return records[0]

    def resolve_many(self, spec):
        """Resolve either one exact record or an explicitly declared replicate pool."""
        spec = self.expand(spec)
        if spec.get("selection") != "all_reliable_sensor_mean":
            return [self.resolve(spec)]
        if spec.get("library") != "usgs":
            raise ValueError("sensor mean is only declared for the legacy USGS chlorite pool")
        lib = self.adapters["usgs"].lib
        records = lib.search(name=spec["name_contains"],
                             sensor=spec.get("sensors") or ["NIC4", "ASDNG"])
        if not records:
            raise ValueError("empty declared USGS replicate pool: " + spec["name_contains"])
        if spec.get("expected_count") is not None and len(records) != spec["expected_count"]:
            raise ValueError("USGS replicate-pool count changed for %s: %d" %
                             (spec["name_contains"], len(records)))
        return records


def source_evidence(adapter, record):
    files = adapter.source_files(record)
    return {"record": S.normalize_record(adapter.library, record, adapter.root),
            "files": files, "source_sha256": S.source_digest(files)}


def chemistry_from_record(resolver, record_spec, chemistry_spec=None):
    """Read full chemistry and preserve provenance, detection limits and phase rows."""
    chemistry_spec = chemistry_spec or {}
    source_spec = dict(chemistry_spec.get("source_record") or record_spec)
    source_spec["library"] = chemistry_spec.get("library") or record_spec["library"]
    source_adapter = resolver.adapters[source_spec["library"]]
    source_record = resolver.resolve(source_spec)
    library = source_spec["library"]
    if library == "usgs":
        full = source_adapter.lib.metadata.entry(source_record.meta_filename)
        oxides = full.get("oxides") or {}
        value = {"oxides": oxides, "full": full, "apfu": None, "rows": []}
    elif library == "eco":
        full = source_adapter.lib.chemistry_full(source_record)
        formula = source_adapter.lib.formula(source_record)
        oxides = (full or {}).get("oxides") or {}
        value = {"oxides": oxides, "full": full, "apfu": formula,
                 "rows": (full or {}).get("blocks") or []}
    else:
        rows = source_adapter.lib.chemistry_rows(source_record)
        phase = chemistry_spec.get("phase")
        selected = [row for row in rows if phase is None or row.get("phase") == phase]
        if chemistry_spec.get("selection_index") is not None:
            index = chemistry_spec["selection_index"]
            selected = rows[index:index + 1]
        if len(selected) != 1:
            raise ValueError(
                "RELAB chemistry must select one phase row explicitly: %s produced %d" %
                (record_spec["sample"], len(selected))
            )
        value = {"oxides": selected[0].get("oxides") or {}, "full": selected[0],
                 "apfu": None, "rows": rows}
    value["source"] = source_evidence(source_adapter, source_record)
    value["source"]["chemistry_library"] = library
    value["source"]["phase"] = chemistry_spec.get("phase")
    value["source"]["sources_methods"] = (
        value["full"].get("sources_methods") if isinstance(value["full"], dict) else None
    )
    return value


def apply_chemistry_contract(chemistry, record_spec):
    """Apply required fields and declared total-iron conventions without silent zeros."""
    oxides = dict(chemistry.get("oxides") or {})
    missing = [key for key in record_spec.get("required_oxides") or []
               if oxides.get(key) is None]
    if missing:
        raise ValueError("required chemistry missing for %s: %s" %
                         (record_spec["sample"], missing))
    reporting = record_spec.get("iron_reporting", "any_total_iron")
    zero_fill = []
    if reporting == "split":
        missing_iron = [key for key in ("Fe2O3", "FeO") if oxides.get(key) is None]
        if missing_iron:
            raise ValueError("split iron analysis required for %s" % record_spec["sample"])
    elif reporting == "Fe2O3_total":
        if oxides.get("Fe2O3") is None:
            raise ValueError("Fe2O3 total-iron analysis required for " + record_spec["sample"])
        if oxides.get("FeO") is None:
            oxides["FeO"] = 0.0
            zero_fill.append("FeO")
    elif reporting == "FeO_total":
        if oxides.get("FeO") is None:
            raise ValueError("FeO total-iron analysis required for " + record_spec["sample"])
        if oxides.get("Fe2O3") is None:
            oxides["Fe2O3"] = 0.0
            zero_fill.append("Fe2O3")
    elif reporting == "any_total_iron":
        if oxides.get("Fe2O3") is None and oxides.get("FeO") is None:
            raise ValueError("total iron analysis required for " + record_spec["sample"])
        for key in ("Fe2O3", "FeO"):
            if oxides.get(key) is None:
                oxides[key] = 0.0
                zero_fill.append(key)
    else:
        raise ValueError("unknown iron reporting convention: " + reporting)
    return oxides, {
        "iron_reporting": reporting,
        "explicit_zero_fill": zero_fill,
        "zero_fill_reason": "declared total-iron reporting convention; not an undifferentiated missing-value imputation",
        "required_oxides": record_spec.get("required_oxides") or [],
    }
