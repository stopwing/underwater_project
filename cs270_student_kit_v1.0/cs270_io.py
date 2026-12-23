"""cs270_io — Official I/O interface & built-in runtime compliance guard for CS270.

This module provides two things in a standard Python virtual environment (`venv` / `conda`):
  1. Deterministic image and video I/O (`load_image`, `save_image`, `list_images`,
     `read_video`, `write_video`) built on Pillow and imageio.
  2. Automatic in-process runtime enforcement of the CS270 Third-Party Library Policy:
     - Blocks importing banned packages (`cv2`, `skimage`, `sklearn`, `torch`, ...)
       even if they happen to be installed in the student's machine environment.
     - Restricts `scipy` to basic convolution/correlation functions in `scipy.signal`
       and `scipy.ndimage` plus generic numerical modules (`scipy.fft`, `scipy.linalg`,
       `scipy.sparse`, `scipy.sparse.linalg`), blocking all other SciPy submodules/functions.
     - Enforces the "Pillow for File I/O Only" rule at runtime. Student processing
       calls raise `PermissionError`; supported library I/O paths are checked by source file.
"""

from __future__ import annotations

import atexit
import functools
import importlib
import importlib.abc
import importlib.util
import inspect
import json
import os
import sys
import types
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

# ----------------------------------------------------------------------------------
# 1. Built-In Runtime Guard (Import Blocker + Pillow I/O-Only Enforcer)
# ----------------------------------------------------------------------------------

BANNED_TOP_LEVEL_MODULES: dict[str, str] = {
    "cv2": "OpenCV is prohibited in CS270; implement image processing algorithms in NumPy.",
    "cv": "OpenCV is prohibited in CS270.",
    "skimage": "scikit-image is prohibited in CS270.",
    "torch": "PyTorch / pretrained models are prohibited in CS270.",
    "torchvision": "torchvision is prohibited in CS270.",
    "tensorflow": "TensorFlow is prohibited in CS270.",
    "keras": "Keras is prohibited in CS270.",
    "jax": "JAX is prohibited in CS270.",
    "kornia": "Kornia is prohibited in CS270.",
    "sklearn": "scikit-learn is prohibited; implement classifiers/clustering in NumPy.",
    "pytesseract": "OCR engines are prohibited in CS270.",
    "easyocr": "OCR engines are prohibited in CS270.",
    "paddleocr": "OCR engines are prohibited in CS270.",
    "mmocr": "OCR engines are prohibited in CS270.",
    "doctr": "OCR engines are prohibited in CS270.",
    "albumentations": "Augmentation libraries are prohibited in CS270.",
    "imutils": "imutils is prohibited in CS270.",
    "SimpleITK": "SimpleITK is prohibited in CS270.",
    "itk": "ITK is prohibited in CS270.",
    "mahotas": "mahotas is prohibited in CS270.",
    "vigra": "vigra is prohibited in CS270.",
    "pyvips": "pyvips is prohibited in CS270.",
    "numba": "numba is prohibited; use NumPy vectorisation.",
    "cupy": "CuPy is prohibited in CS270.",
    "dask": "Dask is prohibited in CS270.",
    "pandas": "pandas is not in the CS270 whitelist; use Python stdlib csv/json or NumPy.",
}

_OFFICIAL_MODULE_FILE = Path(__file__).resolve()
_PIL_PACKAGE_ROOT = Path(Image.__file__).resolve().parent
_ENCODING_CALLS = {
    ("matplotlib.image", "imsave"): frozenset({"PIL.Image.Image.paste"}),
    ("imageio.plugins.pillow", "write"): frozenset({"PIL.Image.Image.quantize"}),
    ("imageio.plugins.pillow", "_apply_transforms"): frozenset({"PIL.Image.Image.convert"}),
    ("matplotlib.image", "pil_to_array"): frozenset({"PIL.Image.Image.convert"}),
    ("matplotlib.backends.backend_pdf", "_writeImg"): frozenset({
        "PIL.Image.Image.getcolors", "PIL.Image.Image.convert", "PIL.Image.Image.putpalette",
    }),
}
_ENCODER_ROOTS = {}
for _package in ("matplotlib", "imageio"):
    _spec = importlib.util.find_spec(_package)
    if _spec is not None and _spec.origin:
        _ENCODER_ROOTS[_package] = Path(_spec.origin).resolve().parent

