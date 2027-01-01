#!/usr/bin/env python3
"""Visualize the frozen alunite fixed-endpoint v3 candidate analysis."""
import argparse
import collections
import json
from pathlib import Path

import numpy as np
import matplotlib.pyplot as plt
from matplotlib import font_manager

ROOT = Path(__file__).resolve().parent
BANDS = ("OH_1.47", "alunite_1.77", "alunite_2.32")
BAND_LABELS = {"OH_1.47": "1.47 µm", "alunite_1.77": "1.77 µm", "alunite_2.32": "2.32 µm"}
PARAMETERS = ("raw_center_nm", "CR_center_nm", "CR_depth")
PARAMETER_LABELS = {"raw_center_nm": "raw 带位", "CR_center_nm": "CR 带位", "CR_depth": "CR 深度"}
COLORS = {"blue": "#257de0", "orange": "#f47230", "aqua": "#00b894"}
STATUS = {"ok": "#0aac23", "review": "#fbb315", "coverage": "#dc3c3d"}
INK = "#191919"
SECONDARY = "#666666"
GRID = "#e7e7e7"
SURFACE = "#ffffff"


def load_inputs(report):
    summary = json.loads((report / "summary.json").read_text(encoding="utf-8"))
    measurements = json.loads((report / "fixed_endpoint_measurements.json").read_text(encoding="utf-8"))
    models = json.loads((report / "composition_candidates.json").read_text(encoding="utf-8"))
    temperatures = json.loads((report / "temperature_observations.json").read_text(encoding="utf-8"))
    return summary, measurements, models, temperatures


def build_source_data(summary, measurements, models, temperatures):
    qc = {}
    for band in BANDS:
        counts = collections.Counter(row["measurements"][band]["state"] for row in measurements)
        qc[band] = dict(sorted(counts.items()))
    r2 = {
        band: {
            parameter: next(
                row["fit"]["r2"] for row in models
                if row["band_key"] == band and row["parameter"] == parameter
            )
            for parameter in PARAMETERS
        }
        for band in BANDS
    }
    model = next(
        row for row in models
        if row["band_key"] == "alunite_2.32" and row["parameter"] == "raw_center_nm"
    )
    by_sample = {row["sample_id"]: row for row in measurements}
    scatter = []
    for index, entry in enumerate(model["entries"]):
        measurement = by_sample[entry]["measurements"]["alunite_2.32"]
        scatter.append({
            "entry": entry,
            "raw_center_nm": measurement["raw_center_nm"],
            "Na_label_fraction": model["fit"]["predictions"][index] + model["fit"]["residuals"][index],
        })
    depth = {
        band: {
            endmember: next(
                row for row in temperatures
                if row["band_key"] == band and row["parameter"] == "CR_depth" and row["endmember"] == endmember
            )
            for endmember in ("Na", "K")
        }
        for band in BANDS
    }
    return {
        "source_report": "reports/alunite-fixed-endpoint-v3",
        "records": summary["records"],
        "name_groups": summary["name_groups"],
        "QC_counts": qc,
        "R2": r2,
        "Na_450C_2.32_raw_scatter": scatter,
        "Na_450C_2.32_fit": {
            "coefficients": model["fit"]["coefficients"],
            "r2": model["fit"]["r2"],
            "loo_rmse": model["loo"]["rmse"],
        },
        "temperature_CR_depth": depth,
        "candidate_not_independently_validated": True,
        "independent_external_validation": False,
        "writeback_eligible": False,
    }


def style_axis(axis):
    axis.set_facecolor(SURFACE)
    axis.grid(axis="y", color=GRID, linewidth=0.8, zorder=0)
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
    axis.text(-0.12, 1.07, label, transform=axis.transAxes, fontsize=13, fontweight="bold", color=INK)


