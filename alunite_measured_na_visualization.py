#!/usr/bin/env python3
"""Visualize measured-Na alunite evidence and fixed-endpoint candidate models."""
import argparse
import json
from pathlib import Path

import numpy as np
import matplotlib.pyplot as plt
from matplotlib import font_manager

ROOT = Path(__file__).resolve().parent
BANDS = ("OH_1.47", "alunite_1.77", "alunite_2.32")
BAND_LABELS = {"OH_1.47": "1.47 µm", "alunite_1.77": "1.77 µm", "alunite_2.32": "2.32 µm"}
COLORS = {"blue": "#257de0", "orange": "#f47230", "aqua": "#00b894"}
INK = "#191919"
SECONDARY = "#666666"
GRID = "#e7e7e7"
SURFACE = "#ffffff"
METHOD_COLORS = {
    "atomic_absorption_analysis": COLORS["blue"],
    "XRF": COLORS["orange"],
    "bulk_compositional_analysis_method_not_specified": COLORS["aqua"],
}
METHOD_LABELS = {
    "atomic_absorption_analysis": "原子吸收",
    "XRF": "XRF",
    "bulk_compositional_analysis_method_not_specified": "bulk（方法未明）",
}
GROUP_LABELS = {
    "CU91-217H_shared_bulk_specimen": "CU91-217H/H1",
}


def model(models, model_id):
    return next(row for row in models if row["model_id"] == model_id)


def build_source(v3, v4):
    synthetic = json.loads((v3 / "composition_candidates.json").read_text(encoding="utf-8"))
    evidence = json.loads((v4 / "measured_composition_evidence.json").read_text(encoding="utf-8"))
    measured = json.loads((v4 / "measured_composition_candidates.json").read_text(encoding="utf-8"))
    groups = []
    for group in sorted({row["specimen_group"] for row in evidence}):
        rows = [row for row in evidence if row["specimen_group"] == group]
        values = {row["measured_Na_fraction"] for row in rows}
        if len(values) != 1:
            raise ValueError("shared specimen group has inconsistent Na evidence: " + group)
        first = rows[0]
        groups.append({
            "specimen_group": group,
            "label": GROUP_LABELS.get(group, first["sample_id"]),
            "names": sorted({row["name"] for row in rows}),
            "measured_Na_fraction": first["measured_Na_fraction"],
            "measurement_method": first["measurement_method"],
            "multiphase_review": any(bool(row["multiphase_alunite_scope"]) for row in rows),
            "record_count": len(rows),
        })
    groups.sort(key=lambda row: row["measured_Na_fraction"])
    r2 = {}
    for band in BANDS:
        r2[band] = {
            "synthetic_450C_raw": model(synthetic, f"fixed_endpoint_Na_label_vs_{band}_raw_center_nm")["fit"]["r2"],
            "measured_all_raw": model(measured, f"measured_Na_all_{band}_raw_center_nm")["fit"]["r2"],
            "measured_AA_raw": model(measured, f"measured_Na_atomic_absorption_{band}_raw_center_nm")["fit"]["r2"],
        }
    aa_models = {
        band: model(measured, f"measured_Na_atomic_absorption_{band}_raw_center_nm")
        for band in BANDS
    }
    return {
        "evidence_records": evidence,
        "specimen_groups": groups,
        "R2_raw_center": r2,
        "AA_models": aa_models,
        "counts": {"records": len(evidence), "names": len({row["name"] for row in evidence}), "specimen_groups": len(groups)},
        "independent_external_validation": False,
        "automatic_composition_inversion_allowed": False,
        "writeback_eligible": False,
    }


def style_axis(axis):
    axis.set_facecolor(SURFACE)
    axis.grid(axis="y", color=GRID, linewidth=0.8)
    axis.set_axisbelow(True)
    for side in ("top", "right"):
        axis.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        axis.spines[side].set_color("#c2c2c2")
        axis.spines[side].set_linewidth(0.8)
    axis.tick_params(colors=SECONDARY, labelsize=9)
    axis.title.set_color(INK)
    axis.xaxis.label.set_color(SECONDARY)
    axis.yaxis.label.set_color(SECONDARY)


