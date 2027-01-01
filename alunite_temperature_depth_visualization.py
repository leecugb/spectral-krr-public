#!/usr/bin/env python3
"""Scatter plot of qualified alunite CR depth versus preparation temperature labels."""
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
INK = "#191919"
SECONDARY = "#666666"
GRID = "#e7e7e7"
SURFACE = "#ffffff"
DIRECTION = {"increasing": "增加", "decreasing": "下降", "nonmonotonic": "非单调", "unchanged": "不变", "unresolved_missing_parameter": "参数未决"}


def build_source(report):
    rows = json.loads((report / "temperature_observations.json").read_text(encoding="utf-8"))
    selected = []
    for band in BANDS:
        for endmember in ("Na", "K"):
            row = next(
                row for row in rows
                if row["band_key"] == band and row["parameter"] == "CR_depth" and row["endmember"] == endmember
            )
            selected.append(row)
    return {
        "source_report": "reports/alunite-fixed-endpoint-v3/temperature_observations.json",
        "parameter": "CR_depth",
        "trajectories": selected,
        "absolute_temperature_prediction": False,
        "independent_temperature_validation": False,
        "raw_missing_trajectories_imputed": False,
        "writeback_eligible": False,
    }


def make_figure(source, out):
    font_path = Path(r"C:\Windows\Fonts\NotoSansSC-VF.ttf")
    if font_path.exists():
        font_manager.fontManager.addfont(font_path)
        family = font_manager.FontProperties(fname=font_path).get_name()
    else:
        family = "sans-serif"
    plt.rcParams.update({"font.family": family, "axes.unicode_minus": False, "figure.facecolor": SURFACE, "savefig.facecolor": SURFACE, "font.size": 11})
    fig, axes = plt.subplots(1, 3, figsize=(15, 5.8), layout="constrained")
    fig.get_layout_engine().set(rect=(0.02, 0.11, 0.96, 0.83))
    for index, band in enumerate(BANDS):
        axis = axes[index]
        axis.set_facecolor(SURFACE)
        axis.grid(color=GRID, linewidth=0.8)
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
        rows = [row for row in source["trajectories"] if row["band_key"] == band]
        for row, color, marker in zip(rows, (BLUE, ORANGE), ("o", "s")):
            endmember = row["endmember"]
            x = row["temperature_labels_C"]
            y = row["values"]
            if any(value is None for value in y):
                raise ValueError("qualified CR-depth trajectory unexpectedly contains missing values")
            axis.plot(x, y, color=color, linewidth=2, zorder=2)
            axis.scatter(x, y, s=105, color=color, marker=marker, edgecolor=SURFACE, linewidth=2, zorder=3, label=endmember)
            for entry, px, py in zip(row["entries"], x, y):
                if endmember == "Na":
                    offset = (-28, -17) if px == 150 else (8, -15) if px == 450 else (8, 8)
                else:
                    offset = (-32, 10) if px == 150 else (8, 10) if px == 450 else (8, 8)
                axis.annotate(entry, (px, py), xytext=offset, textcoords="offset points", fontsize=8, color=SECONDARY)
        direction = "；".join(f"{row['endmember']} {DIRECTION[row['observed_direction']]}" for row in rows)
        axis.set_title(f"{BAND_LABELS[band]}\n{direction}", loc="left", fontweight="bold", fontsize=13)
        axis.set_xlim(140, 460)
        axis.set_ylim(0, 0.28)
        axis.set_xticks((150, 250, 300, 450))
        axis.set_xlabel("制备温度标签（°C）")
        if index == 0:
            axis.set_ylabel("CR 吸收深度")
        axis.legend(frameon=False, loc="upper left", fontsize=9)
        axis.text(-0.14, 1.14, chr(ord("A") + index), transform=axis.transAxes, fontsize=13, fontweight="bold", color=INK)
    fig.suptitle("明矾石 CR 吸收深度—制备温度标签", fontsize=21, fontweight="bold", color=INK, y=1.04)
    fig.text(0.5, 0.93, "Na/K 分端元 · 仅使用合格 CR 深度 · 样品名逐点标注", ha="center", fontsize=12, color=SECONDARY)
    fig.text(0.5, 0.022, "温度是制备标签而非独立真值；raw 未通过轨迹未插补；不拟合绝对温度，不构成独立验证或写回。", ha="center", fontsize=10, color=SECONDARY)
    fig.savefig(out / "alunite_CR_depth_temperature.png", dpi=200, bbox_inches="tight")
    fig.savefig(out / "alunite_CR_depth_temperature.pdf", bbox_inches="tight")
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, default=ROOT / "reports" / "alunite-fixed-endpoint-v3")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    source = build_source(args.report.resolve())
    (out / "source_data.json").write_text(json.dumps(source, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    make_figure(source, out)
    print(json.dumps({"out": str(out), "trajectories": len(source["trajectories"]), "absolute_temperature_prediction": False, "independent_temperature_validation": False}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
