#!/usr/bin/env python3
"""Visualize the 2.32 um raw-center candidate against measured Na evidence."""
import argparse
import json
from pathlib import Path

import numpy as np
import matplotlib.pyplot as plt
from matplotlib import font_manager

ROOT = Path(__file__).resolve().parent
INK = "#191919"
SECONDARY = "#666666"
GRID = "#e7e7e7"
SURFACE = "#ffffff"
BLUE = "#257de0"
ORANGE = "#f47230"
RED = "#ec4647"
GROUP_LABELS = {"CU91-217H_shared_bulk_specimen": "CU91-217H/H1"}


def find_model(models, model_id):
    return next(row for row in models if row["model_id"] == model_id)


def build_source(v3, v4):
    v3_models = json.loads((v3 / "composition_candidates.json").read_text(encoding="utf-8"))
    measurements = json.loads((v3 / "fixed_endpoint_measurements.json").read_text(encoding="utf-8"))
    evidence = json.loads((v4 / "measured_composition_evidence.json").read_text(encoding="utf-8"))
    v4_models = json.loads((v4 / "measured_composition_candidates.json").read_text(encoding="utf-8"))
    synthetic_model = find_model(v3_models, "fixed_endpoint_Na_label_vs_alunite_2.32_raw_center_nm")
    measured_model = find_model(v4_models, "measured_Na_one_per_specimen_alunite_2.32_raw_center_nm")
    by_sample = {row["sample_id"]: row for row in measurements}
    synthetic = []
    for index, sample_id in enumerate(synthetic_model["entries"]):
        synthetic.append({
            "entry": sample_id,
            "raw_center_nm": by_sample[sample_id]["measurements"]["alunite_2.32"]["raw_center_nm"],
            "Na_label_fraction": synthetic_model["fit"]["predictions"][index] + synthetic_model["fit"]["residuals"][index],
        })
    # The measured model has one record per specimen group; attach review labels by record identity.
    by_file = {}
    for row in evidence:
        by_file.setdefault(row["name"], []).append(row)
    measured = []
    for entry, file, group, x, y in zip(
        measured_model["entries"], measured_model["record_files"], measured_model["specimen_groups"],
        measured_model["predictor_values"], measured_model["observed_values"],
    ):
        candidates = by_file[entry]
        matched = next((row for row in candidates if row["file"] == file), candidates[0])
        measured.append({
            "entry": entry,
            "file": file,
            "specimen_group": group,
            "label": GROUP_LABELS.get(group, matched["sample_id"]),
            "raw_center_nm": x,
            "measured_Na_fraction": y,
            "measurement_method": matched["measurement_method"],
            "multiphase_review": bool(matched["multiphase_alunite_scope"]),
        })
    residuals = []
    for fold in measured_model["leave_groups_out"]["folds"]:
        for value in fold.get("residuals") or []:
            group = fold["group"]
            residuals.append({
                "specimen_group": group,
                "label": GROUP_LABELS.get(group, group),
                "residual_Na_fraction": value,
            })
    return {
        "measured": measured,
        "synthetic_450C": synthetic,
        "measured_model": measured_model,
        "synthetic_model": synthetic_model,
        "group_holdout_residuals": residuals,
        "independent_external_validation": False,
        "automatic_composition_inversion_allowed": False,
        "writeback_eligible": False,
    }


def style_axis(axis):
    axis.set_facecolor(SURFACE)
    axis.grid(color=GRID, linewidth=0.8)
    axis.set_axisbelow(True)
    for side in ("top", "right"):
        axis.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        axis.spines[side].set_color("#c2c2c2")
        axis.spines[side].set_linewidth(0.8)
    axis.tick_params(colors=SECONDARY, labelsize=10)
    axis.title.set_color(INK)
    axis.xaxis.label.set_color(SECONDARY)
    axis.yaxis.label.set_color(SECONDARY)


