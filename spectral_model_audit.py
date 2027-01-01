#!/usr/bin/env python3
"""Run the real three-library model audit without modifying source libraries.

Outputs are candidate scientific evidence only.  No model is promoted and no
expert/main-library writeback is performed.
"""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
import reasoning_run_manifest as RRM
import spectral_skill_integration as S
from spectral_modeling.pipelines import AuditContext, run_pipelines

SCHEMA = "spectral-model-audit/1.0"


def file_state(path):
    path = Path(path)
    return {"mtime_ns": path.stat().st_mtime_ns, "size": path.stat().st_size} if path.exists() else None


def model_summary(result):
    evaluation = result["evaluation"]
    fit = evaluation["fit"]
    return {
        "model_id": result["model_id"],
        "n": fit["n_samples"], "rank": fit["rank"], "state": fit["state"],
        "coefficients": fit["coefficients"], "R2": fit.get("r2"),
        "RMSE_nm": fit.get("rmse"), "LOO_nm": evaluation["loo"]["rmse"],
        "condition_number": fit.get("condition_number"),
        "bootstrap_accepted": evaluation["bootstrap"]["accepted"],
        "bootstrap_rejected_rank": evaluation["bootstrap"]["rejected_rank"],
        "leave_specimen_out_state": evaluation["leave_specimen_out"]["state"],
        "leave_specimen_out_RMSE_nm": evaluation["leave_specimen_out"]["rmse"],
        "leave_library_out_state": evaluation.get("leave_library_out", {}).get("state"),
        "leave_library_out_RMSE_nm": evaluation.get("leave_library_out", {}).get("rmse"),
        "scientific_status": result["scientific_status"],
        "writeback_eligible": False,
    }


def archived_comparisons(results):
    """Keep archived and live-rebuilt coefficients/metrics side by side."""
    comparisons = {}
    for dataset in results.values():
        for name, archived in (dataset.get("archived_models") or {}).items():
            if name not in dataset["models"]:
                continue
            rebuilt = dataset["models"][name]["evaluation"]
            expected = next((value for key, value in archived.items()
                             if key.startswith("coefficients")), None)
            actual = rebuilt["fit"].get("coefficients")
            archived_loo = archived.get("LOOCV_nm", archived.get("LOO_nm"))
            comparisons[name] = {
                "archived_coefficients": expected,
                "rebuilt_coefficients": actual,
                "max_abs_coefficient_difference": (
                    max(abs(a - b) for a, b in zip(expected, actual))
                    if expected is not None and actual is not None else None
                ),
                "archived_LOO_nm": archived_loo,
                "rebuilt_LOO_nm": rebuilt["loo"]["rmse"],
                "archived_R2": archived.get("R2"),
                "rebuilt_R2": rebuilt["fit"].get("r2"),
            }
    return comparisons


