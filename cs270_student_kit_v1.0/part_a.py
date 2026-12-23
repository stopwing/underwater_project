"""Generate the two RGB candidates for CS270 Project 5, Part A."""

from __future__ import annotations

import argparse
import json
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter

import numpy as np
from PIL import Image

from cs270_io import save_image


WB_GAIN_LIMITS = (0.65, 1.35)
MAX_BLACK_BORDER_FRACTION = 0.15
BILATERAL_RADIUS = 2
SPATIAL_SIGMA = 1.5
RANGE_SIGMA = 0.05
TILE_COUNT = 8
HISTOGRAM_BINS = 256
CLIP_FACTOR = 2


@dataclass
class PartAResult:
    candidate_1: np.ndarray
    candidate_2: np.ndarray
    denoised: np.ndarray
    valid_mask: np.ndarray
    parameters: dict


def generate_candidates(
    image: str | Path | np.ndarray,
    *,
    remove_black_border: bool | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Return white-balanced and contrast-enhanced RGB arrays in [0, 1].

    Pass a file path or a grayscale, RGB, or RGBA array. Array inputs use
    unsigned image samples or floating-point values in [0, 1].
    """
    result = process_image(image, remove_black_border=remove_black_border)
    return result.candidate_1, result.candidate_2


def process_image(
    image: str | Path | np.ndarray,
    *,
    remove_black_border: bool | None = None,
) -> PartAResult:
    """Return the two candidates, the denoised preview, the mask, and parameters."""
    start = perf_counter()
    if isinstance(image, np.ndarray):
        raw = image
        source_name = None
    else:
        source = Path(image)
        source_name = source.name
        raw = _read_image(source)

    rgb, valid, has_alpha = _normalize_image(raw)
    border_pixels = _remove_black_border(rgb, valid, has_alpha, remove_black_border)
    valid_count = int(np.count_nonzero(valid))
    if valid_count == 0:
        raise ValueError("The image has no valid pixels after masking.")

    candidate_1, wb_parameters = _white_balance(rgb, valid)
    hue, saturation, intensity = _rgb_to_hsi(candidate_1)
    denoised_intensity = _bilateral(intensity, valid)
    enhanced_intensity = _clahe(denoised_intensity, valid)

    unit_rgb = _hsi_rgb_coefficients(hue, saturation)
    peak_channel = candidate_1.max(axis=-1)
    maximum_intensity = np.divide(
        intensity, peak_channel, out=np.ones_like(intensity), where=peak_channel > 0
    )
    denoised, denoised_limited = _restore_rgb(
        unit_rgb, denoised_intensity, maximum_intensity, valid
    )
    candidate_2, enhanced_limited = _restore_rgb(
        unit_rgb, enhanced_intensity, maximum_intensity, valid
    )

    height, width = valid.shape
    parameters = {
        "source_name": source_name,
        "width": width,
        "height": height,
        "valid_pixels": valid_count,
        "mask": {
            "alpha_gt_zero": has_alpha,
            "black_border_mode": "auto" if remove_black_border is None else "on" if remove_black_border else "off",
            "remove_black_border": border_pixels > 0,
            "black_border_pixels": border_pixels,
        },
        "white_balance": wb_parameters,
        "bilateral": {
            "window_size": 2 * BILATERAL_RADIUS + 1,
            "spatial_sigma_pixels": SPATIAL_SIGMA,
            "range_sigma": RANGE_SIGMA,
            "boundary": "reflect without repeating endpoints",
        },
        "clahe": {
            "tile_rows": min(TILE_COUNT, height),
            "tile_columns": min(TILE_COUNT, width),
            "histogram_bins": HISTOGRAM_BINS,
            "clip_factor": CLIP_FACTOR,
        },
        "gamut_limited_fraction": {"denoised": denoised_limited, "candidate_2": enhanced_limited},
        "elapsed_seconds": perf_counter() - start,
    }
    return PartAResult(candidate_1, candidate_2, denoised, valid, parameters)


def _read_image(path: Path) -> np.ndarray:
    # Decode in stored pixel order so the color channels and alpha stay aligned.
    with Image.open(path) as source:
        if "transparency" in source.info and source.mode not in {"LA", "RGBA"}:
            return np.asarray(source.convert("RGBA"))
        raw_modes = {"1", "L", "LA", "I", "F", "RGB", "RGBA"}
        if source.mode in raw_modes or source.mode.startswith("I;16"):
            return np.asarray(source)
        return np.asarray(source.convert("RGB"))


def _normalize_image(raw: np.ndarray) -> tuple[np.ndarray, np.ndarray, bool]:
    if raw.ndim == 2:
        raw = raw[..., None]
    if raw.ndim != 3 or raw.shape[2] not in {1, 2, 3, 4} or raw.size == 0:
        raise ValueError("Expected a non-empty grayscale, LA, RGB, or RGBA image.")

    if raw.dtype.kind in "ui":
        values = raw.astype(np.float64) / np.iinfo(raw.dtype).max
    elif raw.dtype.kind in "bf":
        values = raw.astype(np.float64, copy=False)
    else:
        raise ValueError("Expected integer, boolean, or floating-point image samples.")
    if not np.all(np.isfinite(values)) or values.min() < 0 or values.max() > 1:
        raise ValueError("Image samples must be nonnegative and floats must be in [0, 1].")

    channels = values.shape[2]
    has_alpha = channels in {2, 4}
    valid = values[..., -1] > 0 if has_alpha else np.ones(values.shape[:2], dtype=bool)
    rgb = np.repeat(values[..., :1], 3, axis=-1) if channels <= 2 else values[..., :3]
    return rgb, valid, has_alpha


def _boundary_connected(black: np.ndarray) -> np.ndarray:
    """Find four-connected black pixels reachable from the image boundary."""
    height, width = black.shape
    visited = np.zeros_like(black)
    visited[[0, -1], :] = black[[0, -1], :]
    visited[:, [0, -1]] = black[:, [0, -1]]
    pending = deque(zip(*np.nonzero(visited)))
    while pending:
        row, col = pending.popleft()
        for neighbor_row, neighbor_col in ((row - 1, col), (row + 1, col),
                                           (row, col - 1), (row, col + 1)):
            if (0 <= neighbor_row < height and 0 <= neighbor_col < width
                    and black[neighbor_row, neighbor_col] and not visited[neighbor_row, neighbor_col]):
                visited[neighbor_row, neighbor_col] = True
                pending.append((neighbor_row, neighbor_col))
    return visited


def _remove_black_border(
    rgb: np.ndarray, valid: np.ndarray, has_alpha: bool, override: bool | None
) -> int:
    if override is False or (override is None and has_alpha):
        return 0
    black = valid & np.all(rgb == 0, axis=-1)
    if override is None and not all(
        edge.all() for edge in (black[0], black[-1], black[:, 0], black[:, -1])
    ):
        return 0
    border = _boundary_connected(black)
    count = int(np.count_nonzero(border))
    if override is None and count / valid.size > MAX_BLACK_BORDER_FRACTION:
        return 0
    valid[border] = False
    return count


def _white_balance(rgb: np.ndarray, valid: np.ndarray) -> tuple[np.ndarray, dict]:
    # Gray-world reference and gains from Lecture 08, p. 32, with symmetric gain clipping.
    channel_means = rgb[valid].mean(axis=0)
    reference = float(channel_means @ np.array([0.299, 0.587, 0.114]))
    raw_gains = np.ones(3)
    gains = np.ones(3)
    if reference > 0:
        raw_gains = reference / np.maximum(channel_means, 1e-6)
        gains = np.clip(raw_gains, *WB_GAIN_LIMITS)
    adjusted = rgb * gains
    clipped = np.any(adjusted > 1.0, axis=-1)
    candidate = np.clip(adjusted, 0.0, 1.0)
    candidate[~valid] = 0.0
    parameters = {
        "gain_limits": list(WB_GAIN_LIMITS),
        "rgb_means": channel_means.tolist(),
        "reference_intensity": reference,
        "raw_rgb_gains": raw_gains.tolist(),
        "rgb_gains": gains.tolist(),
        "clipped_fraction": float(clipped[valid].mean()),
    }
    return candidate, parameters


def _rgb_to_hsi(rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    # Lecture 08, p. 25. atan2 gives the same hue using the two chromatic axes.
    red, green, blue = np.moveaxis(rgb, -1, 0)
    intensity = rgb.mean(axis=-1)
    minimum_ratio = np.divide(
        rgb.min(axis=-1), intensity, out=np.ones_like(intensity), where=intensity > 0
    )
    saturation = np.clip(1.0 - minimum_ratio, 0.0, 1.0)
    hue = np.mod(np.arctan2(np.sqrt(3.0) * (green - blue), (red - green) + (red - blue)), 2 * np.pi)
    return hue, saturation, intensity


def _bilateral(intensity: np.ndarray, valid: np.ndarray) -> np.ndarray:
    # Spatial bilateral filter from Ancuti et al. (2012), Eq. (2).
    radius = BILATERAL_RADIUS
    height, width = intensity.shape
    padded = np.pad(intensity, radius, mode="reflect")
    padded_valid = np.pad(valid, radius, mode="reflect")
    weighted_sum = np.zeros_like(intensity)
    weight_sum = np.zeros_like(intensity)
    for row_offset in range(-radius, radius + 1):
        row = row_offset + radius
        for col_offset in range(-radius, radius + 1):
            col = col_offset + radius
            neighbor = padded[row:row + height, col:col + width]
            neighbor_valid = padded_valid[row:row + height, col:col + width]
            distance_squared = row_offset**2 + col_offset**2
            spatial_weight = np.exp(-distance_squared / (2 * SPATIAL_SIGMA**2))
            range_weight = np.exp(-(neighbor - intensity)**2 / (2 * RANGE_SIGMA**2))
            weights = spatial_weight * range_weight * neighbor_valid
            weighted_sum += weights * neighbor
            weight_sum += weights
    result = np.divide(weighted_sum, weight_sum, out=np.zeros_like(intensity), where=valid)
    return np.clip(result, 0.0, 1.0)


def _clip_histogram(histogram: np.ndarray, limit: int) -> np.ndarray:
    clipped = np.minimum(histogram, limit).astype(np.float64)
    excess = float(histogram.sum() - clipped.sum())
    # Share the excess equally among bins with remaining capacity.
    while excess > 1e-10:
        capacity = limit - clipped
        share = excess / np.count_nonzero(capacity > 0)
        added = np.minimum(share, capacity)
        clipped += added
        excess -= added.sum()
    return clipped


def _tile_neighbors(edges: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    centers = (edges[:-1] + edges[1:] - 1) / 2.0
    coordinates = np.arange(edges[-1])
    insertion = np.searchsorted(centers, coordinates, side="right")
    lower = np.clip(insertion - 1, 0, centers.size - 1)
    upper = np.clip(insertion, 0, centers.size - 1)
    distances = centers[upper] - centers[lower]
    fraction = np.divide(
        coordinates - centers[lower], distances, out=np.zeros_like(distances), where=distances > 0
    )
    return lower, upper, fraction


def _clahe(intensity: np.ndarray, valid: np.ndarray) -> np.ndarray:
    # Local CDF and clipping from Lecture 03, pp. 27–31 and 67–73.
    # See Part A workflow, section 4, for the tile and interpolation choices.
    height, width = intensity.shape
    tile_rows, tile_cols = min(TILE_COUNT, height), min(TILE_COUNT, width)
    row_edges = np.arange(tile_rows + 1) * height // tile_rows
    col_edges = np.arange(tile_cols + 1) * width // tile_cols
    bins = np.floor((HISTOGRAM_BINS - 1) * intensity + 0.5).astype(np.intp)
    tables = np.zeros((tile_rows, tile_cols, HISTOGRAM_BINS))
    has_pixels = np.zeros((tile_rows, tile_cols), dtype=bool)
    equalizes = np.zeros_like(has_pixels)

    for row in range(tile_rows):
        row_slice = slice(row_edges[row], row_edges[row + 1])
        for col in range(tile_cols):
            col_slice = slice(col_edges[col], col_edges[col + 1])
            tile = (row_slice, col_slice)
            samples = bins[tile][valid[tile]]
            has_pixels[row, col] = samples.size > 0
            histogram = np.bincount(samples, minlength=HISTOGRAM_BINS)
            if np.count_nonzero(histogram) > 1:
                equalizes[row, col] = True
                limit = max(1, (CLIP_FACTOR * samples.size + HISTOGRAM_BINS - 1) // HISTOGRAM_BINS)
                tables[row, col] = np.cumsum(_clip_histogram(histogram, limit)) / samples.size

    top, bottom, row_fraction = _tile_neighbors(row_edges)
    left, right, col_fraction = _tile_neighbors(col_edges)
    mapped_sum = np.zeros_like(intensity)
    weight_sum = np.zeros_like(intensity)
    for rows, row_weights in ((top, 1 - row_fraction), (bottom, row_fraction)):
        for cols, col_weights in ((left, 1 - col_fraction), (right, col_fraction)):
            indices = (rows[:, None], cols[None, :])
            weights = row_weights[:, None] * col_weights[None, :] * has_pixels[indices]
            mapped = np.where(equalizes[indices], tables[(*indices, bins)], intensity)
            mapped_sum += weights * mapped
            weight_sum += weights

    enhanced = np.divide(mapped_sum, weight_sum, out=intensity.copy(), where=weight_sum > 0)
    enhanced[~valid] = 0.0
    return np.clip(enhanced, 0.0, 1.0)


def _hsi_rgb_coefficients(hue: np.ndarray, saturation: np.ndarray) -> np.ndarray:
    # Lecture 08, p. 26. At fixed H and S the three channels are linear in I.
    sector_width = 2 * np.pi / 3
    sector = np.minimum(np.floor(hue / sector_width).astype(np.intp), 2)
    local_hue = hue - sector * sector_width
    first = 1 + saturation * np.cos(local_hue) / np.cos(np.pi / 3 - local_hue)
    third = 1 - saturation
    second = 3 - first - third
    coefficients = np.stack((first, second, third), axis=-1)
    channels = (np.arange(3) - sector[..., None]) % 3
    return np.take_along_axis(coefficients, channels, axis=-1)


def _restore_rgb(
    unit_rgb: np.ndarray, target: np.ndarray, maximum: np.ndarray, valid: np.ndarray
) -> tuple[np.ndarray, float]:
    # Limit intensity before conversion to preserve the channel ratios.
    used = np.minimum(target, maximum)
    rgb = np.clip(used[..., None] * unit_rgb, 0.0, 1.0)
    rgb[~valid] = 0.0
    limited_fraction = float((target[valid] > maximum[valid] + 1e-12).mean())
    return rgb, limited_fraction


def save_result(output_dir: Path, result: PartAResult) -> None:
    """Save the two candidates, valid mask, and parameter log from one run."""
    output_dir.mkdir(parents=True, exist_ok=True)
    save_image(output_dir / "candidate_1_wb.png", result.candidate_1)
    save_image(output_dir / "candidate_2_clahe.png", result.candidate_2)
    save_image(output_dir / "valid_mask.png", result.valid_mask.astype(np.uint8) * 255)
    (output_dir / "params.json").write_text(
        json.dumps(result.parameters, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def main() -> None:
    """Run Part A on a single original and save the inspection outputs."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path, help="Path to an original image")
    parser.add_argument("output_dir", type=Path, help="Directory for the images and parameters")
    parser.add_argument(
        "--black-border", action=argparse.BooleanOptionalAction, default=None,
        help="Override automatic black-border detection",
    )
    args = parser.parse_args()
    result = process_image(args.image, remove_black_border=args.black_border)
    save_result(args.output_dir, result)
    print(f"Saved both candidates in {args.output_dir}")


if __name__ == "__main__":
    main()