_PILLOW_ALLOWED_ATTRS = frozenset({
    "save", "load", "close", "copy", "convert", "seek", "tell", "verify",
    "getexif", "getbands", "getpalette", "getxmp", "getdata", "getpixel", "putpixel", "tobytes",
})

_PILLOW_BANNED_REASONS: dict[str, str] = {
    "resize": "Implement your own bilinear/bicubic interpolation or resampling in NumPy.",
    "thumbnail": "Implement your own downsampling in NumPy.",
    "reduce": "Implement your own pyramid/downsampling in NumPy.",
    "rotate": "Implement your own geometric rotation/warping in NumPy.",
    "transpose": "Use NumPy array transpose/flip operations (`np.rot90`, `np.flip`, `.T`).",
    "transform": "Implement your own affine/projective inverse-mapping warp in NumPy.",
    "crop": "Use NumPy array slicing (`img[y0:y1, x0:x1]`) instead of `PIL.Image.crop`.",
    "paste": "Use NumPy array assignment/compositing instead of `PIL.Image.paste`.",
    "filter": "Implement your own spatial filtering/convolution in NumPy.",
    "point": "Use NumPy array indexing/LUT operations.",
    "eval": "Use NumPy array operations.",
    "quantize": "Implement your own colour quantisation / k-means in NumPy.",
    "getbbox": "Compute bounding boxes yourself in NumPy (`np.where` / `np.nonzero`).",
    "getprojection": "Compute horizontal/vertical projection profiles yourself in NumPy (`np.sum`).",
    "blend": "Implement alpha blending yourself in NumPy.",
    "composite": "Implement compositing yourself in NumPy.",
    "alpha_composite": "Implement alpha compositing yourself in NumPy.",
}

_GUARDED_PIL_SUBMODULES = (
    "PIL.ImageFilter",
    "PIL.ImageOps",
    "PIL.ImageEnhance",
    "PIL.ImageChops",
    "PIL.ImageDraw",
    "PIL.ImageStat",
    "PIL.ImageMorph",
    "PIL.ImageMath",
    "PIL.ImageCms",
    "PIL.ImageFont",
)

_PILLOW_MODULE_PROCESSING = (
    "blend", "composite", "alpha_composite", "merge", "eval",
    "linear_gradient", "radial_gradient", "effect_mandelbrot", "effect_noise",
)

_SCIPY_OPEN_MODULES = frozenset({"scipy.fft", "scipy.linalg", "scipy.sparse", "scipy.sparse.linalg"})
_SCIPY_ALLOWED_MODULES = frozenset({"scipy", "scipy.signal", "scipy.ndimage"}) | _SCIPY_OPEN_MODULES
_SCIPY_ALLOWED_FUNCS: dict[str, frozenset[str]] = {
    "scipy.signal": frozenset({
        "convolve", "convolve2d", "fftconvolve", "oaconvolve",
        "correlate", "correlate2d",
    }),
    "scipy.ndimage": frozenset({
        "convolve", "convolve1d", "correlate", "correlate1d",
    }),
}
_scipy_spec = importlib.util.find_spec("scipy")
_SCIPY_PACKAGE_ROOT = (
    Path(_scipy_spec.origin).resolve().parent
    if _scipy_spec is not None and _scipy_spec.origin
    else None
)
_GUARDED_SCIPY_MODULES: set[str] = set()

AUDIT_USAGE: dict[str, int] = {}
AUDIT_VIOLATIONS: list[dict] = []
_GUARD_INSTALLED = False


@functools.lru_cache(maxsize=4096)
def _resolve(filename: str) -> Path:
    # Frame checks run on every guarded call; resolving each path once keeps Pillow calls cheap.
    return Path(filename).resolve()


