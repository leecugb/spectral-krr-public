#!/usr/bin/env python3
"""Report candidate model-knowledge coverage over the current SpectralKRR library.

The scan attaches knowledge only.  It supplies no independent composition and
performs no inversion, automatic promotion or main-library writeback.
"""
import argparse
import collections
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
import mechanism_audit as mechanism
import spectral_semantics as SS
import spectral_skill_integration as S
from spectral_modeling import knowledge as MK
import spectral_proposition_engine as SPE


def run(library_path, cards_dir, out, usgs_dir=None, entries=None, uids=None):
    out = S.ensure_absent(out)
    library = json.loads(Path(library_path).read_text(encoding="utf-8"))
    registry = MK.load_registry()
    repository = (SPE.OfficialRecordRepository(cards_dir, usgs_dir) if usgs_dir
                  else SPE.CardRepository(cards_dir))
    attachments = []
    errors = []
    for sample in library["samples"]:
        if entries and sample["entry"] not in entries:
            continue
        for feature in sample.get("features") or []:
            if uids and feature["uid"] not in uids:
                continue
            packet = SS.build_packet(sample, feature)
            if not MK.applicable_models(sample, feature, packet, registry):
                continue
            try:
                result = SPE.evaluate_feature(sample, feature, repository)
                attachments.append({
                    "identity": result["identity"],
                    "evaluation_state": result["evaluation"]["state"],
                    "H_state": result["H_state"],
                    "model_knowledge": result["model_knowledge"],
                    "writeback_eligible": False,
                })
            except Exception as error:
                errors.append({"entry": sample["entry"], "uid": feature["uid"],
                               "error": str(error)})
    model_counts = collections.Counter(
        model["model_id"] for row in attachments
        for model in row["model_knowledge"]["applicable_models"]
    )
    scope_counts = collections.Counter(
        row["model_knowledge"]["state"] for row in attachments
    )
    summary = {
        "schema": "spectral-model-knowledge-coverage/1.0",
        "library_revision": library["version_control"]["revision"],
        "library_sha256": RRM_sha256(library_path),
        "registered_models": len(registry["models"]),
        "propositions_with_model_knowledge": len(attachments),
        "model_attachments": sum(model_counts.values()),
        "model_counts": dict(sorted(model_counts.items())),
        "scope_states": dict(sorted(scope_counts.items())),
        "errors": errors,
        "evaluation_error_count": len(errors),
        "all_evaluations_succeeded": not errors,
        "coverage_complete_without_errors": not errors,
        "forward_evaluations": sum(len(row["model_knowledge"]["forward_evaluations"]) for row in attachments),
        "protocol_matched_residuals": sum(row["model_knowledge"]["numerical_comparison_allowed"] for row in attachments),
        "composition_inversions": 0,
        "automatic_model_promotions": 0,
        "scientific_status": "candidate_not_promoted",
        "independent_external_validation": False,
        "writeback_eligible_objects": 0,
        "main_library_modified": False,
        "boundary": "Candidate model cards only. No independent composition is supplied; default residual comparison and composition inversion are disabled.",
    }
    directory = S.create_output(out)
    S.write_json(directory / "attachments.json", attachments)
    S.write_json(directory / "summary.json", summary)
    return summary


def RRM_sha256(path):
    import reasoning_run_manifest as RRM
    return RRM.file_sha256(path)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, default=ROOT / "sample_parse_library.json")
    parser.add_argument("--cards-dir", type=Path, default=mechanism.CARD_DIR)
    parser.add_argument("--usgs-dir", type=Path)
    parser.add_argument("--entry", action="append", default=[])
    parser.add_argument("--uid", action="append", default=[])
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    summary = run(args.library, args.cards_dir, args.out, args.usgs_dir,
                  set(args.entry), set(args.uid))
    print(json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