def panel_label(axis, label):
    axis.text(-0.14, 1.06, label, transform=axis.transAxes, fontsize=13, fontweight="bold", color=INK)


def make_figure(source, out):
    font_path = Path(r"C:\Windows\Fonts\NotoSansSC-VF.ttf")
    if font_path.exists():
        font_manager.fontManager.addfont(font_path)
        family = font_manager.FontProperties(fname=font_path).get_name()
    else:
        family = "sans-serif"
    plt.rcParams.update({"font.family": family, "axes.unicode_minus": False, "figure.facecolor": SURFACE, "savefig.facecolor": SURFACE, "font.size": 10})
    fig, axes = plt.subplots(2, 2, figsize=(15, 10), layout="constrained")
    fig.get_layout_engine().set(rect=(0.02, 0.065, 0.96, 0.89))
    axes = axes.ravel()
    for axis in axes:
        style_axis(axis)

    # A: one observation per specimen group, with method and multiphase markers.
    axis = axes[0]
    groups = source["specimen_groups"]
    y = np.arange(len(groups))
    for index, row in enumerate(groups):
        value = row["measured_Na_fraction"]
        color = METHOD_COLORS[row["measurement_method"]]
        axis.hlines(index, 0, value, color=color, linewidth=2)
        axis.scatter(
            value, index, s=110, color=color, marker="o",
            facecolor=SURFACE if row["multiphase_review"] else color,
            edgecolor=color, linewidth=2, zorder=3,
        )
        axis.text(value + 0.025, index, f"{value:.3f}", va="center", fontsize=9, color=INK)
    axis.set_yticks(y, [row["label"] for row in groups])
    axis.set_xlim(0, 0.94)
    axis.set_xlabel("实测 Na 摩尔分数")
    axis.set_title("纳入建模的 7 个标本组", loc="left", fontweight="bold")
    handles = [plt.Line2D([0], [0], color=color, marker="o", linewidth=2, label=METHOD_LABELS[method]) for method, color in METHOD_COLORS.items()]
    axis.legend(handles=handles, frameon=False, loc="lower right", fontsize=9)
    axis.text(0.25, 0.03, "空心点 = 多相／单相假设需审查", transform=axis.transAxes, fontsize=9, color=SECONDARY)
    axis.grid(axis="x", color=GRID, linewidth=0.8)
    axis.grid(axis="y", visible=False)
    panel_label(axis, "A")

    # B: raw-center R2, with synthetic labels and measured evidence kept separate.
    axis = axes[1]
    series = (
        ("synthetic_450C_raw", "450C 合成标签", COLORS["blue"]),
        ("measured_all_raw", "全部实测记录", COLORS["orange"]),
        ("measured_AA_raw", "原子吸收子集", COLORS["aqua"]),
    )
    x = np.arange(len(BANDS))
    width = 0.24
    for index, (key, label, color) in enumerate(series):
        values = np.array([source["R2_raw_center"][band][key] for band in BANDS])
        bars = axis.bar(x + (index - 1) * width, values, width=width, color=color, label=label, zorder=2)
        for band, bar, value in zip(BANDS, bars, values):
            if (key == "synthetic_450C_raw" and band != "alunite_1.77") or (key == "measured_AA_raw") or (key == "measured_all_raw" and band == "alunite_1.77"):
                axis.text(bar.get_x() + bar.get_width() / 2, value + 0.025, f"{value:.3f}", ha="center", fontsize=8, color=INK)
    axis.set_xticks(x, [BAND_LABELS[band] for band in BANDS])
    axis.set_ylim(0, 1.1)
    axis.set_ylabel("R²（raw 带位）")
    axis.set_title("合成标签与实测 Na 模型不可混称", loc="left", fontweight="bold")
    axis.legend(frameon=False, loc="upper right", fontsize=9)
    panel_label(axis, "B")

    # C: the AA 1.47 candidate, preserving repeated records and the RES-9 multiphase point.
    axis = axes[2]
    candidate = source["AA_models"]["OH_1.47"]
    x_values = np.asarray(candidate["predictor_values"])
    y_values = np.asarray(candidate["observed_values"])
    slope, intercept = candidate["fit"]["coefficients"]
    line_x = np.linspace(x_values.min() - 0.25, x_values.max() + 0.25, 100)
    axis.plot(line_x, slope * line_x + intercept, color=COLORS["blue"], linewidth=2, zorder=2)
    for entry, x_value, y_value in zip(candidate["entries"], x_values, y_values):
        review = "RES-9" in entry
        axis.scatter(x_value, y_value, s=95, color=COLORS["blue"], facecolor=SURFACE if review else COLORS["blue"], edgecolor=COLORS["blue"], linewidth=2, zorder=3)
    for entry in sorted(set(candidate["entries"])):
        indices = [index for index, value in enumerate(candidate["entries"]) if value == entry]
        x_mean = float(np.mean(x_values[indices]))
        y_mean = float(np.mean(y_values[indices]))
        label = "GDS84" if "GDS84" in entry else "GDS83" if "GDS83" in entry else "GDS82" if "GDS82" in entry else "RES-9"
        offsets = {"GDS84": (8, -13), "GDS83": (8, 8), "GDS82": (-34, 10), "RES-9": (8, 8)}
        axis.annotate(label, (x_mean, y_mean), xytext=offsets[label], textcoords="offset points", fontsize=9, color=SECONDARY)
    axis.text(0.04, 0.96, f"R²={candidate['fit']['r2']:.4f}\n标本组留出 RMSE={candidate['leave_groups_out']['rmse']:.4f}", transform=axis.transAxes, va="top", fontsize=9, color=INK)
    axis.set_xlabel("1.47 µm raw 吸收波长（nm）")
    axis.set_ylabel("实测 Na 摩尔分数")
    axis.set_title("原子吸收子集：仅 4 个标本组", loc="left", fontweight="bold")
    panel_label(axis, "C")

    # D: fit versus group-held-out error for the same AA models.
    axis = axes[3]
    fit_rmse = [source["AA_models"][band]["fit"]["rmse"] for band in BANDS]
    group_rmse = [source["AA_models"][band]["leave_groups_out"]["rmse"] for band in BANDS]
    bars1 = axis.bar(x - width / 2, fit_rmse, width=width, color=COLORS["blue"], label="拟合内 RMSE", zorder=2)
    bars2 = axis.bar(x + width / 2, group_rmse, width=width, color=COLORS["orange"], label="标本组留出 RMSE", zorder=2)
    for bar, value in zip(bars2, group_rmse):
        axis.text(bar.get_x() + bar.get_width() / 2, value + 0.015, f"{value:.3f}", ha="center", fontsize=8, color=INK)
    axis.set_xticks(x, [BAND_LABELS[band] for band in BANDS])
    axis.set_ylim(0, 0.60)
    axis.set_ylabel("Na 摩尔分数 RMSE")
    axis.set_title("留出误差揭示的候选边界", loc="left", fontweight="bold")
    axis.legend(frameon=False, loc="upper left", fontsize=9)
    panel_label(axis, "D")

    fig.suptitle("明矾石实测 Na/K 证据与固定端点候选模型", fontsize=21, fontweight="bold", color=INK)
    fig.text(0.5, 0.953, "16 条记录 · 8 个名称 · 7 个标本组 · 文本型实测成分与 450C 制备标签分轨", ha="center", fontsize=12, color=SECONDARY)
    fig.text(0.5, 0.015, "候选关系而非独立定标：bulk／多相不提升为纯端元；标本组留出不是独立外部验证；不自动成分反演，不写回主库。", ha="center", fontsize=10, color=SECONDARY)
    fig.savefig(out / "alunite_measured_na_summary.png", dpi=200, bbox_inches="tight")
    fig.savefig(out / "alunite_measured_na_summary.pdf", bbox_inches="tight")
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
    print(json.dumps({"out": str(out), **source["counts"], "independent_external_validation": False}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