def _student_caller_location() -> tuple[str, int]:
    frame = sys._getframe(1)
    while frame is not None:
        mod_name = frame.f_globals.get("__name__", "")
        filename = frame.f_code.co_filename
        if mod_name == "importlib" or mod_name.startswith("importlib.") or filename.startswith("<frozen importlib"):
            frame = frame.f_back
            continue
        try:
            resolved = _resolve(filename)
        except OSError:
            return filename, frame.f_lineno
        if resolved == _OFFICIAL_MODULE_FILE:
            frame = frame.f_back
            continue
        if (
            _SCIPY_PACKAGE_ROOT is not None
            and (mod_name == "scipy" or mod_name in _SCIPY_OPEN_MODULES)
            and frame.f_code.co_name == "__getattr__"
            and resolved.is_relative_to(_SCIPY_PACKAGE_ROOT)
        ):
            frame = frame.f_back
            continue
        return filename, frame.f_lineno
    return "<unknown>", 0


def _is_scipy_internal_caller() -> bool:
    """Permit SciPy internal imports/calls originating inside scipy's installed source tree."""
    if _SCIPY_PACKAGE_ROOT is None:
        return False
    frame = sys._getframe(1)
    while frame is not None:
        mod_name = frame.f_globals.get("__name__", "")
        filename = frame.f_code.co_filename
        if mod_name == "importlib" or mod_name.startswith("importlib.") or filename.startswith("<frozen importlib"):
            frame = frame.f_back
            continue
        try:
            resolved = _resolve(filename)
        except OSError:
            return False
        if resolved == _OFFICIAL_MODULE_FILE:
            frame = frame.f_back
            continue
        if (
            (mod_name == "scipy" or mod_name in _SCIPY_OPEN_MODULES)
            and frame.f_code.co_name == "__getattr__"
            and resolved.is_relative_to(_SCIPY_PACKAGE_ROOT)
        ):
            frame = frame.f_back
            continue
        mod = sys.modules.get(mod_name)
        mod_file = getattr(mod, "__file__", None)
        if (
            mod is not None
            and mod.__dict__ is frame.f_globals
            and mod_file
            and resolved == _resolve(mod_file)
            and resolved.is_relative_to(_SCIPY_PACKAGE_ROOT)
        ):
            return True
        return False
    return False


def _make_scipy_blocker(api: str, original):
    def blocker(*args, **kwargs):
        if _is_scipy_internal_caller():
            return original(*args, **kwargs)
        fname, lineno = _student_caller_location()
        AUDIT_VIOLATIONS.append({"api": api, "file": fname, "line": lineno, "blocked": True})
        raise PermissionError(
            f"\n[CS270 Policy Violation] '{api}()' is not permitted.\n"
            "  Reason: SciPy is restricted to basic convolution/correlation "
            "(scipy.signal: convolve, convolve2d, fftconvolve, oaconvolve, correlate, correlate2d; "
            "scipy.ndimage: convolve, convolve1d, correlate, correlate1d) and numerical modules "
            "(scipy.fft, scipy.linalg, scipy.sparse, scipy.sparse.linalg).\n"
        )

    blocker.__name__ = getattr(original, "__name__", "blocked")
    return blocker


def _make_scipy_counter(api: str, original):
    def counter(*args, **kwargs):
        if not _is_scipy_internal_caller():
            AUDIT_USAGE[api] = AUDIT_USAGE.get(api, 0) + 1
        return original(*args, **kwargs)

    counter.__name__ = getattr(original, "__name__", "counted")
    return counter


