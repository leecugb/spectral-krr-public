#!/usr/bin/env python3
"""Render official GDS82 raw spectra and fixed-endpoint CR windows."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
import matplotlib.pyplot as plt
from matplotlib import font_manager

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "skills" / "spectral-features"))
import analyze as A
import spectral_skill_integration as S
import alunite_fixed_endpoint_analysis as AF

BANDS = ("OH_1.47", "alunite_1.77", "alunite_2.32")
BAND_LABELS = {"OH_1.47": "1.47 µm", "alunite_1.77": "1.77 µm", "alunite_2.32": "2.32 µm"}
COLORS = {"BECK-b": "#257de0", "NIC4-bc": "#f47230", "NIC4-b": "#00b894"}
INK = "#191919"
SECONDARY = "#666666"
GRID = "#e7e7e7"
SURFACE = "#ffffff"


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def fixed_cr(record, lib, band):
    """Return the exact fixed-endpoint CR arrays, retaining AF's QC result."""
    left, right = AF.INTERVALS[band]
    spectrum = lib.load(record)
    x, y = A.clean(list(spectrum.wavelength), list(spectrum.reflectance))
    measurement = AF.interval_measurement(record, lib, band)
    if not x or x[0] > left or x[-1] < right:
        return {"measurement": measurement, "x_um": [], "CR": []}
    inside = [(a, b) for a, b in zip(x, y) if left < a < right]
    if len(inside) < 3:
        return {"measurement": measurement, "x_um": [], "CR": []}
    x_full = [left] + [point[0] for point in inside] + [right]
    y_full = [float(np.interp(left, x, y))] + [point[1] for point in inside] + [float(np.interp(right, x, y))]
    if y_full[0] <= 0 or y_full[-1] <= 0:
        return {"measurement": measurement, "x_um": [], "CR": []}
    continuum = [y_full[0] + (y_full[-1] - y_full[0]) * (value - left) / (right - left) for value in x_full]
    crs = [value / continuum[index] for index, value in enumerate(y_full)]
    return {
        "measurement": measurement,
        "x_um": x_full,
        "CR": crs,
        "continuum": continuum,
        "raw_reflectance": y_full,
    }


def load_source(root):
    adapter = S.LibraryAdapter("usgs", root)
    lib = adapter.lib
    records = [record for record in lib.records if record.sample_id == "GDS82"]
    expected = {("BECK", "b"), ("NIC4", "bc"), ("NIC4", "b")}
    if {(record.sensor, record.quality) for record in records} != expected or len(records) != 3:
        raise ValueError("GDS82 must resolve to exactly BECK-b, NIC4-bc and NIC4-b")
    records.sort(key=lambda record: {"BECK": 0, "NIC4": 1}[record.sensor] if record.sensor == "BECK" else (2 if record.quality == "bc" else 1))
    output = []
    for record in records:
        spectrum = lib.load(record)
        x, y = A.clean(list(spectrum.wavelength), list(spectrum.reflectance))
        shown = [(a, b) for a, b in zip(x, y) if 0.35 <= a <= 2.5]
        branch = f"{record.sensor}-{record.quality}"
        output.append({
            "name": record.name,
            "sample_id": record.sample_id,
            "branch": branch,
            "sensor": record.sensor,
            "quality": record.quality,
            "mtype": record.mtype,
            "file": record.location.name,
            "record_sha256": sha256(record.location),
            "display_range_um": [0.35, 2.5],
            "actual_range_um": [x[0], x[-1]],
            "raw_x_um": [a for a, b in shown],
            "raw_reflectance": [b for a, b in shown],
            "fixed_windows": {band: fixed_cr(record, lib, band) for band in BANDS},
        })
    return output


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


