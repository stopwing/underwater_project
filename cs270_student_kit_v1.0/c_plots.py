"""Diagnostic figures only. No resampling or cropping of evaluation inputs."""

import matplotlib
import numpy as np

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle

NAMES = {"original": "Original", "wb": "White balance", "denoised": "After denoising",
         "clahe": "After CLAHE", "dcp_coarse": "Coarse DCP", "direct": "Direct blend",
         "full": "Pyramid fusion", "no_color": "Without WB"}
INK = "#132e43"
TEAL = "#00796e"
ORANGE = "#b94823"


def comparison(path, key, frames, rows):
    h, w = frames["original"].shape[:2]
    ch, cw = max(1, h // 3), max(1, w // 3)
    y, x = (h - ch) // 2, (w - cw) // 2
    n = len(frames)
    fig, axes = plt.subplots(2, n, figsize=(3.2*n, 1.35 + 6.3*h/w), squeeze=False)
    fig.subplots_adjust(left=0.012, right=0.988, top=0.845, bottom=0.102, wspace=0.035, hspace=0.055)
    fig.text(0.013, 0.951, key, fontsize=15, weight="bold", color=INK)
    fig.text(0.987, 0.951, "Full frame above   /   Matched center crop below",
             ha="right", color=TEAL, fontsize=11)
    for j, row in enumerate(rows):
        method = row["method"]
        frame = frames[method]
        top, bottom = axes[:, j]
        top.set_title(NAMES.get(method, method), color=INK, fontsize=12, weight="bold")
        top.imshow(frame, interpolation="nearest")
        top.add_patch(Rectangle((x-0.5, y-0.5), cw, ch, fill=False, edgecolor="#ffcf65", lw=1))
        bottom.imshow(frame[y:y+ch, x:x+cw], interpolation="nearest")
        for ax in (top, bottom):
            ax.set_axis_off()
        bottom.text(0.5, -0.14, f"Q {row['uciqe']:.3f}    |    Mean L* {100*row['mean_lightness']:.1f}",
                    ha="center", color=INK, transform=bottom.transAxes, fontsize=10)
    fig.savefig(path, dpi=115, bbox_inches="tight", pad_inches=0.16)
    plt.close(fig)


def overview(path, rows):
    """Keep the original as the explicit reference on every row."""
    keys = sorted({r["image"] for r in rows}, key=lambda k: (k.startswith("extra"), k))
    methods = [key for key in dict.fromkeys(r["method"] for r in rows) if key != "original"]
    data = {(r["image"], r["method"]): r["delta_uciqe"] for r in rows}
    fig, ax = plt.subplots(figsize=(4.25 + 2.2*len(methods), 2.15 + 0.46*len(keys)))
    fig.subplots_adjust(top=0.775, left=0.222, right=0.985, bottom=0.11)
    limit = max(0.01, max(abs(v) for v in data.values()))
    for i, key in enumerate(keys):
        if i % 2 == 0:
            ax.axhspan(i-0.5, i+0.5, color="#eff5f7", zorder=0)
        for j, method in enumerate(methods):
            value = data[key, method]
            color = TEAL if value >= 0 else ORANGE
            x = j + 0.35*value/limit
            ax.plot([j, x], [i, i], color=color, lw=3, solid_capstyle="round")
            ax.plot(x, i, "o", color=color, markersize=5)
            ax.text(j + (-0.06 if value >= 0 else 0.06), i, f"{value:+.4f}", va="center",
                    ha="right" if value >= 0 else "left", fontsize=10, color=INK)
    for j in range(len(methods)):
        ax.axvline(j, color="#92abb3", lw=0.8, zorder=1)
    ax.set(xlim=(-0.5, len(methods)-0.5), ylim=(len(keys)-0.5, -0.5))
    ax.set_yticks(range(len(keys)), keys, color=INK, fontsize=10)
    ax.set_xticks(range(len(methods)), [NAMES.get(k, k) for k in methods],
                  color=INK, fontsize=11, weight="bold")
    ax.xaxis.tick_top()
    ax.tick_params(length=0, pad=9)
    for spine in ax.spines.values():
        spine.set_visible(False)
    fig.text(0.025, 0.928, "Change in UCIQE relative to each original", color=INK,
             fontsize=19, weight="bold")
    fig.text(0.025, 0.87, f"{len(keys)} images   /   Same valid pixels per scene   /   "
             "All columns use the same scale", fontsize=11, color=INK)
    fig.text(0.025, 0.04, "Higher score", color=TEAL, weight="bold")
    fig.text(0.158, 0.04, "Lower score", color=ORANGE, weight="bold")
    fig.text(0.30, 0.04, "Check color casts, shadows and artifacts in the paired crops.", color=INK)
    fig.savefig(path, dpi=125)
    plt.close(fig)
