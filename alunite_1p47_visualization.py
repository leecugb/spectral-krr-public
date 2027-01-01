#!/usr/bin/env python3
"""Standalone 1.47 um raw-center candidate and grouped-holdout residuals."""
import argparse
import json
from pathlib import Path
import sys

import numpy as np
import matplotlib.pyplot as plt
from matplotlib import font_manager

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import alunite_user_table_visualization as UV

INK = "#191919"
SECONDARY = "#666666"
GRID = "#e7e7e7"
SURFACE = "#ffffff"
BLUE = "#257de0"
RED = "#ec4647"


def make_figure(data, out):
    font_path = Path(r"C:\Windows\Fonts\NotoSansSC-VF.ttf")
    if font_path.exists():
        font_manager.fontManager.addfont(font_path)
        family = font_manager.FontProperties(fname=font_path).get_name()
    else:
        family = "sans-serif"
    plt.rcParams.update({"font.family": family, "axes.unicode_minus": False, "figure.facecolor": SURFACE, "savefig.facecolor": SURFACE, "font.size": 11})
    fig, (axis, residual_axis) = plt.subplots(2, 1, figsize=(12, 10), height_ratios=(2.1, 1.1), layout="constrained")
    fig.get_layout_engine().set(rect=(0.03, 0.07, 0.95, 0.88))
    for ax in (axis, residual_axis):
        UV.style_axis(ax)

    selected = data["model"]
    points = data["points"]
    x = np.asarray([row["raw_center_nm"] for row in points])
    y = np.asarray([row["observed_XNa_fraction"] for row in points])
    slope, intercept = selected["fit"]["coefficients"]
    line_x = np.linspace(x.min(), x.max(), 100)
    axis.plot(line_x, slope * line_x + intercept, color=BLUE, linewidth=2, zorder=2)
    for row, px, py in zip(points, x, y):
        axis.scatter(px, py, s=115, color=BLUE, marker=UV.EVIDENCE_MARKERS[row["evidence_type"]], facecolor=SURFACE if row["multiphase_review"] else BLUE, edgecolor=BLUE, linewidth=2, zorder=3)
    offsets = {"HS295": (8, 10), "GDS84": (8, -17), "RES-9": (8, 8), "RES10": (8, -15), "GDS83": (8, 8), "RES12": (-42, 10)}
    for row, px, py in zip(points, x, y):
        if row["label"] in offsets:
            axis.annotate(row["label"], (px, py), xytext=offsets[row["label"]], textcoords="offset points", fontsize=9, color=SECONDARY)
    axis.set_ylim(-0.08, 1.08)
    axis.set_xlabel("1.47 µm 带的 raw 吸收波长（nm）")
    axis.set_ylabel("用户表 X_Na（摩尔分数）")
    axis.set_title("A  1.47 µm：每组一条记录的候选关系", loc="left", fontweight="bold", fontsize=14)
    axis.text(0.03, 0.96, f"R²={selected['fit']['r2']:.4f}\n组留出 RMSE={selected['leave_groups_out']['rmse']:.4f}", transform=axis.transAxes, va="top", fontsize=10, color=INK)
    handles = [plt.Line2D([0], [0], color=BLUE, marker=UV.EVIDENCE_MARKERS[key], linewidth=0, label=UV.EVIDENCE_LABELS[key]) for key in UV.EVIDENCE_MARKERS]
    axis.legend(handles=handles, frameon=False, loc="lower right", fontsize=9)

    residuals = []
    for fold in selected["leave_groups_out"]["folds"]:
        group = fold["group"]
        for value in fold.get("residuals") or []:
            residuals.append((UV.SHORT.get(group, group), value))
    labels = [row[0] for row in residuals]
    values = np.asarray([row[1] for row in residuals])
    positions = np.arange(len(residuals))
    residual_axis.barh(positions, values, color=[RED if value > 0 else BLUE for value in values], height=0.52, zorder=3)
    residual_axis.axvline(0, color=SECONDARY, linewidth=1.2)
    residual_axis.set_yticks(positions, labels)
    residual_axis.invert_yaxis()
    residual_axis.set_xlabel("标本组留出残差（观测 X_Na − 拟合 X_Na）")
    residual_axis.set_title("B  逐共享标本／化学组留出残差", loc="left", fontweight="bold", fontsize=14)
    residual_axis.grid(axis="x", color=GRID, linewidth=0.8)
    residual_axis.grid(axis="y", visible=False)
    largest = int(np.argmax(np.abs(values)))
    residual_axis.annotate(f"{values[largest]:+.3f}", (values[largest], largest), xytext=(8 if values[largest] < 0 else -42, 0), textcoords="offset points", va="center", fontsize=9, color=INK)
    residual_axis.text(0.01, 0.02, "红=正残差；蓝=负残差。共享化学记录不跨训练／测试折。", transform=residual_axis.transAxes, fontsize=9, color=SECONDARY)

    fig.suptitle("明矾石 1.47 µm raw 吸收波长—用户表 X_Na", fontsize=20, fontweight="bold", color=INK)
    fig.text(0.5, 0.945, "11 个共享标本／化学组 · 每组一条合格记录 · 证据类型以点形区分", ha="center", fontsize=12, color=SECONDARY)
    fig.text(0.5, 0.017, "候选关系而非独立化学定标；混合证据类型不作等价真值；不自动成分反演或写回主库。", ha="center", fontsize=10, color=SECONDARY)
    fig.savefig(out / "alunite_1p47_raw_center.png", dpi=200, bbox_inches="tight")
    fig.savefig(out / "alunite_1p47_raw_center.pdf", bbox_inches="tight")
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, default=ROOT / "reports" / "alunite-user-table-model-v2")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    source = UV.build_source(args.report.resolve())["scatter"]["OH_1.47"]
    (out / "source_data.json").write_text(json.dumps(source, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    make_figure(source, out)
    print(json.dumps({"out": str(out), "points": len(source["points"]), "R2": source["model"]["fit"]["r2"], "group_RMSE": source["model"]["leave_groups_out"]["rmse"], "independent_external_validation": False}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
