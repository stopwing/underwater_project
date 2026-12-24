"""Independent controls, derived from the papers. No external vision operators."""

import numpy as np


def _minimum(field, radius):
    """Square min filter as two linear passes, extending boundary values."""
    for axis in (0, 1):
        pads = [(0, 0), (0, 0)]
        pads[axis] = (radius, radius)
        edge = np.pad(field, pads, mode="edge")
        views = np.lib.stride_tricks.sliding_window_view(edge, 2 * radius + 1, axis=axis)
        field = views.min(axis=-1)
    return field


def dark_channel(rgb, valid, patch=15, omega=0.95, floor=0.1, fraction=0.001):
    """Coarse DCP control. He et al. 2009, Secs. 4.1, 4.3 and 4.4.
    Omit soft matting and display exposure adjustment. Preserve invalid borders.
    """
    if (not isinstance(patch, int) or patch < 1 or patch % 2 == 0 or
            not 0 < fraction <= 1 or not 0 < floor <= 1 or not 0 <= omega <= 1):
        raise ValueError("Expected odd positive patch, valid fraction, floor and omega")
    radius = patch // 2
    dark = _minimum(np.where(valid, rgb.min(axis=-1), np.inf), radius)
    # Resolve ties deterministically by raster order at the candidate cutoff.
    ids = np.flatnonzero(valid)
    n = max(1, int(np.ceil(fraction * ids.size)))
    values = dark.ravel()[ids]
    cut = np.partition(values, -n)[-n]
    higher = ids[values > cut]
    pool = np.r_[higher, ids[values == cut][:n-len(higher)]]
    candidates = rgb.reshape(-1, 3)[pool]
    air = candidates[candidates.sum(axis=1).argmax()]
    normalized = (rgb / np.maximum(air, 1 / 255)).min(axis=-1)
    haze = _minimum(np.where(valid, normalized, np.inf), radius)
    transmission = np.maximum(1 - omega * np.where(valid, haze, 0), floor)
    result = (rgb - air) / transmission[..., None] + air
    return np.where(valid[..., None], np.clip(result, 0, 1), rgb)


def direct_blend(first, second, w1, w2):
    """Ancuti et al. 2012, Eq. 6. Use B's same weights before pyramid construction."""
    a, b = (np.asarray(x, dtype=np.float64) for x in (first, second))
    u, v = (np.asarray(x, dtype=np.float64) for x in (w1, w2))
    if (a.ndim != 3 or a.shape[-1] != 3 or b.shape != a.shape or
            u.shape != a.shape[:2] or v.shape != u.shape):
        raise ValueError("Two matching RGB arrays and two HxW weights required")
    if any(not np.isfinite(x).all() or x.min() < 0 for x in (a, b, u, v)) or max(a.max(), b.max()) > 1:
        raise ValueError("Expected unit images and finite non-negative weights")
    total = u + v
    mix = np.divide(u, total, out=np.full_like(u, 0.5), where=total > 0)[..., None]
    return mix * a + (1 - mix) * b
