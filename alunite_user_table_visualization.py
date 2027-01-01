#!/usr/bin/env python3
"""Visualize the user-supplied alunite X_Na table and formal v2 candidates."""
import argparse
import json
from pathlib import Path

import numpy as np
import matplotlib.pyplot as plt
from matplotlib import font_manager

ROOT = Path(__file__).resolve().parent
BANDS = ("OH_1.47", "alunite_1.77", "alunite_2.32")
BAND_LABELS = {"OH_1.47": "1.47 µm", "alunite_1.77": "1.77 µm", "alunite_2.32": "2.32 µm"}
BLUE = "#257de0"
ORANGE = "#f47230"
AQUA = "#00b894"
INK = "#191919"
SECONDARY = "#666666"
GRID = "#e7e7e7"
SURFACE = "#ffffff"
EVIDENCE_MARKERS = {
    "atomic_absorption_measured": "o",
    "oxide_table_derived_shared_XRF": "^",
    "synthetic_preparation_label": "s",
    "endmember_assignment_not_measured": "D",
}
EVIDENCE_LABELS = {
    "atomic_absorption_measured": "原子吸收",
    "oxide_table_derived_shared_XRF": "共享氧化物表派生",
    "synthetic_preparation_label": "合成制备标签",
    "endmember_assignment_not_measured": "端元归属（非实测）",
}
SHORT = {
    "HS295_shared_chemistry": "HS295",
    "Alunite_GDS84_Na03": "GDS84",
    "Alunite_RES-9_Summitv_(400C)": "RES-9",
    "Alunite_GDS83_Na63": "GDS83",
    "Alunite_SUSTDA-20": "SUSTDA",
    "Alunite_RES-3_Na_Syn_(450C)": "RES-3",
    "Alunite_RES-4_Na_Syn_(300C)": "RES-4",
    "Alunite_RES10_NA56%_Syn_450C": "RES10",
    "Alunite_RES12_NA78%_Syn_450C": "RES12",
    "Alunite_RES-2_K_Syn_(450C)": "RES-2",
    "Alunite_GDS96_K_Syn_(250C)": "GDS96",
}


def find_model(models, model_id):
    return next(row for row in models if row["model_id"] == model_id)