def make_figure(source, out):
    font_path = Path(r"C:\Windows\Fonts\NotoSansSC-VF.ttf")
    if font_path.exists():
        font_manager.fontManager.addfont(font_path)
        family = font_manager.FontProperties(fname=font_path).get_name()
    else:
        family = "sans-serif"
    plt.rcParams.update({"font.family": family, "axes.unicode_minus": False, "figure.facecolor": SURFACE, "savefig.facecolor": SURFACE, "font.size": 11})
    fig, (axis, residual_axis) = plt.subplots(2, 1, figsize=(12, 10), height_ratios=(2.1, 1), layout="constrained")
    fig.get_layout_engine().set(rect=(0.03, 0.07, 0.95, 0.88))
    style_axis(axis)
    style_axis(residual_axis)

    measured = source["measured"]
    mx = np.asarray([row["raw_center_nm"] for row in measured])
    my = np.asarray([row["measured_Na_fraction"] for row in measured])
    slope, intercept = source["measured_model"]["fit"]["coefficients"]
    line_x = np.linspace(mx.min() - 0.2, mx.max() + 0.2, 150)
    axis.plot(line_x, slope * line_x + intercept, color=BLUE, linewidth=2, zorder=2, label="实测标本组候选拟合")
    for row, x, y in zip(measured, mx, my):
        axis.scatter(
            x, y, s=125, color=BLUE, marker="o",
            facecolor=SURFACE if row["multiphase_review"] else BLUE,
            edgecolor=BLUE, linewidth=2, zorder=3,
        )
    offsets = {
        "GDS84": (10, -17), "CU91-217A": (10, -17), "CU91-217D": (-70, 12),
        "RES-9": (10, 10), "CU91-217H/H1": (10, 12), "GDS83": (-62, 12), "GDS82": (-64, 12),
    }
    for row, x, y in zip(measured, mx, my):
        axis.annotate(row["label"], (x, y), xytext=offsets.get(row["label"], (8, 8)), textcoords="offset points", fontsize=9, color=SECONDARY)

    synthetic = source["synthetic_450C"]
    sx = np.asarray([row["raw_center_nm"] for row in synthetic])
    sy = np.asarray([row["Na_label_fraction"] for row in synthetic])
    s_slope, s_intercept = source["synthetic_model"]["fit"]["coefficients"]
    synth_line_x = np.linspace(sx.min() - 0.2, sx.max() + 0.2, 100)
    axis.plot(synth_line_x, s_slope * synth_line_x + s_intercept, color=ORANGE, linewidth=2, zorder=2, label="450C 合成标签拟合")
    axis.scatter(sx, sy, s=120, color=ORANGE, marker="s", edgecolor=SURFACE, linewidth=2, zorder=4, label="450C 合成标签点")
    axis.scatter([], [], color=BLUE, marker="o", label="实测标本组（空心=多相审查）")
    axis.set_xlim(2319.5, 2334.5)
    axis.set_ylim(-0.10, 1.08)
    axis.text(
        0.03, 0.97,
        f"实测：R²={source['measured_model']['fit']['r2']:.4f}，组留出 RMSE={source['measured_model']['leave_groups_out']['rmse']:.4f}\n"
        f"合成：R²={source['synthetic_model']['fit']['r2']:.4f}，LOO-RMSE={source['synthetic_model']['loo']['rmse']:.4f}",
        transform=axis.transAxes, va="top", fontsize=10, color=INK,
    )
    axis.set_xlabel("2.32 µm 带的 raw 吸收波长（nm）")
    axis.set_ylabel("实测 Na 摩尔分数／合成制备标签")
    axis.set_title("A  2300 nm 附近：实测关系明显弱于合成标签关系", loc="left", fontweight="bold", fontsize=14)
    axis.legend(frameon=False, loc="lower right", fontsize=9)

    residuals = source["group_holdout_residuals"]
    labels = [row["label"] for row in residuals]
    values = np.asarray([row["residual_Na_fraction"] for row in residuals])
    y = np.arange(len(residuals))
    colors = [RED if value > 0 else BLUE for value in values]
    residual_axis.barh(y, values, color=colors, height=0.52, zorder=3)
    residual_axis.axvline(0, color=SECONDARY, linewidth=1.2)
    residual_axis.set_yticks(y, labels)
    residual_axis.invert_yaxis()
    residual_axis.set_xlabel("标本组留出残差（实测 Na − 拟合 Na）")
    residual_axis.set_title("B  每个标本组完全留出的残差", loc="left", fontweight="bold", fontsize=14)
    residual_axis.grid(axis="x", color=GRID, linewidth=0.8)
    residual_axis.grid(axis="y", visible=False)
    residual_axis.text(0.01, 0.03, "红=正残差；蓝=负残差。每折排除该标本的全部记录。", transform=residual_axis.transAxes, fontsize=9, color=SECONDARY)

    fig.suptitle("明矾石 2.32 µm（约 2300 nm）raw 吸收波长—Na/K 证据", fontsize=20, fontweight="bold", color=INK)
    fig.text(0.5, 0.945, "7 个实测标本组与 4 个 450C 合成制备标签分轨展示", ha="center", fontsize=12, color=SECONDARY)
    fig.text(0.5, 0.017, "候选关系而非独立定标：多相 bulk 不提升为纯端元；组留出不是独立外部验证；不用于未知样品自动成分反演。", ha="center", fontsize=10, color=SECONDARY)
    fig.savefig(out / "alunite_2p32_raw_center.png", dpi=200, bbox_inches="tight")
    fig.savefig(out / "alunite_2p32_raw_center.pdf", bbox_inches="tight")
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--v3-report", type=Path, default=ROOT / "reports" / "alunite-fixed-endpoint-v3")
    parser.add_argument("--v4-report", type=Path, default=ROOT / "reports" / "alunite-fixed-endpoint-v4")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    source = build_source(args.v3_report.resolve(), args.v4_report.resolve())
    (out / "source_data.json").write_text(json.dumps(source, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    make_figure(source, out)
    print(json.dumps({"out": str(out), "measured_groups": len(source["measured"]), "synthetic_points": len(source["synthetic_450C"]), "independent_external_validation": False}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