def make_figure(records, out):
    font_path = Path(r"C:\Windows\Fonts\NotoSansSC-VF.ttf")
    if font_path.exists():
        font_manager.fontManager.addfont(font_path)
        family = font_manager.FontProperties(fname=font_path).get_name()
    else:
        family = "sans-serif"
    plt.rcParams.update({"font.family": family, "axes.unicode_minus": False, "figure.facecolor": SURFACE, "savefig.facecolor": SURFACE, "font.size": 10})
    fig, axes = plt.subplots(2, 3, figsize=(16, 9), height_ratios=(1.2, 1), layout="constrained")
    fig.get_layout_engine().set(rect=(0.02, 0.065, 0.96, 0.88))
    for axis in axes.ravel():
        style_axis(axis)

    # Raw spectra remain in separate AREF/RREF panels.
    for index, row in enumerate(records):
        axis = axes[0, index]
        x = row["raw_x_um"]
        y = row["raw_reflectance"]
        color = COLORS[row["branch"]]
        axis.plot(x, y, color=color, linewidth=2)
        axis.set_xlim(0.35, 2.5)
        axis.set_title(f"{row['branch']} · {row['mtype']}", loc="left", fontweight="bold")
        axis.set_xlabel("波长（µm）")
        axis.set_ylabel("原始反射率" if index == 0 else "")
        axis.text(-0.12, 1.06, chr(ord("A") + index), transform=axis.transAxes, fontsize=13, fontweight="bold", color=INK)
        for band in BANDS:
            measurement = row["fixed_windows"][band]["measurement"]
            center = measurement.get("raw_center_nm")
            if center is None:
                continue
            center_um = center / 1000.0
            raw_x = row["fixed_windows"][band]["x_um"]
            raw_y = row["fixed_windows"][band].get("raw_reflectance") or []
            if raw_x and raw_y:
                y_value = float(np.interp(measurement["raw_discrete_nm"] / 1000.0, raw_x, raw_y))
                axis.scatter(measurement["raw_discrete_nm"] / 1000.0, y_value, s=75, color=color, edgecolor=SURFACE, linewidth=2, zorder=4)
                axis.annotate(BAND_LABELS[band], (center_um, y_value), xytext=(0, 14), textcoords="offset points", ha="center", fontsize=8, color=SECONDARY)

    # Fixed-endpoint CR curves are unitless and retain record identities.
    for index, band in enumerate(BANDS):
        axis = axes[1, index]
        for row in records:
            window = row["fixed_windows"][band]
            if not window["x_um"]:
                continue
            axis.plot(window["x_um"], window["CR"], color=COLORS[row["branch"]], linewidth=2, label=row["branch"])
            center = window["measurement"].get("CR_center_nm")
            if center is not None:
                axis.scatter(center / 1000.0, float(np.interp(center / 1000.0, window["x_um"], window["CR"])), s=70, color=COLORS[row["branch"]], edgecolor=SURFACE, linewidth=2, zorder=4)
        left, right = AF.INTERVALS[band]
        axis.set_xlim(left, right)
        values = [value for row in records for value in row["fixed_windows"][band]["CR"]]
        minimum = min(values) if values else 0.35
        axis.set_ylim(max(0.0, minimum - 0.04), 1.03)
        axis.set_title(f"{BAND_LABELS[band]} 固定端点 CR", loc="left", fontweight="bold")
        axis.set_xlabel("波长（µm）")
        axis.set_ylabel("CR（无量纲）" if index == 0 else "")
        axis.text(-0.12, 1.06, chr(ord("D") + index), transform=axis.transAxes, fontsize=13, fontweight="bold", color=INK)
        axis.axhline(1.0, color=SECONDARY, linewidth=1.0)

    handles = [plt.Line2D([0], [0], color=COLORS[branch], linewidth=2, marker="o", label=branch) for branch in ("BECK-b", "NIC4-bc", "NIC4-b")]
    fig.legend(handles=handles, frameon=False, loc="lower center", bbox_to_anchor=(0.5, 0.035), ncol=3)
    fig.suptitle("GDS82（Na=0.82，原子吸收）官方光谱", fontsize=21, fontweight="bold", color=INK)
    fig.text(0.5, 0.945, "3 条记录分轨 · raw 原始反射率 · 1.47/1.77/2.32 µm 固定端点 CR", ha="center", fontsize=12, color=SECONDARY)
    fig.text(0.5, 0.012, "NIC4 为 RREF，BECK 为 AREF，反射率水平不直接比较；raw 带位与 CR 深度不混用；候选分析，不修改主库。", ha="center", fontsize=10, color=SECONDARY)
    fig.savefig(out / "GDS82_spectrum.png", dpi=200, bbox_inches="tight")
    fig.savefig(out / "GDS82_spectrum.pdf", bbox_inches="tight")
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--usgs-root", type=Path, default=ROOT / "usgs_splib07")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    records = load_source(args.usgs_root.resolve())
    (out / "source_data.json").write_text(json.dumps(S.jsonable({"records": records, "independent_external_validation": False, "writeback_eligible": False}), ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8", newline="\n")
    make_figure(records, out)
    print(json.dumps({"out": str(out), "records": [row["file"] for row in records], "independent_external_validation": False}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