def _guard_scipy_module(module: types.ModuleType, fullname: str) -> None:
    if fullname in _GUARDED_SCIPY_MODULES:
        return
    _GUARDED_SCIPY_MODULES.add(fullname)
    allowed = _SCIPY_ALLOWED_FUNCS.get(fullname, frozenset())
    for attr_name in dir(module):
        if attr_name.startswith("_"):
            continue
        obj = getattr(module, attr_name, None)
        if isinstance(obj, types.ModuleType):
            sub_name = getattr(obj, "__name__", "")
            if sub_name.startswith(fullname + ".") and sub_name not in _GUARDED_SCIPY_MODULES:
                _guard_scipy_module(obj, sub_name)
            continue
        if not callable(obj):
            continue
        api = f"{fullname}.{attr_name}"
        if attr_name in allowed:
            setattr(module, attr_name, _make_scipy_counter(api, obj))
        else:
            setattr(module, attr_name, _make_scipy_blocker(api, obj))


class _GuardedScipyLoader(importlib.abc.Loader):
    """Wrap allowed scipy submodules immediately after execution with zero startup cost."""

    def __init__(self, loader, fullname: str):
        self._loader = loader
        self._fullname = fullname

    def create_module(self, spec):
        if hasattr(self._loader, "create_module"):
            return self._loader.create_module(spec)
        return None

    def exec_module(self, module):
        self._loader.exec_module(module)
        _guard_scipy_module(module, self._fullname)

    def __getattr__(self, name: str):
        return getattr(self._loader, name)


class _CS270BannedImportFinder(importlib.abc.MetaPathFinder):
    """Intercepts banned imports and enforces SciPy's conv/corr-only allowlist."""

    def __init__(self):
        self._wrapping: set[str] = set()

    def find_spec(self, fullname: str, path=None, target=None):
        top = fullname.split(".")[0]
        if top in BANNED_TOP_LEVEL_MODULES:
            reason = BANNED_TOP_LEVEL_MODULES[top]
            fname, lineno = _student_caller_location()
            AUDIT_VIOLATIONS.append({
                "api": f"import {fullname}",
                "file": fname,
                "line": lineno,
                "blocked": True,
            })
            raise ImportError(
                f"\n[CS270 Policy Violation] Importing '{fullname}' is forbidden.\n"
                f"  Reason: {reason}\n"
                "  Allowed packages: numpy, scipy (conv/corr & fft/linalg/sparse only), Pillow (I/O only), imageio (I/O only), matplotlib (figures only).\n"
            )
        if top == "scipy":
            if fullname in _SCIPY_ALLOWED_FUNCS and fullname not in _GUARDED_SCIPY_MODULES and fullname not in self._wrapping:
                self._wrapping.add(fullname)
                try:
                    for finder in sys.meta_path:
                        if finder is self:
                            continue
                        find_spec = getattr(finder, "find_spec", None)
                        if find_spec is None:
                            continue
                        spec = find_spec(fullname, path, target)
                        if spec is not None and spec.loader is not None:
                            spec.loader = _GuardedScipyLoader(spec.loader, fullname)
                            return spec
                finally:
                    self._wrapping.discard(fullname)
                return None
            if fullname not in _SCIPY_ALLOWED_MODULES and not _is_scipy_internal_caller():
                fname, lineno = _student_caller_location()
                AUDIT_VIOLATIONS.append({
                    "api": f"import {fullname}",
                    "file": fname,
                    "line": lineno,
                    "blocked": True,
                })
                raise ImportError(
                    f"\n[CS270 Policy Violation] Importing '{fullname}' is forbidden.\n"
                    "  Reason: SciPy is restricted to basic convolution/correlation in scipy.signal / scipy.ndimage "
                    "and numerical modules scipy.fft, scipy.linalg, scipy.sparse, scipy.sparse.linalg.\n"
                )
        return None


def _caller_location(depth: int = 2) -> tuple[str, int]:
    try:
        frame = sys._getframe(depth)
        return frame.f_code.co_filename, frame.f_lineno
    except ValueError:
        return "<unknown>", 0