def run(out, manifest, roots):
    out = S.ensure_absent(out)
    manifest = Path(manifest)
    protected = [ROOT / "sample_parse_library.json", ROOT / "expert_adjudications.json"]
    protected_before = {path.name: RRM.file_sha256(path) for path in protected}
    cache_paths = [
        Path(roots["usgs"]) / ".meta_cache.json",
        Path(roots["eco"]) / ".eco_cache.json",
        Path(roots["relab"]) / ".relab_cache.json",
    ]
    cache_before = {str(path): file_state(path) for path in cache_paths}
    context = AuditContext(manifest, roots)
    results = run_pipelines(context)
    protected_after = {path.name: RRM.file_sha256(path) for path in protected}
    cache_after = {str(path): file_state(path) for path in cache_paths}
    if protected_before != protected_after:
        raise RuntimeError("protected main-library content changed during model audit")
    if cache_before != cache_after:
        raise RuntimeError("external library cache changed during model audit")
    models = {
        name: model_summary(result)
        for result in results.values() for name, result in result["models"].items()
    }
    output = {
        "schema": SCHEMA, "audit_version": "2026-12-21.audit-v1",
        "input_manifest_sha256": RRM.file_sha256(manifest),
        "models": models,
        "archive_comparisons": archived_comparisons(results),
        "canonical_checks": {
            "white_structure_max_position_difference_nm":
                results["white_structure"]["canonical_max_position_difference_nm"],
            "white_structure_max_formula_difference":
                results["white_structure"]["canonical_max_formula_difference"],
            "chl13_max_position_difference_nm":
                results["chlorite_chl13"]["canonical_max_position_difference_nm"],
            "chl13_max_composition_difference":
                results["chlorite_chl13"]["canonical_max_composition_difference"],
        },
        "protected_library_sha256": protected_after,
        "external_cache_states_unchanged": True,
        "scientific_status": "candidate_not_promoted",
        "independent_external_validation": False,
        "expert_promotion_completed": False,
        "writeback_eligible": False, "main_library_modified": False,
        "boundary": "真实三库重算与验证轨迹是候选证据；原始、修正和后续模型不自动替换，也不构成独立外部泛化证明。",
    }
    directory = S.create_output(out)
    for name, result in results.items():
        S.write_json(directory / (name + ".json"), result)
    S.write_json(directory / "summary.json", output)
    manifest_value = json.loads(manifest.read_text(encoding="utf-8"))
    S.write_json(directory / "input_manifest.json", manifest_value)
    run_manifest = RRM.build_manifest(
        "spectral-model-audit-v1",
        inputs=[{"role": "record_manifest", "sha256": output["input_manifest_sha256"]}],
        stages=[
            {"name": "explicit_record_and_chemistry_resolution", "actor": "deterministic", "status": "completed"},
            {"name": "typed_band_recomputation", "actor": "deterministic", "status": "completed"},
            {"name": "rank_aware_model_validation", "actor": "deterministic", "status": "completed"},
        ],
        trajectories=[],
        human_handoffs=[{
            "actor": "human", "status": "required",
            "action": "Review corrected chemistry, duplicate removal, model scope and independent evidence before any promotion.",
        }],
        failure_events=[],
        accounting={"models_evaluated": len(models), "automatic_model_promotion": False},
        context_memory={"input_manifest_sha256": output["input_manifest_sha256"],
                        "resume_requires_same_snapshot": True},
    )
    S.write_json(directory / "run_manifest.json", run_manifest)
    lines = [
        "# Spectral model audit — candidate evidence", "",
        "真实三库只读重算完成。所有模型均为候选，未写回主库，未自动晋升。", "",
        "| Model | n | R² | RMSE (nm) | LOO (nm) | Status |",
        "|---|---:|---:|---:|---:|---|",
    ]
    for name, row in models.items():
        values = [row["R2"], row["RMSE_nm"], row["LOO_nm"]]
        lines.append("| %s | %d | %s | %s | %s | %s |" % (
            name, row["n"],
            "—" if values[0] is None else "%.4f" % values[0],
            "—" if values[1] is None else "%.3f" % values[1],
            "—" if values[2] is None else "%.3f" % values[2], row["state"],
        ))
    lines.extend(["", "修正化学、同标本去重和水处理分支均需人工复核。独立外部验证未完成。", ""])
    S.write_text(directory / "README.md", "\n".join(lines))
    return output


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path,
                        default=ROOT / "config" / "spectral_model_records.json")
    parser.add_argument("--usgs-root", required=True)
    parser.add_argument("--eco-root", required=True)
    parser.add_argument("--relab-root", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    roots = {"usgs": args.usgs_root, "eco": args.eco_root, "relab": args.relab_root}
    try:
        output = run(args.out, args.manifest, roots)
    except (OSError, ValueError, ImportError, KeyError) as error:
        parser.exit(1, "error: %s\n" % error)
    print(json.dumps(S.jsonable(output), ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