def build_source(report):
    records = json.loads((report / "user_table_records.json").read_text(encoding="utf-8"))
    models = json.loads((report / "user_table_candidates.json").read_text(encoding="utf-8"))
    groups = []
    for group in sorted({row["specimen_group"] for row in records}):
        rows = [row for row in records if row["specimen_group"] == group]
        values = {row["X_Na_fraction"] for row in rows}
        if len(values) != 1:
            raise ValueError("inconsistent user-table group: " + group)
        groups.append({
            "specimen_group": group,
            "label": SHORT.get(group, group),
            "X_Na_fraction": next(iter(values)),
            "evidence_type": rows[0]["evidence_type"],
            "multiphase_review": any(row["multiphase_review"] for row in rows),
            "record_count": len(rows),
        })
    groups.sort(key=lambda row: (row["X_Na_fraction"], row["label"]))
    r2 = {}
    for band in BANDS:
        r2[band] = {
            subset: find_model(models, f"user_table_{subset}_{band}_raw_center_nm")["fit"]["r2"]
            for subset in ("all", "one_per_group", "exclude_endmember")
        }
    scatter = {}
    for band in BANDS:
        selected = find_model(models, f"user_table_one_per_group_{band}_raw_center_nm")
        points = []
        for group, x, y in zip(selected["specimen_groups"], selected["predictor_values"], selected["observed_values"]):
            row = next(row for row in groups if row["specimen_group"] == group)
            points.append({**row, "raw_center_nm": x, "observed_XNa_fraction": y})
        scatter[band] = {"model": selected, "points": points}
    return {
        "groups": groups,
        "R2_raw": r2,
        "scatter": scatter,
        "counts": {"user_rows": 19, "mapped_records": len(records), "names": len({row["name"] for row in records}), "groups": len(groups)},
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


def scatter_panel(axis, data, title, label, annotate=False):
    points = data["points"]
    selected = data["model"]
    x = np.asarray([row["raw_center_nm"] for row in points])
    y = np.asarray([row["observed_XNa_fraction"] for row in points])
    slope, intercept = selected["fit"]["coefficients"]
    line_x = np.linspace(x.min(), x.max(), 100)
    axis.plot(line_x, slope * line_x + intercept, color=BLUE, linewidth=2, zorder=2)
    for row, px, py in zip(points, x, y):
        marker = EVIDENCE_MARKERS[row["evidence_type"]]
        axis.scatter(px, py, s=105, color=BLUE, marker=marker, facecolor=SURFACE if row["multiphase_review"] else BLUE, edgecolor=BLUE, linewidth=2, zorder=3)
        if annotate and row["label"] in {"HS295", "GDS84", "RES-9", "GDS83"}:
            offsets = {"HS295": (8, 8), "GDS84": (8, -14), "RES-9": (8, 8), "GDS83": (8, 8), "SUSTDA": (-42, 10), "RES-3": (-30, 10), "RES-4": (-30, -15)}
            axis.annotate(row["label"], (px, py), xytext=offsets[row["label"]], textcoords="offset points", fontsize=8, color=SECONDARY)
    axis.set_ylim(-0.08, 1.08)
    axis.set_xlabel("raw 吸收波长（nm）")
    axis.set_ylabel("用户表 X_Na（摩尔分数）")
    axis.set_title(title, loc="left", fontweight="bold")
    axis.text(0.03, 0.96, f"R²={selected['fit']['r2']:.4f}\n组留出 RMSE={selected['leave_groups_out']['rmse']:.4f}", transform=axis.transAxes, va="top", fontsize=9, color=INK)
    panel_label(axis, label)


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

    # A: one point per shared specimen/chemistry group; shape carries evidence type.
    axis = axes[0]
    groups = source["groups"]
    for index, row in enumerate(groups):
        value = row["X_Na_fraction"]
        axis.hlines(index, 0, value, color=BLUE, linewidth=2)
        axis.scatter(value, index, s=105, color=BLUE, marker=EVIDENCE_MARKERS[row["evidence_type"]], facecolor=SURFACE if row["multiphase_review"] else BLUE, edgecolor=BLUE, linewidth=2, zorder=3)
        axis.text(value + 0.025, index, f"{value * 100:.2f}%", va="center", fontsize=8, color=INK)
    axis.set_yticks(np.arange(len(groups)), [row["label"] for row in groups])
    axis.set_xlim(0, 1.14)
    axis.set_xlabel("用户表 X_Na（摩尔分数）")
    axis.set_title("11 个标本／共享化学组", loc="left", fontweight="bold")
    handles = [plt.Line2D([0], [0], color=BLUE, marker=EVIDENCE_MARKERS[key], linewidth=0, label=EVIDENCE_LABELS[key]) for key in EVIDENCE_MARKERS]
    axis.legend(handles=handles, frameon=False, loc="lower right", fontsize=8)
    axis.grid(axis="x", color=GRID, linewidth=0.8)
    axis.grid(axis="y", visible=False)
    panel_label(axis, "A")

    # B: R2 sensitivity comparison on one axis.
    axis = axes[1]
    x = np.arange(len(BANDS))
    width = 0.24
    series = (("all", "全部用户表记录", BLUE), ("one_per_group", "每组一条记录", ORANGE), ("exclude_endmember", "排除 SUSTDA", AQUA))
    for index, (key, label, color) in enumerate(series):
        values = np.array([source["R2_raw"][band][key] for band in BANDS])
        bars = axis.bar(x + (index - 1) * width, values, width=width, color=color, label=label, zorder=2)
        if key == "one_per_group":
            for bar, value in zip(bars, values):
                axis.text(bar.get_x() + bar.get_width() / 2, value + 0.025, f"{value:.3f}", ha="center", fontsize=8, color=INK)
    axis.set_xticks(x, [BAND_LABELS[band] for band in BANDS])
    axis.set_ylim(0, 1.1)
    axis.set_ylabel("R²（raw 带位）")
    axis.set_title("共享化学分组与端元排除敏感性", loc="left", fontweight="bold")
    axis.legend(frameon=False, loc="lower center", bbox_to_anchor=(0.5, -0.27), ncol=3, fontsize=9)
    panel_label(axis, "B")

    scatter_panel(axes[2], source["scatter"]["alunite_2.32"], "2.32 µm：每组一条记录", "C", annotate=True)
    scatter_panel(axes[3], source["scatter"]["alunite_1.77"], "1.77 µm：弱关系未被隐藏", "D", annotate=False)

    fig.suptitle("用户指定明矾石 X_Na 表：固定端点候选模型", fontsize=21, fontweight="bold", color=INK)
    fig.text(0.5, 0.953, "19 行输入 · 20 条记录 · 15 个名称 · 11 个共享标本／化学组", ha="center", fontsize=12, color=SECONDARY)
    fig.text(0.5, 0.015, "证据类型分轨，点形区分来源；用户表不是独立化学验证集；候选模型不自动反演未知样品或写回主库。", ha="center", fontsize=10, color=SECONDARY)
    fig.savefig(out / "alunite_user_table_model.png", dpi=200, bbox_inches="tight")
    fig.savefig(out / "alunite_user_table_model.pdf", bbox_inches="tight")
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, default=ROOT / "reports" / "alunite-user-table-model-v2")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    source = build_source(args.report.resolve())
    (out / "source_data.json").write_text(json.dumps(source, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    make_figure(source, out)
    print(json.dumps({"out": str(out), **source["counts"], "independent_external_validation": False}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