def _is_internal_caller(api: str) -> bool:
    """Permit library internals only from their installed source files."""
    try:
        frame = sys._getframe(2)
        caller_file = _resolve(frame.f_code.co_filename)
    except (ValueError, OSError):
        return False
    module_name = frame.f_globals.get("__name__", "")
    module = sys.modules.get(module_name)
    module_file = getattr(module, "__file__", None)
    if module is None or module.__dict__ is not frame.f_globals or not module_file:
        return False
    if caller_file != _resolve(module_file):
        return False
    if module_name == "cs270_io" and caller_file == _OFFICIAL_MODULE_FILE:
        return True
    if module_name.startswith("PIL.") and caller_file.is_relative_to(_PIL_PACKAGE_ROOT):
        return True
    allowed = _ENCODING_CALLS.get((module_name, frame.f_code.co_name), ())
    package_root = _ENCODER_ROOTS.get(module_name.split(".")[0])
    return api in allowed and package_root is not None and caller_file.is_relative_to(package_root)


def _make_pil_blocker(api: str, original, reason: str):
    def blocker(*args, **kwargs):
        if _is_internal_caller(api):
            return original(*args, **kwargs)
        fname, lineno = _caller_location()
        AUDIT_VIOLATIONS.append({"api": api, "file": fname, "line": lineno, "blocked": True})
        raise PermissionError(
            f"\n[CS270 Policy Violation] '{api}()' is not permitted.\n"
            f"  Reason: {reason}\n"
            f"  Pillow is whitelisted for FILE I/O ONLY (`load_image`, `save_image`, `Image.open`, `img.save`).\n"
        )

    blocker.__name__ = getattr(original, "__name__", "blocked")
    return blocker


def _make_pil_counter(api: str, original):
    def counter(*args, **kwargs):
        if not _is_internal_caller(api):
            if api == "PIL.Image.Image.convert":
                mode = args[1] if len(args) > 1 else kwargs.get("mode")
                matrix = args[2] if len(args) > 2 else kwargs.get("matrix")
                if mode not in ("L", "RGB", "RGBA") or matrix is not None:
                    fname, lineno = _caller_location()
                    AUDIT_VIOLATIONS.append({"api": api, "file": fname, "line": lineno, "blocked": True})
                    raise PermissionError("[CS270 Policy Violation] Direct Pillow convert() permits only L/RGB/RGBA decoding without a custom matrix.")
            AUDIT_USAGE[api] = AUDIT_USAGE.get(api, 0) + 1
        return original(*args, **kwargs)

    counter.__name__ = getattr(original, "__name__", "counted")
    return counter


def install_runtime_guard() -> None:
    """Activate import & Pillow I/O-only guards in the current Python process."""
    global _GUARD_INSTALLED
    if _GUARD_INSTALLED:
        return

    # 1. Evict any banned modules imported before cs270_io and register MetaPathFinder
    for mod_name in list(sys.modules):
        top = mod_name.split(".")[0]
        if top in BANNED_TOP_LEVEL_MODULES:
            del sys.modules[mod_name]
        elif top == "scipy":
            if mod_name in _SCIPY_ALLOWED_FUNCS:
                _guard_scipy_module(sys.modules[mod_name], mod_name)
            elif mod_name not in _SCIPY_ALLOWED_MODULES and not any(
                part.startswith("_") for part in mod_name.split(".")
            ):
                del sys.modules[mod_name]
    if not any(isinstance(f, _CS270BannedImportFinder) for f in sys.meta_path):
        sys.meta_path.insert(0, _CS270BannedImportFinder())

    # 2. Wrap PIL.Image.Image methods so non-I/O calls are caught at runtime
    for name in dir(Image.Image):
        if name.startswith("_"):
            continue
        try:
            raw = inspect.getattr_static(Image.Image, name)
        except AttributeError:
            continue
        if isinstance(raw, (property, classmethod, staticmethod)) or not callable(raw):
            continue
        api = f"PIL.Image.Image.{name}"
        if name in _PILLOW_ALLOWED_ATTRS:
            setattr(Image.Image, name, _make_pil_counter(api, raw))
        else:
            reason = _PILLOW_BANNED_REASONS.get(
                name, "Pillow is permitted for file I/O only; implement image processing in NumPy."
            )
            setattr(Image.Image, name, _make_pil_blocker(api, raw, reason))

    core_property = inspect.getattr_static(Image.Image, "im", None)
    if isinstance(core_property, property):
        Image.Image.im = property(
            _make_pil_blocker(
                "PIL.Image.Image.im", core_property.fget,
                "Pillow's C core performs processing outside the I/O API; convert with `np.asarray(im)`.",
            ),
            core_property.fset,
            core_property.fdel,
        )

    for name in _PILLOW_MODULE_PROCESSING:
        original = getattr(Image, name, None)
        if callable(original):
            setattr(Image, name, _make_pil_blocker(
                f"PIL.Image.{name}", original,
                "Implement image processing in NumPy; Pillow is permitted for file I/O only.",
            ))

    # 3. Patch PIL processing submodules (keep importable for PngImagePlugin, block student calls)
    for mod_prefix in _GUARDED_PIL_SUBMODULES:
        try:
            mod = importlib.import_module(mod_prefix)
        except ImportError:
            continue
        for attr_name in dir(mod):
            if attr_name.startswith("_"):
                continue
            obj = getattr(mod, attr_name, None)
            if isinstance(obj, types.ModuleType) or not callable(obj):
                continue
            owner = getattr(obj, "__module__", "")
            if owner and not owner.startswith(mod_prefix):
                continue
            setattr(
                mod,
                attr_name,
                _make_pil_blocker(
                    f"{mod_prefix}.{attr_name}",
                    obj,
                    "Pillow processing submodules are prohibited in CS270.",
                ),
            )

    _GUARD_INSTALLED = True
    report_path = os.environ.get("CS270_AUDIT_REPORT", "").strip()
    if report_path:
        atexit.register(write_audit_report, report_path)