def make_figure(source, out):
    font_path = Path(r"C:\Windows\Fonts\NotoSansSC-VF.ttf")
    if font_path.exists():
        font_manager.fontManager.addfont(font_path)
        family = font_manager.FontProperties(fname=font_path).get_name()
    else:
        family = "sans-serif"
    plt.rcParams.update({
        "font.family": family,
        "axes.unicode_minus": False,
        "figure.facecolor": SURFACE,
        "savefig.facecolor": SURFACE,
        "font.size": 10,
    })
    fig = plt.figure(figsize=(16, 10), layout="constrained")
    fig.get_layout_engine().set(rect=(0.02, 0.065, 0.96, 0.90))
    grid = fig.add_gridspec(2, 3, height_ratios=(1, 1.05))
    axes = [fig.add_subplot(grid[0, index]) for index in range(3)] + [fig.add_subplot(grid[1, index]) for index in range(3)]
    for axis in axes:
        style_axis(axis)

    # A: QC counts, directly from the frozen per-record measurements.
    axis = axes[0]
    review_states = {"partial_raw_review", "edge_pinned_review"}
    qc_rows = []
    for band in BANDS:
        counts = source["QC_counts"][band]
        qc_rows.append({
            "ok": counts.get("ok", 0),
            "review": sum(value for state, value in counts.items() if state in review_states),
            "coverage": sum(value for state, value in counts.items() if state not in review_states and state != "ok"),
        })
    y = np.arange(len(BANDS))
    left = np.zeros(len(BANDS))
    for key, label in (("ok", "✓ 通过"), ("review", "⚠ 复核"), ("coverage", "× 缺覆盖")):
        values = np.array([row[key] for row in qc_rows])
        axis.barh(y, values, left=left, height=0.44, color=STATUS[key], label=label, zorder=2)
        for yi, value, start in zip(y, values, left):
            if value >= 3:
                axis.text(start + value / 2, yi, str(int(value)), ha="center", va="center", fontsize=9, color="#ffffff" if key != "review" else "#0b0b0b")
        left += values
    axis.set_yticks(y, [BAND_LABELS[band] for band in BANDS])
    axis.invert_yaxis()
    axis.set_xlim(0, 47)
    axis.set_xlabel("记录数")
    axis.set_title("固定端点 QC 覆盖（n=47）", loc="left", fontweight="bold")
    axis.legend(loc="lower center", bbox_to_anchor=(0.5, -0.36), ncol=3, frameon=False, fontsize=9)
    axis.grid(axis="x", color=GRID, linewidth=0.8)
    axis.grid(axis="y", visible=False)
    panel_label(axis, "A")

    # B: R2 comparison on a single 0-1 axis.
    axis = axes[1]
    x = np.arange(len(BANDS))
    width = 0.23
    for index, parameter in enumerate(PARAMETERS):
        color = (COLORS["blue"], COLORS["orange"], COLORS["aqua"])[index]
        values = np.array([source["R2"][band][parameter] for band in BANDS])
        bars = axis.bar(x + (index - 1) * width, values, width=width, color=color, label=PARAMETER_LABELS[parameter], zorder=2)
        if parameter == "raw_center_nm":
            for bar, value in zip(bars, values):
                axis.text(bar.get_x() + bar.get_width() / 2, value + 0.025, f"{value:.3f}", ha="center", va="bottom", fontsize=8, color=INK)
    axis.set_xticks(x, [BAND_LABELS[band] for band in BANDS])
    axis.set_ylim(0, 1.1)
    axis.set_ylabel("R²")
    axis.set_title("450C Na 制备标签候选关系", loc="left", fontweight="bold")
    axis.legend(loc="lower center", bbox_to_anchor=(0.5, -0.27), ncol=3, frameon=False, fontsize=9)
    panel_label(axis, "B")

    # C: four observed label points and the candidate fit for 2.32 um raw center.
    axis = axes[2]
    scatter = source["Na_450C_2.32_raw_scatter"]
    sx = np.array([row["raw_center_nm"] for row in scatter], dtype=float)
    sy = np.array([row["Na_label_fraction"] for row in scatter], dtype=float)
    slope, intercept = source["Na_450C_2.32_fit"]["coefficients"]
    line_x = np.linspace(sx.min() - 0.15, sx.max() + 0.15, 100)
    axis.plot(line_x, slope * line_x + intercept, color=COLORS["blue"], linewidth=2, zorder=2)
    axis.scatter(sx, sy, s=90, color=COLORS["blue"], edgecolor=SURFACE, linewidth=2, zorder=3)
    offsets = {"RES-2": (6, -14), "RES10": (6, 8), "RES12": (6, -15), "RES-3": (-2, 12)}
    for row, x_value, y_value in zip(scatter, sx, sy):
        axis.annotate(row["entry"], (x_value, y_value), xytext=offsets.get(row["entry"], (6, 8)), textcoords="offset points", fontsize=8, color=SECONDARY)
    axis.text(0.04, 0.96, f"R²={source['Na_450C_2.32_fit']['r2']:.4f}\nLOO-RMSE={source['Na_450C_2.32_fit']['loo_rmse']:.4f}", transform=axis.transAxes, va="top", fontsize=9, color=INK)
    axis.set_xlabel("raw 吸收波长（nm）")
    axis.set_ylabel("Na 制备标签（摩尔分数）")
    axis.set_title("2.32 µm raw 带位（n=4）", loc="left", fontweight="bold")
    panel_label(axis, "C")

    # D-F: qualified CR-depth trajectories, with Na/K separated.
    for axis, band, label in zip(axes[3:], BANDS, ("D", "E", "F")):
        for endmember, color, marker in (("Na", COLORS["blue"], "o"), ("K", COLORS["orange"], "s")):
            row = source["temperature_CR_depth"][band][endmember]
            axis.plot(
                row["temperature_labels_C"], row["values"],
                color=color, linewidth=2, marker=marker, markersize=8,
                markeredgecolor=SURFACE, markeredgewidth=2,
                label=endmember, zorder=3,
            )
        axis.set_xlim(140, 460)
        axis.set_ylim(0, 0.28)
        axis.set_xticks((150, 250, 300, 450))
        axis.set_xlabel("制备温度标签（°C）")
        axis.set_title(f"{BAND_LABELS[band]}：CR 深度", loc="left", fontweight="bold")
        axis.legend(frameon=False, loc="upper left", fontsize=9)
        panel_label(axis, label)
        if band == "alunite_1.77":
            k = source["temperature_CR_depth"][band]["K"]
            axis.annotate("K 非单调", (k["temperature_labels_C"][1], k["values"][1]), xytext=(12, 18), textcoords="offset points", fontsize=9, color=INK)
    axes[3].set_ylabel("CR 深度")

    fig.suptitle("明矾石固定端点全库分析", fontsize=22, fontweight="bold", color=INK)
    fig.text(0.5, 0.955, "47 条 USGS 记录 · 30 个名称组 · 精确端点线性连续统", ha="center", fontsize=12, color=SECONDARY)
    fig.text(0.5, 0.015, "候选关系而非独立定标：制备标签 ≠ 实测成分；温度标签 ≠ 独立温度真值。raw 缺失轨迹未插补；独立外部验证=false，写回=false。", ha="center", fontsize=10, color=SECONDARY)
    fig.savefig(out / "alunite_fixed_endpoint_summary.png", dpi=200, bbox_inches="tight")
    fig.savefig(out / "alunite_fixed_endpoint_summary.pdf", bbox_inches="tight")
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, default=ROOT / "reports" / "alunite-fixed-endpoint-v3")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    inputs = load_inputs(args.report.resolve())
    source = build_source_data(*inputs)
    (out / "source_data.json").write_text(json.dumps(source, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    make_figure(source, out)
    print(json.dumps({"out": str(out), "records": source["records"], "QC_counts": source["QC_counts"], "R2": source["R2"], "independent_external_validation": False}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
