"""CS270 Project 5. Paired, full-resolution evaluation on the Part A mask."""

import csv
import json
from time import perf_counter

import numpy as np
from PIL import Image

from c_baselines import dark_channel
from c_metrics import PROFILE, measure
from c_plots import comparison, overview
from cs270_io import save_image

COURSE = {f"img{i}" for i in range(1, 9)}
DCP = dict(patch=15, omega=0.95, floor=0.1, fraction=0.001)


def rgb8(rgb, mask):
    """Validate before converting, using the same half-up rounding as save_image."""
    if (rgb.shape != (*mask.shape, 3) or rgb.dtype.kind != "f"
            or not np.isfinite(rgb).all() or rgb.min() < 0 or rgb.max() > 1):
        raise ValueError("Expected finite H x W x 3 unit-range float RGB matching Part A")
    pixels = np.clip(255.0 * rgb + 0.5, 0, 255).astype(np.uint8)
    pixels[~mask] = 0
    return pixels


def evaluate_image(path, relative, result, root, variants=None):
    """Supply optional additional methods as {name: unit RGB} on this same grid."""
    mask = result.valid_mask
    if mask.ndim != 2 or mask.dtype != np.bool_ or not mask.any():
        raise ValueError(f"Empty or invalid mask for {path.name}")
    # Part A decodes in stored order, including for photos with EXIF orientation.
    with Image.open(path) as source:
        rgb = np.asarray(source.convert("RGB"), dtype=np.float64) / 255
    if rgb.shape[:2] != mask.shape:
        raise ValueError(f"Input/mask mismatch for {path.name}")
    start = perf_counter()
    coarse = dark_channel(rgb, mask, **DCP)
    dcp_time = perf_counter() - start
    outputs = {"original": rgb, "wb": result.candidate_1,
               "denoised": result.denoised, "clahe": result.candidate_2,
               "dcp_coarse": coarse}
    for name, value in (variants or {}).items():
        if not name.isidentifier() or name in outputs:
            raise ValueError(f"Invalid or duplicate output name {name}")
        outputs[name] = value

    key = relative.as_posix()
    group = "course" if relative.name.casefold() in COURSE else "extra"
    folder = root / "images" / relative
    folder.mkdir(parents=True, exist_ok=True)
    rows, frames = [], {}
    valid_count = int(mask.sum())
    for name, image in outputs.items():
        pixels = rgb8(image, mask)
        frames[name] = pixels
        if name not in {"original", "wb", "clahe"}:
            save_image(folder / (name + ".png"), pixels)
        stats = measure(pixels, mask)
        if name == "original":
            reference = stats["uciqe"]
        rows.append(dict(image=key, group=group, method=name, valid_pixels=valid_count,
                         valid_pct=100 * valid_count / mask.size, **stats,
                         delta_uciqe=stats["uciqe"] - reference))
    comparison(folder / "comparison.png", key, frames, rows)
    # A records a single call including decoding. Do not charge it to each branch.
    timing = dict(image=key, a_with_decode_ms=1000 * result.parameters["elapsed_seconds"],
                  dcp_compute_ms=1000 * dcp_time)
    return rows, timing


def summarize(rows):
    """Average paired results over images with no pixel-count weighting."""
    methods = list(dict.fromkeys(row["method"] for row in rows))
    pairs = {(r["image"], r["method"]) for r in rows}
    if not rows or len(pairs) != len(rows) or len(rows) != len(methods) * len({r["image"] for r in rows}):
        raise ValueError("Need exactly one result per image and method")
    fields = ("uciqe", "delta_uciqe", "chroma_std", "lightness_span", "mean_saturation",
              "mean_lightness", "rms_contrast", "high_L_pct", "low_L_pct")
    summary = []
    for group in ("all", "course", "extra"):
        for method in methods:
            items = [r for r in rows if r["method"] == method and group in ("all", r["group"])]
            if not items:
                continue
            delta = np.array([r["delta_uciqe"] for r in items])
            means = {field: float(np.mean([r[field] for r in items])) for field in fields}
            summary.append(dict(group=group, method=method, n=len(items), **means,
                                up=int((delta > 1e-12).sum()), down=int((delta < -1e-12).sum()),
                                tied=int((np.abs(delta) <= 1e-12).sum())))
    return summary


def write_tables(root, rows, timings):
    summary = summarize(rows)
    for filename, table in (("per_image", rows), ("summary", summary), ("timing", timings)):
        with (root / (filename + ".csv")).open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(table[0]))
            writer.writeheader()
            writer.writerows(table)
    info = dict(profile=PROFILE, mask="Part A valid_mask", depth="8-bit sRGB, half up",
                images=len(timings), course=sum(r["image"].split("/")[-1].casefold() in COURSE
                                                for r in timings),
                methods=[r["method"] for r in summary if r["group"] == "all"],
                dcp_coarse=DCP, repeats=1)
    (root / "protocol.json").write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
    overview(root / "overview.png", rows)