def write_audit_report(path: str) -> None:
    try:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "guard_installed": _GUARD_INSTALLED,
            "python_version": sys.version.split()[0],
            "pillow_io_only": len(AUDIT_VIOLATIONS) == 0,
            "allowed_api_calls": dict(sorted(AUDIT_USAGE.items())),
            "violations": AUDIT_VIOLATIONS,
        }
        target.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    except OSError:
        pass


install_runtime_guard()

# ----------------------------------------------------------------------------------
# 2. Blessed Image & Video I/O API
# ----------------------------------------------------------------------------------

IMAGE_EXTENSIONS: tuple[str, ...] = (
    ".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".ppm", ".pgm", ".webp",
)


def list_images(directory, recursive: bool = False, extensions=IMAGE_EXTENSIONS) -> list[str]:
    """Return sorted image file paths under `directory` for deterministic execution."""
    root = Path(directory)
    if not root.is_dir():
        raise NotADirectoryError(f"Not a directory: {root}")
    exts = {e.lower() for e in extensions}
    walker = root.rglob("*") if recursive else root.glob("*")
    return sorted(
        str(p) for p in walker
        if p.is_file() and p.suffix.lower() in exts and not p.name.startswith("._")
    )


def load_raw(path) -> np.ndarray:
    """Decode an image without scaling (returns stored uint8/uint16/bool array)."""
    with Image.open(path) as im:
        return np.asarray(im)


def load_image(path, mode: str = "rgb", dtype=np.float64) -> np.ndarray:
    """Decode to unit-range RGB/gray, discarding alpha without compositing.

    EXIF orientation (phone photos) is applied. Palette and CMYK data are decoded
    to RGB. `raw` preserves stored samples, including alpha, palette indices,
    sample type, byte order and the stored (unrotated) orientation.
    """
    if mode == "raw":
        return load_raw(path)
    if mode not in ("rgb", "gray"):
        raise ValueError(f"mode must be 'rgb', 'gray', or 'raw', got {mode!r}")
    with Image.open(path) as source:
        im = ImageOps.exif_transpose(source)
        if im.mode not in ("1", "L", "LA", "RGB", "RGBA", "I", "F") and not im.mode.startswith("I;16"):
            im = im.convert("RGB")
        arr = np.asarray(im)
    if arr.ndim == 3 and arr.shape[-1] == 2:
        arr = arr[..., 0]
    elif arr.ndim == 3 and arr.shape[-1] == 4:
        arr = arr[..., :3]
    scale = np.iinfo(arr.dtype).max if np.issubdtype(arr.dtype, np.integer) else 1.0
    arr = np.clip(arr.astype(np.float64) / scale, 0.0, 1.0)

    if mode == "gray":
        if arr.ndim == 3:
            arr = 0.299 * arr[..., 0] + 0.587 * arr[..., 1] + 0.114 * arr[..., 2]
        return arr.astype(dtype, copy=False)
    if mode == "rgb":
        if arr.ndim == 2:
            arr = np.repeat(arr[..., None], 3, axis=-1)
        elif arr.shape[-1] == 1:
            arr = np.repeat(arr, 3, axis=-1)
        return arr.astype(dtype, copy=False)


