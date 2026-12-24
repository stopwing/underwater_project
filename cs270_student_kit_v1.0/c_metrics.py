"""UCIQE (Yang & Sowmya, TIP 2015, Eq. 14). See docs/protocol.md for units."""

import numpy as np

PROFILE = "D65-Lab100-P01P99-boundedS-v1"
# IEC sRGB primaries, D65. Normalizing by each row sum maps white to [1,1,1].
_XYZ = np.array([[0.4124564, 0.3575761, 0.1804375],
                 [0.2126729, 0.7151522, 0.0721750],
                 [0.0193339, 0.1191920, 0.9503041]])
_TO_RELATIVE_XYZ = (_XYZ / _XYZ.sum(axis=1, keepdims=True)).T


def srgb_to_lab(rgb):
    """Unit sRGB (..., 3) -> CIE L*, a*, b* in conventional signed Lab units."""
    v = np.asarray(rgb, dtype=np.float64)
    if (v.ndim < 1 or v.shape[-1] != 3 or not v.size or
            not np.isfinite(v).all() or v.min() < 0 or v.max() > 1):
        raise ValueError("Expected finite sRGB triples in [0,1]")
    linear = np.where(v <= 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4)
    rel = linear @ _TO_RELATIVE_XYZ
    d = 6 / 29
    f = np.where(rel > d**3, np.cbrt(rel), rel / (3 * d**2) + 4 / 29)
    x, y, z = np.moveaxis(f, -1, 0)
    return np.stack((116 * y - 16, 500 * (x - y), 200 * (y - z)), axis=-1)


def measure(rgb8, mask):
    """Score valid pixels of one decoded 8-bit image. Each image counts once."""
    if (rgb8.dtype != np.uint8 or rgb8.ndim != 3 or rgb8.shape[2] != 3 or
            mask.shape != rgb8.shape[:2] or mask.dtype != np.bool_ or not mask.any()):
        raise ValueError("Expected uint8 HxWx3 and a nonempty boolean HxW mask")
    pixels = rgb8[mask]
    # Limit temporary RGB/XYZ arrays for high-resolution images.
    light, chroma = np.empty((2, len(pixels)), dtype=np.float64)
    for i in range(0, len(pixels), 128000):
        part = slice(i, i + 128000)
        lstar, a, b = srgb_to_lab(pixels[part] / 255.0).T
        light[part] = lstar / 100
        chroma[part] = np.hypot(a, b) / 100
    norm = np.hypot(chroma, light)
    sat = np.divide(chroma, norm, out=np.zeros_like(norm), where=norm > 1e-12)
    low, high = np.percentile(light, [1, 99], method="linear")
    spread, contrast, saturation = chroma.std(ddof=0), high - low, sat.mean()
    return dict(uciqe=float(0.4680 * spread + 0.2745 * contrast + 0.2576 * saturation),
                chroma_std=float(spread), lightness_span=float(contrast),
                mean_saturation=float(saturation), mean_lightness=float(light.mean()),
                rms_contrast=float(light.std()), high_L_pct=float(100 * (light >= 0.98).mean()),
                low_L_pct=float(100 * (light <= 0.02).mean()))