def save_image(path, array, bit_depth: int = 8, value_range: str = "auto") -> str:
    """Save a 2D or 3D NumPy array to disk (`[0, 1]` floats scaled automatically)."""
    target = Path(path)
    if bit_depth not in (8, 16):
        raise ValueError("bit_depth must be 8 or 16")
    target.parent.mkdir(parents=True, exist_ok=True)
    arr = np.asarray(array)
    if arr.ndim == 3 and arr.shape[-1] == 1:
        arr = arr[..., 0]
    if np.issubdtype(arr.dtype, np.integer):
        out = np.clip(arr, 0, 255 if bit_depth == 8 else 65535).astype(np.uint8 if bit_depth == 8 else np.uint16)
    else:
        arr = np.nan_to_num(arr.astype(np.float64), nan=0.0, posinf=0.0, neginf=0.0)
        scale = 255.0 if bit_depth == 8 else 65535.0
        max_val = float(np.max(arr)) if arr.size else 0.0
        unit = (max_val <= 1.0 + 1e-9) if value_range == "auto" else (value_range == "unit")
        if unit:
            arr = arr * scale
        out = np.clip(arr + 0.5, 0.0, scale).astype(np.uint8 if bit_depth == 8 else np.uint16)
    if bit_depth == 16 and out.ndim == 3:
        raise ValueError("16-bit image output supports grayscale arrays; use bit_depth=8 for RGB/RGBA")
    Image.fromarray(out).save(target)
    return str(target)


def iter_video(path, gray: bool = False, limit: int | None = None):
    """Yield uint8 RGB/gray frames without retaining a full recording in memory."""
    import imageio.v3 as iio
    if limit is not None and limit < 1:
        raise ValueError("limit must be a positive integer")
    reader = iio.imiter(path)
    try:
        for index, frame in enumerate(reader):
            f = np.asarray(frame)
            if f.ndim == 2:
                f = np.repeat(f[..., None], 3, axis=-1)
            elif f.shape[-1] == 4:
                f = f[..., :3]
            if gray:
                f = np.clip(0.299 * f[..., 0] + 0.587 * f[..., 1] + 0.114 * f[..., 2] + 0.5, 0, 255)
            yield f.astype(np.uint8, copy=False)
            if limit is not None and index + 1 >= limit:
                break
    finally:
        reader.close()


def read_video(path, gray: bool = False, limit: int | None = None) -> np.ndarray:
    """Decode a short clip to an array; use `iter_video` for complete recordings."""
    frames = list(iter_video(path, gray=gray, limit=limit))
    if not frames:
        raise ValueError(f"Video has no frames: {path}")
    return np.stack(frames, axis=0)


def write_video(path, frames, fps: float = 30.0) -> str:
    """Encode `(N, H, W, 3)` frames to an MP4/AVI video file."""
    import imageio.v3 as iio
    arr = np.asarray(frames)
    if arr.dtype != np.uint8:
        arr = np.clip(arr.astype(np.float64) * (255.0 if arr.max() <= 1.0 + 1e-9 else 1.0) + 0.5, 0, 255).astype(np.uint8)
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    iio.imwrite(str(target), arr, fps=fps, macro_block_size=1, pixelformat="yuv444p")
    return str(target)
