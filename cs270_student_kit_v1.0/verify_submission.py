#!/usr/bin/env python3
"""
CS270 (Fall 2026) — Submission Verification Script (`verify_submission.py`)
Starter Kit Version: v1.0

Runs locally for students (with runtime smoke check) AND inside the Gradescope Autograder static gate:
  [1/6] Environment Check        (Python version & 6 whitelisted packages)
  [2/6] Structure & Hygiene      (main.py, report PDF, local input/, no weights/binaries)
  [3/6] Starter Kit Version      (VERSION file & verifier match current official kit v1.0)
  [4/6] Official Script Integrity (VERSION, verify_submission.py, cs270_io.py, requirements.txt, main.py footer)
  [5/6] Static AST Compliance    (whitelist imports, SciPy conv/corr & fft/linalg/sparse, Pillow I/O-only,
                                  headless hazards & anti-bypass rules)
  [6/6] Runtime Execution & Output Check (local & TA grading; skipped on Gradescope)

Usage:
  python verify_submission.py          # check everything
  python verify_submission.py --zip    # check, then build submission_gradescope.zip and submission_epan.zip
"""

from __future__ import annotations

import os
import sys

# `python verify_submission.py` puts the submission folder first on sys.path; a student file such
# as random.py would then shadow the standard library modules imported below.
_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:] = [entry for entry in sys.path if entry and os.path.abspath(entry) != _HERE]

import argparse
import ast
import hashlib
import importlib.metadata
import json
import re
import shutil
import signal
import stat
import subprocess
import tempfile
import time
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path

KIT_VERSION = "v1.0"
POLICY_VERSION = f"cs270-2026fall-{KIT_VERSION}"

MAIN_WRAPPER_MARKER = "# DO NOT MODIFY BELOW THIS LINE"
OFFICIAL_FILE_SHA256: dict[str, str] = {
    "VERSION": "b92012ed894ed7417778dac37a3729fe2aaf04a6885e19d3a155776e6ad66ca4",
    "cs270_io.py": "0def37ab4411a0c976a0bee5a0b324db94cc711c36af04ba7704e566c7c54bac",
    "requirements.txt": "a3bbf8735788a9f068a7f863aab7ffff5e7feb6e1bb098cd924901547345b403",
}
OFFICIAL_MAIN_FOOTER_SHA256 = "1e026498570410764570fac5a25ebb61bfa4c0d251bc084f9904a11c6e5519e2"
_SELF_SHA256 = "65903d9083ed24a97a9ec7959818a73526a61a620ec1132ed4f11017e2b2416e"

WHITELIST_PACKAGES: dict[str, str] = {
    "numpy": "2.5.4",
    "scipy": "1.18.1",
    "Pillow": "12.3.0",
    "matplotlib": "3.11.2",
    "imageio": "2.38.1",
    "imageio-ffmpeg": "0.6.0",
}

ALLOWED_TOP_IMPORTS = frozenset({
    "numpy", "scipy", "PIL", "matplotlib", "imageio", "imageio_ffmpeg", "cs270_io",
})

BANNED_IMPORTS: dict[str, str] = {
    "cv2": "OpenCV is prohibited; implement all CV/DIP algorithms in NumPy.",
    "cv": "OpenCV is prohibited.",
    "skimage": "scikit-image is prohibited; implement filters/features/metrics in NumPy.",
    "torch": "PyTorch and pretrained networks are prohibited.",
    "torchvision": "torchvision is prohibited.",
    "tensorflow": "TensorFlow is prohibited.",
    "keras": "Keras is prohibited.",
    "jax": "JAX is prohibited.",
    "kornia": "Kornia is prohibited.",
    "sklearn": "scikit-learn is prohibited; implement classifiers/clustering in NumPy.",
    "pytesseract": "OCR engines are prohibited in Project 1.",
    "easyocr": "OCR engines are prohibited in Project 1.",
    "paddleocr": "OCR engines are prohibited in Project 1.",
    "mmocr": "OCR engines are prohibited in Project 1.",
    "doctr": "OCR engines are prohibited in Project 1.",
    "albumentations": "Augmentation libraries are prohibited.",
    "imutils": "imutils is prohibited.",
    "SimpleITK": "SimpleITK is prohibited.",
    "itk": "ITK is prohibited.",
    "mahotas": "mahotas is prohibited.",
    "vigra": "vigra is prohibited.",
    "pyvips": "pyvips is prohibited.",
    "numba": "numba is prohibited; use NumPy vectorisation.",
    "cupy": "CuPy is prohibited.",
    "dask": "Dask is prohibited.",
    "pandas": "pandas is not in the whitelist; use stdlib csv/json or NumPy.",
}

BANNED_DOTTED: dict[str, str] = {
    "PIL.ImageFilter": "Pillow filters are prohibited; implement filtering in NumPy.",
    "PIL.ImageOps": "Pillow ImageOps are prohibited; implement operations in NumPy.",
    "PIL.ImageEnhance": "Pillow ImageEnhance is prohibited.",
    "PIL.ImageChops": "Pillow ImageChops is prohibited; use NumPy array math.",
    "PIL.ImageDraw": "Pillow ImageDraw is prohibited; use NumPy or matplotlib for figures.",
    "PIL.ImageStat": "Compute image statistics in NumPy.",
    "PIL.ImageMorph": "Implement morphology in NumPy.",
    "PIL.ImageMath": "Pillow ImageMath evaluates expressions on images; use NumPy array math.",
    "PIL.ImageCms": "Implement colour-space conversion in NumPy.",
    "PIL.ImageFont": "Render glyph templates with matplotlib text if you need them.",
    "PIL.Image.core": "Pillow's C core is not part of the I/O API; convert with np.asarray(im).",
    "matplotlib.image.resample": "Implement your own interpolation / warping in NumPy.",
    "matplotlib.image.thumbnail": "Implement your own resampling in NumPy.",
    "matplotlib.tri.LinearTriInterpolator": "Implement your own interpolation in NumPy.",
    "matplotlib.tri.CubicTriInterpolator": "Implement your own interpolation in NumPy.",
    "imageio_ffmpeg": "Use cs270_io (iter_video / read_video / write_video) or imageio.v3; calling ffmpeg directly exposes its image filters.",
}

THIRD_PARTY_PACKAGES = frozenset({"numpy", "scipy", "PIL", "matplotlib", "imageio", "imageio_ffmpeg"})
CS270_IO_PUBLIC = frozenset({
    "load_image", "load_raw", "save_image", "list_images", "iter_video", "read_video", "write_video",
    "IMAGE_EXTENSIONS",
})

# Dynamic execution, process spawning and import-system access can hide any library call.
RESTRICTED_MODULES: dict[str, str] = {
    "importlib": "Dynamic imports hide which library is used; write plain import statements.",
    "subprocess": "Spawning processes runs code outside the course runtime checker.",
    "multiprocessing": "Child processes run outside the course runtime checker; vectorise with NumPy.",
    "ctypes": "Loading native code is prohibited.",
    "runpy": "Running code dynamically is prohibited.",
    "zipimport": "Importing hidden code from archives is prohibited.",
    "marshal": "Loading compiled code objects is prohibited.",
    "builtins": "Rebinding or reaching builtins dynamically is prohibited.",
    "inspect": "Runtime introspection of library internals is prohibited.",
    "atexit": "Exit hooks can rewrite the runtime audit; they are not needed for a pipeline.",
    "pty": "Spawning processes is prohibited.",
}
RESTRICTED_APIS = frozenset({
    "sys.modules", "sys.meta_path", "sys.path_hooks", "sys.path_importer_cache", "sys._getframe",
    "sys.settrace", "sys.setprofile", "sys.addaudithook",
    "gc.get_referents", "gc.get_referrers", "gc.get_objects",
    "types.FunctionType", "types.CodeType", "types.ModuleType", "types.CellType",
    "concurrent.futures.ProcessPoolExecutor", "concurrent.futures.process",
    "os.system", "os.popen", "os.fork", "os.forkpty", "os.startfile", "os.dup2", "os.kill", "os.killpg",
})
_OS_PROCESS_RE = re.compile(r"^os\.(exec|spawn|posix_spawn)")
RESTRICTED_BUILTINS = frozenset({"exec", "eval", "compile", "__import__"})
# Attribute names that only matter for reaching originals behind the runtime checker.
RED_FLAG_ATTRS = frozenset({
    "__closure__", "__wrapped__", "cell_contents", "__globals__", "__code__", "__builtins__",
    "__subclasses__", "f_globals", "f_locals", "f_back", "f_builtins", "tb_frame", "gi_frame",
    "cr_frame", "_new",
})
PIL_CORE_METHODS = frozenset({
    "gaussian_blur", "unsharp_mask", "box_blur", "rankfilter", "modefilter", "effect_spread",
    "color_lut_3d", "convert_matrix", "convert2", "convert_transparent", "getprojection",
    "point_transform", "quantize", "transform", "filter", "expand", "getbbox", "getextrema",
    "getcolors", "entropy", "histogram",
})
FFMPEG_KEYWORDS = frozenset({"output_params", "input_params", "ffmpeg_params", "filter_sequence", "filter_graph"})
PILLOW_CONVERT_MODES = frozenset({"L", "RGB", "RGBA"})

BANNED_ATTR_CALLS: dict[str, str] = {
    "SIFT_create": "Implement your own scale-space detector and descriptor.",
    "ORB_create": "Implement your own feature detector and descriptor.",
    "AKAZE_create": "Implement your own feature detector.",
    "BFMatcher": "Implement your own descriptor matching and ratio test.",
    "FlannBasedMatcher": "Implement your own descriptor matching.",
    "findHomography": "Implement your own RANSAC and DLT/affine solver.",
    "estimateAffine2D": "Implement your own affine estimation.",
    "estimateAffinePartial2D": "Implement your own affine estimation.",
    "warpAffine": "Implement your own inverse-mapping warp and bilinear interpolation.",
    "warpPerspective": "Implement your own inverse-mapping warp and bilinear interpolation.",
    "remap": "Implement your own coordinate interpolation in NumPy.",
    "Stitcher_create": "Solves Project 2/3 outright; prohibited.",
    "createStitcher": "Solves Project 2/3 outright; prohibited.",
    "seamlessClone": "Implement your own Poisson blending solver.",
    "illuminationChange": "Solves Project 4 outright; prohibited.",
    "grabCut": "Implement your own shadow detection/matting.",
    "guidedFilter": "Implement your own guided filter.",
    "createCLAHE": "Implement your own CLAHE or histogram enhancement.",
    "equalize_adapthist": "Implement your own CLAHE.",
    "equalizeHist": "Implement your own histogram equalisation.",
    "bilateralFilter": "Implement your own bilateral filter.",
    "goodFeaturesToTrack": "Implement your own Harris/Shi-Tomasi corner detector.",
    "cornerHarris": "Implement your own Harris corner detector.",
    "calcOpticalFlowPyrLK": "Implement your own pyramidal Lucas-Kanade optical flow.",
    "calcOpticalFlowFarneback": "Implement your own optical flow.",
    "findContours": "Implement your own connected components or border following.",
    "connectedComponents": "Implement your own two-pass union-find connected components.",
    "connectedComponentsWithStats": "Implement your own connected components.",
    "minAreaRect": "Implement your own deskew / bounding box estimation.",
    "HoughLines": "Implement your own Hough transform.",
    "HoughLinesP": "Implement your own Hough transform.",
    "matchTemplate": "Implement your own template matching or classifier.",
    "gaussian_filter": "Implement your own Gaussian kernel and convolution.",
    "minimum_filter": "Implement your own local min-filter.",
    "median_filter": "Implement your own median filter.",
    "cKDTree": "Implement your own nearest-neighbour descriptor matching.",
    "KDTree": "Implement your own nearest-neighbour descriptor matching.",
    "cdist": "Implement your own pairwise distance computation in NumPy.",
    "structural_similarity": "Implement SSIM from the paper's equation.",
    "peak_signal_noise_ratio": "Implement PSNR from the equation.",
}

# Generic numerical building blocks (FFT/DCT/DST, dense & sparse linear algebra) are open.
SCIPY_OPEN_MODULES = frozenset({"scipy.fft", "scipy.linalg", "scipy.sparse", "scipy.sparse.linalg"})
SCIPY_DENIED = frozenset({"scipy.sparse.csgraph"})  # connected components / graph search
SCIPY_ALLOWED_MODULES = frozenset({"scipy", "scipy.signal", "scipy.ndimage"}) | SCIPY_OPEN_MODULES
SCIPY_ALLOWED_FUNCS: dict[str, frozenset[str]] = {
    "scipy.signal": frozenset({
        "convolve", "convolve2d", "fftconvolve", "oaconvolve",
        "correlate", "correlate2d",
    }),
    "scipy.ndimage": frozenset({
        "convolve", "convolve1d", "correlate", "correlate1d",
    }),
}
SCIPY_ALLOWED_QUALIFIED = frozenset(
    f"{mod}.{fn}" for mod, funcs in SCIPY_ALLOWED_FUNCS.items() for fn in funcs
)


def _scipy_allowed(full: str) -> bool:
    if full in SCIPY_ALLOWED_MODULES or full in SCIPY_ALLOWED_QUALIFIED:
        return True
    module, _, name = full.rpartition(".")
    return module in SCIPY_OPEN_MODULES and not name.startswith("_") and full not in SCIPY_DENIED

PILLOW_ALLOWED_ATTRS = frozenset({
    "save", "load", "close", "copy", "convert", "seek", "tell", "verify",
    "getexif", "getbands", "getpalette", "getxmp", "getdata",
    "getpixel", "putpixel", "tobytes",
})

PILLOW_BANNED_MODULE_FUNCS = frozenset({
    "blend", "composite", "alpha_composite", "merge", "eval", "linear_gradient", "radial_gradient",
    "effect_mandelbrot", "effect_noise",
})

FORBIDDEN_EXTENSIONS = frozenset({
    ".whl", ".so", ".dylib", ".dll", ".pyd", ".pth",
    ".pt", ".ckpt", ".onnx", ".h5", ".pb", ".tflite", ".safetensors",
    # Code the static checker cannot read: compiled, archived, notebook or MATLAB p-code / MEX.
    ".pyc", ".pyo", ".zip", ".egg", ".ipynb", ".p", ".mexa64", ".mexw64", ".mexmaci64", ".mexmaca64",
})

IGNORED_DIRS = frozenset({".venv", ".git", "__pycache__", "__MACOSX"})
CACHE_DIRS = frozenset({".pytest_cache", ".mypy_cache", ".ruff_cache", ".ipynb_checkpoints"})
ARCHIVE_GRADESCOPE = "submission_gradescope.zip"
ARCHIVE_EPAN = "submission_epan.zip"
LOCAL_ARCHIVES = frozenset({ARCHIVE_GRADESCOPE, ARCHIVE_EPAN, "submission.zip"})


def _is_os_junk(name: str) -> bool:
    """Finder/Explorer metadata (AppleDouble `._x`, .DS_Store, Thumbs.db) is never part of a submission."""
    return name.startswith("._") or name in (".DS_Store", "Thumbs.db")

PROJECT_TITLES: dict[int, str] = {
    1: "Project 1: Text Recognition (License Plates)",
    2: "Project 2: Image Registration & Stitching of Aerial Images",
    3: "Project 3: Image Registration & Stitching for Panoramic Photography",
    4: "Project 4: Shadow Detection and Removal",
    5: "Project 5: Underwater Image Enhancement",
    6: "Project 6: Motion Estimation with Optical Flow",
}


ERROR = "error"
WARNING = "warning"

_FIX_HINTS: dict[str, str] = {
    "python-version": "Install Python 3.12+ and recreate your virtual environment (`python3.12 -m venv .venv`).",
    "missing-whitelist-package": "Activate your virtual environment and run `python -m pip install -r requirements.txt`.",
    "package-version-drift": "Reinstall pinned versions via `python -m pip install -r requirements.txt`.",
    "missing-required-file": "Make sure `main.py` is at the top level of your submission folder (use `python verify_submission.py --zip`).",
    "forbidden-artifact": "Remove binaries, weights, compiled/hidden code and archives (.so, .pt, .pyc, .zip, .p, .mex*). Export notebook code you need into .py modules and delete the .ipynb.",
    "missing-report": "Put your report as a PDF at the top level of the submission (next to main.py or your .m files).",
    "invalid-report": "Export the report as a real PDF file (File > Export as PDF); renamed files are rejected.",
    "missing-matlab-entry": "Provide main.m that reads ./input and writes ./output so TAs can run your code without modification.",
    "vendored-package": "Remove the bundled prohibited package directory and implement the algorithm in NumPy.",
    "module-name-conflict": "Rename your local .py file/folder so it does not shadow a standard library or course package.",
    "unsupported-file": "Replace symbolic links or special files with normal files.",
    "input-structure": "Place valid image or AVI/MP4 data files inside `./input/` locally (do not put scripts or executables in `./input/`).",
    "input-data": "Place at least one readable image or AVI/MP4 video inside `./input/` locally.",
    "unexpected-input-upload": "Input data goes to EPAN (`submission_epan.zip`), not Gradescope; upload `submission_gradescope.zip` built by `python verify_submission.py --zip`.",
    "outdated-kit-version": f"Download the latest official starter kit ({KIT_VERSION}), copy your own `.py` modules, Section 1 of `main.py` and your report into it, then run `python verify_submission.py --zip`.",
    "missing-kit-version": f"Keep the unmodified `VERSION` file from the official starter kit ({KIT_VERSION}) in your submission.",
    "invalid-kit-version": f"Restore the unmodified `VERSION` file from the official starter kit ({KIT_VERSION}).",
    "missing-official-file": f"Keep all unmodified official files (`VERSION`, `verify_submission.py`, `cs270_io.py`, `requirements.txt`) from starter kit {KIT_VERSION} in your submission.",
    "modified-official-file": f"Restore the unmodified official file from starter kit {KIT_VERSION} — do not edit `VERSION`, `verify_submission.py`, `cs270_io.py`, or `requirements.txt`.",
    "modified-main-wrapper": f"Restore everything from `{MAIN_WRAPPER_MARKER}` to the end of `main.py` from starter kit {KIT_VERSION}; edit only Section 1 (`run()`).",
    "invalid-run-entrypoint": "Define `def run(input_dir, output_dir)` in Section 1 of `main.py` accepting two positional arguments.",
    "banned-import": "Remove the prohibited import and implement the algorithm using NumPy (or allowed SciPy conv/corr functions). See PYTHON_POLICY.md.",
    "unapproved-import": "Remove the unlisted third-party import; only Python stdlib, the 6 packages in `requirements.txt`, `cs270_io`, and your own `.py` modules are allowed.",
    "scipy-restricted": "SciPy is limited to basic convolution/correlation (`scipy.signal`: convolve/convolve2d/fftconvolve/oaconvolve/correlate/correlate2d; `scipy.ndimage`: convolve/convolve1d/correlate/correlate1d) plus the numerical modules `scipy.fft`, `scipy.linalg`, `scipy.sparse`, `scipy.sparse.linalg`. Implement other algorithms in NumPy.",
    "restricted-api": "Use plain imports and in-process NumPy code; dynamic execution, process spawning and import-system access are prohibited (PYTHON_POLICY.md).",
    "private-api": "Use only public, documented library functions (no `_private` names) and only the documented cs270_io helpers.",
    "introspection": "Do not reach behind library functions (closures, frames, Pillow's C core); implement the operation in NumPy.",
    "dynamic-attribute": "Access library functions by name (`module.function`), not through getattr() with a computed string.",
    "monkeypatch": "Do not modify library or cs270_io attributes; write your own function instead.",
    "ffmpeg-filter": "Do not pass ffmpeg/plugin filter parameters; decode frames with cs270_io and process them in NumPy.",
    "audit-tamper": "Never read or write the runtime audit report; it is produced by the course checker.",
    "pillow-non-io": "Use Pillow strictly for file I/O (`Image.open`, `Image.fromarray`, `.save`, `.convert('L'/'RGB'/'RGBA')`), then convert with `np.asarray(im)` and process in NumPy.",
    "banned-call": "Replace this prohibited library shortcut with your own NumPy implementation. See PYTHON_POLICY.md.",
    "hardcoded-path": "Replace the personal absolute path with the `input_dir` and `output_dir` arguments passed into `run(input_dir, output_dir)`.",
    "interactive-input": "Remove `input()` calls so your pipeline runs headlessly without keyboard prompts.",
    "plt-show": "Replace `plt.show()` with `fig.savefig(output_dir / 'figure.png')` and `plt.close(fig)`.",
    "syntax-error": "Fix the Python syntax error at the indicated line and re-run `python verify_submission.py`.",
    "runtime-policy-violation": "Your code called a prohibited library or non-I/O Pillow/SciPy function at runtime (even inside try/except). Replace it with NumPy code.",
    "smoke-exit-nonzero": "Run `python main.py` locally to inspect the full traceback and fix the crash.",
    "missing-output": "Ensure `run(input_dir, output_dir)` saves at least one non-empty output file into `output_dir`.",
    "invalid-output-image": "Check that all saved image files in `output_dir` are valid, non-corrupted images.",
}


@dataclass
class Finding:
    stage: str
    level: str
    code: str
    message: str
    file: str = ""
    line: int = 0
    column: int = 0
    snippet: str = ""
    hint: str = ""

    def format_line(self) -> str:
        return self.format_block()

    def format_block(self, index: int | None = None) -> str:
        tag = "ERROR" if self.level == ERROR else "WARNING"
        prefix = f"[{index}] " if index is not None else ""
        if self.file and self.line:
            loc = f"{self.file}, line {self.line}"
        elif self.file:
            loc = self.file
        else:
            loc = f"stage '{self.stage}'"
        lines = [
            f"  {prefix}{tag} ({self.code})",
            f"      Location : {loc}",
        ]
        if self.snippet:
            lines.append(f"      Code     : {self.snippet}")
        lines.append(f"      Problem  : {self.message}")
        hint = self.hint or _FIX_HINTS.get(self.code, "")
        if hint:
            lines.append(f"      How to fix: {hint}")
        return "\n".join(lines)


@dataclass
class VerificationReport:
    kit_version: str = KIT_VERSION
    policy_version: str = POLICY_VERSION
    project: int | None = None
    files_scanned: int = 0
    lines_scanned: int = 0
    smoke_test_ran: bool = False
    language: str = "python"
    fingerprint: str = ""
    output_files: list[dict] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    stages: dict[str, str] = field(
        default_factory=lambda: dict.fromkeys(("env", "structure", "version", "integrity", "static", "smoke"), "skipped")
    )

    def add(
        self,
        stage: str,
        level: str,
        code: str,
        message: str,
        file: str = "",
        line: int = 0,
        col: int = 0,
        snippet: str = "",
        hint: str = "",
    ):
        resolved_hint = hint or _FIX_HINTS.get(code, "")
        self.findings.append(Finding(stage, level, code, message, file, line, col, snippet, resolved_hint))
        if level == ERROR:
            self.stages[stage] = "failed"

    @property
    def errors(self) -> list[Finding]:
        return [f for f in self.findings if f.level == ERROR]

    @property
    def warnings(self) -> list[Finding]:
        return [f for f in self.findings if f.level == WARNING]

    def to_dict(self) -> dict:
        return {
            "ok": len(self.errors) == 0,
            "kit_version": self.kit_version,
            "policy_version": self.policy_version,
            "project": self.project,
            "files_scanned": self.files_scanned,
            "lines_scanned": self.lines_scanned,
            "smoke_test_ran": self.smoke_test_ran,
            "language": self.language,
            "fingerprint": self.fingerprint,
            "output_files": self.output_files,
            "stages": self.stages,
            "error_count": len(self.errors),
            "warning_count": len(self.warnings),
            "errors": [asdict(f) for f in self.errors],
            "warnings": [asdict(f) for f in self.warnings],
        }


def _stdlib_names() -> frozenset[str]:
    names = set(sys.builtin_module_names) | set(getattr(sys, "stdlib_module_names", ()))
    return frozenset(names)


STDLIB_MODULES = _stdlib_names()

# ----------------------------------------------------------------------------------
# Stage 1: Environment Check
# ----------------------------------------------------------------------------------


def check_environment(report: VerificationReport) -> None:
    report.stages["env"] = "passed"
    ver = sys.version_info
    if (ver.major, ver.minor) < (3, 12):
        report.add(
            "env", ERROR, "python-version",
            f"Running Python {ver.major}.{ver.minor}.{ver.micro}; CS270 requires Python 3.12 or newer.",
        )
    for dist_name, expected_ver in WHITELIST_PACKAGES.items():
        try:
            installed_ver = importlib.metadata.version(dist_name)
            if installed_ver != expected_ver:
                report.add(
                    "env", WARNING, "package-version-drift",
                    f"Package '{dist_name}' is version {installed_ver} (official requirements.txt pins {expected_ver}).",
                )
        except importlib.metadata.PackageNotFoundError:
            report.add(
                "env", ERROR, "missing-whitelist-package",
                f"Required package '{dist_name}' is not installed. Run `pip install -r requirements.txt`.",
            )


# ----------------------------------------------------------------------------------
# Stage 2: Submission Structure & Hygiene Check
# ----------------------------------------------------------------------------------


INPUT_EXECUTABLE_EXTENSIONS = FORBIDDEN_EXTENSIONS | frozenset({
    ".py", ".pyw", ".pyc", ".pyo", ".exe", ".com", ".bat", ".cmd",
    ".sh", ".bash", ".zsh", ".fish", ".ps1", ".psm1", ".vbs", ".js",
    ".jar", ".app", ".ipynb",
})
_EXECUTABLE_HEADERS = (
    b"#!", b"\x7fELF", b"\xfe\xed\xfa\xce", b"\xce\xfa\xed\xfe",
    b"\xfe\xed\xfa\xcf", b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe",
)


def _regular_input_files(source: Path):
    """Enumerate every data file, including hidden paths, without following links."""
    if source.is_symlink() or not source.is_dir():
        raise ValueError("Input must be a regular directory.")
    def walk_error(error):
        raise error
    for directory, dirs, files in os.walk(source, followlinks=False, onerror=walk_error):
        for name in dirs + files:
            path = Path(directory) / name
            mode = path.lstat().st_mode
            if not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
                raise ValueError(f"Input links and special files are not supported: {path.relative_to(source)}")
            if stat.S_ISREG(mode):
                yield path


def _check_input_content(input_dir: Path, report: VerificationReport) -> None:
    # Decode in a separate interpreter so the course I/O import does not install
    # its runtime checker in the grader coordinator or the regression test process.
    script = """import importlib.util, pathlib, sys
spec = importlib.util.spec_from_file_location('cs270_io', sys.argv[1])
io = importlib.util.module_from_spec(spec)
sys.modules['cs270_io'] = io
spec.loader.exec_module(io)
source = pathlib.Path(sys.argv[2])
from PIL import Image
for path in io.list_images(source, recursive=True):
    try:
        with Image.open(path) as image:
            image.load()
        sys.exit(0)
    except Exception:
        continue
import imageio.v3 as iio
for path in sorted(source.rglob('*')):
    if path.suffix.lower() in ('.avi', '.mp4') and path.is_file():
        try:
            with iio.imopen(path, 'r', plugin='FFMPEG') as reader:
                frame = reader.read(index=0)
            if frame.size:
                sys.exit(0)
        except Exception:
            continue
sys.exit(1)
"""
    official_io = Path(__file__).resolve().with_name("cs270_io.py")
    try:
        proc = subprocess.Popen(
            [sys.executable, "-I", "-B", "-c", script, str(official_io), str(input_dir.resolve())],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=(os.name == "posix"),
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0,
        )
        try:
            proc.wait()
        finally:
            _stop_process_group(proc)
            proc.wait()
    except OSError as exc:
        report.add("structure", ERROR, "input-decode", f"Could not inspect input: {exc}", "input")
        return
    if proc.returncode != 0:
        report.add("structure", ERROR, "input-data", "input/ must contain at least one readable image or AVI/MP4 video.", "input")


def check_input(root: Path, report: VerificationReport, require_data: bool = True) -> None:
    input_dir = root / "input"
    if not require_data and not input_dir.exists() and not input_dir.is_symlink():
        return
    try:
        count = 0
        for path in _regular_input_files(input_dir):
            if path.name == ".gitkeep":
                continue
            count += 1
            if path.suffix.lower() in INPUT_EXECUTABLE_EXTENSIONS:
                raise ValueError(f"input/ must contain data only: {path.relative_to(root)}")
            with path.open("rb") as handle:
                header = handle.read(64)
                executable = header.startswith(_EXECUTABLE_HEADERS)
                if header.startswith(b"MZ") and len(header) == 64:
                    pe_offset = int.from_bytes(header[60:64], "little")
                    if 64 <= pe_offset <= path.stat().st_size - 4:
                        handle.seek(pe_offset)
                        executable = handle.read(4) == b"PE\0\0"
                if executable:
                    raise ValueError(f"Executable content is not permitted in input/: {path.relative_to(root)}")
        if require_data and count == 0:
            raise ValueError("Place the project input files inside ./input/ (data files only). The .gitkeep placeholder does not count as input data.")
    except (OSError, ValueError) as exc:
        report.add("structure", ERROR, "input-structure", str(exc), "input")
        return
    if require_data:
        _check_input_content(input_dir, report)
    elif count > 0:
        report.add(
            "structure", WARNING, "unexpected-input-upload",
            "Input data goes to EPAN (submission_epan.zip), not Gradescope; do not include input/ in your Gradescope upload.",
            "input",
        )


def stage_input_directory(source: Path, destination: Path) -> Path:
    """Copy data into a separate read-only tree; never change source permissions."""
    for _ in _regular_input_files(source):
        pass
    shutil.copytree(source, destination, symlinks=True)
    # Recheck the copy before touching modes, including any links introduced
    # during staging. Course submissions must remain unchanged while grading.
    for path in _regular_input_files(destination):
        path.chmod(0o444)
    for directory, dirs, files in os.walk(destination, topdown=False):
        Path(directory).chmod(0o555)
    return destination.resolve()


def restore_directory_permissions(directory: Path) -> None:
    """Restore a staged copy's permissions solely for portable cleanup."""
    if directory.is_dir() and not directory.is_symlink():
        for parent, dirs, files in os.walk(directory, followlinks=False):
            Path(parent).chmod(0o755)
            for name in files:
                path = Path(parent) / name
                if not path.is_symlink() and path.is_file():
                    path.chmod(0o644)


def check_report(root: Path, report: VerificationReport, required: bool) -> None:
    """The report PDF travels with the code to both Gradescope and EPAN."""
    level = ERROR if required else WARNING
    pdfs = sorted(
        path for path in root.iterdir()
        if path.suffix.lower() == ".pdf" and not path.is_symlink() and path.is_file() and not _is_os_junk(path.name)
    )
    if not pdfs:
        report.add("structure", level, "missing-report", "No report PDF found at the top level of the submission.")
    for path in pdfs:
        with path.open("rb") as handle:
            if handle.read(5) != b"%PDF-":
                report.add("structure", level, "invalid-report", "This file is not a valid PDF.", path.name)


def check_structure_and_hygiene(
    root: Path, report: VerificationReport, require_input: bool = True, require_report: bool = False,
) -> None:
    report.stages["structure"] = "passed"
    if root.is_symlink() or not root.is_dir():
        report.add("structure", ERROR, "not-a-directory", "Submission must be a regular directory.")
        return

    total_bytes = 0
    count = 0
    code_suffixes: set[str] = set()
    # Walk without following links and bound work before any reads or copies.
    # Locally (require_input=True), input/ has no file-count or byte-size cap and is checked by check_input().
    for directory, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = [
            d for d in dirs
            if d not in IGNORED_DIRS
            and not (Path(directory) == root and d == "output" and not (root / d).is_symlink())
            and not (require_input and Path(directory) == root and d == "input" and not (root / d).is_symlink())
        ]
        for name in dirs + files:
            path = Path(directory) / name
            rel = path.relative_to(root).as_posix()
            info = path.lstat()
            if stat.S_ISREG(info.st_mode) and (
                _is_os_junk(name) or (name == ".gitkeep" and path.relative_to(root).parts[0] == "input")
            ):
                continue
            if require_input and Path(directory) == root and name in LOCAL_ARCHIVES and stat.S_ISREG(info.st_mode):
                continue
            count += 1
            if count > 10000:
                report.add("structure", ERROR, "submission-size", "Submission exceeds 10,000 entries.")
                return
            if stat.S_ISLNK(info.st_mode) or not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)):
                report.add("structure", ERROR, "unsupported-file", "Links and special files are not supported.", rel)
                continue
            if stat.S_ISDIR(info.st_mode):
                if name in BANNED_IMPORTS:
                    report.add("structure", ERROR, "vendored-package", "Bundled prohibited package.", rel)
                # Only a regular package can shadow a module; plain folders (html/, code/) cannot.
                if path.parent == root and name in ALLOWED_TOP_IMPORTS | STDLIB_MODULES and (path / "__init__.py").is_file():
                    report.add("structure", ERROR, "module-name-conflict", "Rename this package to avoid a course or standard module name.", rel)
                continue
            if path.relative_to(root).parts[0] != "input":
                code_suffixes.add(path.suffix.lower())
            total_bytes += info.st_size
            if path.suffix == ".py" and info.st_size > 1024 * 1024:
                report.add("structure", ERROR, "source-size", "Python source files must be at most 1 MiB.", rel)
            if info.st_size > 100 * 1024 * 1024 or total_bytes > 512 * 1024 * 1024:
                report.add("structure", ERROR, "submission-size", "Limit is 100 MiB per file and 512 MiB total.")
                return
            if path.suffix.lower() in FORBIDDEN_EXTENSIONS:
                report.add("structure", ERROR, "forbidden-artifact", f"'{path.suffix}' files are not accepted in a submission.", rel)
            if name in ("sitecustomize.py", "usercustomize.py"):
                report.add("structure", ERROR, "interpreter-hook", "Interpreter startup hooks are not part of the submission contract.", rel)
            if path.parent == root and path.suffix == ".py" and path.stem in STDLIB_MODULES | ALLOWED_TOP_IMPORTS - {"cs270_io"}:
                report.add("structure", ERROR, "module-name-conflict", "Rename this module to avoid a course or standard module name.", rel)

    # MATLAB teams submit .m code only; the Python kit checks do not apply to them.
    report.language = "matlab" if ".m" in code_suffixes and ".py" not in code_suffixes else "python"
    if report.language == "python" and not (root / "main.py").is_file():
        report.add("structure", ERROR, "missing-required-file", "Required file 'main.py' is missing.", "main.py")
    if report.language == "matlab" and not (root / "main.m").is_file():
        report.add("structure", WARNING, "missing-matlab-entry", "No main.m entry script found.", "main.m")
    check_report(root, report, require_report)
    if report.stages["structure"] == "passed":
        check_input(root, report, require_data=require_input)


# ----------------------------------------------------------------------------------
# Stage 3: Official Script & Template Integrity Check
# ----------------------------------------------------------------------------------


def _normalize_text_bytes(raw: bytes) -> bytes:
    return raw.replace(b"\r\n", b"\n").replace(b"\r", b"\n").rstrip(b"\n") + b"\n"


def _self_normalized_bytes(raw: bytes) -> bytes:
    norm = _normalize_text_bytes(raw)
    return re.sub(
        rb'^_SELF_SHA256 = "[0-9a-f]*"$',
        b"_SELF_SHA256 = " + b'""',
        norm,
        count=1,
        flags=re.MULTILINE,
    )


def _extract_main_footer(text: str) -> bytes | None:
    lines = text.split("\n")
    for idx, line in enumerate(lines):
        if line.strip() == MAIN_WRAPPER_MARKER:
            return _normalize_text_bytes("\n".join(lines[idx:]).encode("utf-8"))
    return None


def _has_valid_run_entrypoint(tree: ast.Module) -> tuple[bool, int]:
    run_defs = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "run"]
    if not run_defs:
        return False, 1
    fn = run_defs[-1]
    pos_count = len(fn.args.posonlyargs) + len(fn.args.args)
    req_pos = pos_count - len(fn.args.defaults)
    max_pos = float("inf") if fn.args.vararg is not None else pos_count
    req_kwonly = sum(1 for default in fn.args.kw_defaults if default is None)
    return (req_pos <= 2 <= max_pos and req_kwonly == 0), fn.lineno


_KIT_VERSION_RE = re.compile(r'^KIT_VERSION\s*=\s*["\']([^"\']+)["\']', re.MULTILINE)
_POLICY_VERSION_RE = re.compile(r'^POLICY_VERSION\s*=\s*["\']([^"\']+)["\']', re.MULTILINE)


def _expected_kit_version(official_dir: Path | None) -> str:
    if official_dir is not None:
        ref = official_dir.resolve() / "VERSION"
        if ref.is_file():
            return _normalize_text_bytes(ref.read_bytes()).decode("utf-8").strip()
    return KIT_VERSION


def _detect_submitted_verifier_version(root: Path) -> str | None:
    verifier_path = root / "verify_submission.py"
    if verifier_path.is_symlink() or not verifier_path.is_file():
        return None
    try:
        text = verifier_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    match = _KIT_VERSION_RE.search(text)
    if match:
        return match.group(1).strip()
    match = _POLICY_VERSION_RE.search(text)
    if match:
        return match.group(1).strip()
    return None


def check_kit_version(
    root: Path,
    report: VerificationReport,
    official_dir: Path | None = None,
) -> None:
    report.stages["version"] = "passed"
    expected = _expected_kit_version(official_dir)
    version_file = root / "VERSION"
    verifier_ver = _detect_submitted_verifier_version(root)

    if version_file.is_symlink() or not version_file.is_file():
        if verifier_ver and verifier_ver != expected:
            report.add(
                "version", ERROR, "outdated-kit-version",
                f"Missing 'VERSION' file (detected older verifier '{verifier_ver}'); "
                f"current official starter kit is '{expected}'. "
                f"Please download starter kit {expected} and copy your code into it.",
                "VERSION",
            )
        else:
            report.add(
                "version", ERROR, "missing-kit-version",
                f"Required 'VERSION' file is missing; current official starter kit is '{expected}'. "
                "Keep the unmodified 'VERSION' file from the official starter kit in your submission.",
                "VERSION",
            )
        return

    try:
        found = _normalize_text_bytes(version_file.read_bytes()).decode("utf-8").strip()
    except (OSError, UnicodeDecodeError):
        report.add(
            "version", ERROR, "invalid-kit-version",
            f"'VERSION' file is unreadable; expected '{expected}'.",
            "VERSION",
        )
        return

    if found != expected:
        report.add(
            "version", ERROR, "outdated-kit-version",
            f"Starter kit version mismatch: submission has '{found}', but the current official starter kit is '{expected}'. "
            f"Please download starter kit {expected} and migrate your code into it.",
            "VERSION",
        )
        return

    if verifier_ver is not None and verifier_ver != expected:
        report.add(
            "version", ERROR, "outdated-kit-version",
            f"'VERSION' says '{found}', but 'verify_submission.py' is from '{verifier_ver}' (expected '{expected}'). "
            f"Replace all official starter kit files with version {expected}.",
            "verify_submission.py",
        )


def check_official_integrity(
    root: Path,
    report: VerificationReport,
    official_dir: Path | None = None,
) -> None:
    report.stages["integrity"] = "passed"
    resolved_official = official_dir.resolve() if official_dir is not None else None
    this_script = Path(__file__).resolve()

    for name in ("VERSION", "verify_submission.py", "cs270_io.py", "requirements.txt"):
        candidate = root / name
        if candidate.is_symlink() or not candidate.is_file():
            report.add(
                "integrity", ERROR, "missing-official-file",
                f"Official file '{name}' is missing; keep all official starter scripts intact in your submission.",
                name,
            )
            continue
        try:
            cand_raw = candidate.read_bytes()
        except OSError as exc:
            report.add("integrity", ERROR, "missing-official-file", str(exc), name)
            continue

        if resolved_official is not None:
            ref_path = resolved_official / name
            if not ref_path.is_file():
                raise RuntimeError(f"Official reference file is missing at {ref_path}")
            expected_norm = _normalize_text_bytes(ref_path.read_bytes())
            if _normalize_text_bytes(cand_raw) != expected_norm:
                report.add(
                    "integrity", ERROR, "modified-official-file",
                    f"Official file '{name}' was modified; restore the original unmodified file from student_kit.",
                    name,
                )
        elif name == "verify_submission.py":
            if candidate.resolve() != this_script and this_script.is_file():
                if _normalize_text_bytes(cand_raw) != _normalize_text_bytes(this_script.read_bytes()):
                    report.add(
                        "integrity", ERROR, "modified-official-file",
                        f"Official file '{name}' was modified; restore the original unmodified file from student_kit.",
                        name,
                    )
            elif _SELF_SHA256:
                digest = hashlib.sha256(_self_normalized_bytes(cand_raw)).hexdigest()
                if digest != _SELF_SHA256:
                    report.add(
                        "integrity", ERROR, "modified-official-file",
                        f"Official file '{name}' was modified; restore the original unmodified file from student_kit.",
                        name,
                    )
        else:
            digest = hashlib.sha256(_normalize_text_bytes(cand_raw)).hexdigest()
            if digest != OFFICIAL_FILE_SHA256[name]:
                report.add(
                    "integrity", ERROR, "modified-official-file",
                    f"Official file '{name}' was modified; restore the original unmodified file from student_kit.",
                    name,
                )

    main_path = root / "main.py"
    if not main_path.is_symlink() and main_path.is_file():
        try:
            main_text = _normalize_text_bytes(main_path.read_bytes()).decode("utf-8-sig")
        except (OSError, UnicodeDecodeError):
            report.add("integrity", ERROR, "modified-main-wrapper", "'main.py' must be valid UTF-8 source text.", "main.py")
            return
        cand_footer = _extract_main_footer(main_text)
        expected_footer_sha = OFFICIAL_MAIN_FOOTER_SHA256
        if resolved_official is not None and (resolved_official / "main.py").is_file():
            ref_main_text = _normalize_text_bytes((resolved_official / "main.py").read_bytes()).decode("utf-8")
            ref_footer = _extract_main_footer(ref_main_text)
            if ref_footer is None:
                raise RuntimeError("Official main.py is missing MAIN_WRAPPER_MARKER")
            expected_footer_sha = hashlib.sha256(ref_footer).hexdigest()
        if cand_footer is None or hashlib.sha256(cand_footer).hexdigest() != expected_footer_sha:
            report.add(
                "integrity", ERROR, "modified-main-wrapper",
                f"The reserved grading wrapper at the bottom of 'main.py' (from '{MAIN_WRAPPER_MARKER}' onward) must not be modified.",
                "main.py",
            )
        try:
            tree = ast.parse(main_text, filename="main.py")
        except (SyntaxError, ValueError, RecursionError):
            return
        valid_run, lineno = _has_valid_run_entrypoint(tree)
        if not valid_run:
            report.add(
                "integrity", ERROR, "invalid-run-entrypoint",
                "Section 1 of 'main.py' must define 'def run(input_dir, output_dir)' accepting two positional arguments.",
                "main.py",
                lineno,
            )


# ----------------------------------------------------------------------------------
# Stage 3: Static AST Compliance & Headless-Hazard Check
# ----------------------------------------------------------------------------------

_PIL_CONSTRUCTORS = frozenset({
    "open", "new", "fromarray", "frombytes", "blend", "composite", "merge", "eval",
})

_ABS_PATH_RE = re.compile(r"^(/Users/|/home/|[A-Za-z]:\\Users\\)")


def _dotted(node: ast.AST) -> tuple[str | None, str | None]:
    parts: list[str] = []
    cur = node
    while isinstance(cur, ast.Attribute):
        parts.append(cur.attr)
        cur = cur.value
    if isinstance(cur, ast.Name):
        return cur.id, ".".join(reversed(parts))
    return None, None


class _ASTComplianceVisitor(ast.NodeVisitor):
    """Follow import bindings and simple Pillow assignments in lexical scopes."""
    def __init__(self, relpath: str, local_mods: set[str], report: VerificationReport, source_lines: list[str] | None = None):
        self.rel = relpath
        self.local_mods = local_mods
        self.aliases: dict[str, str] = {}
        self.pil_vars: set[str] = set()
        self.report = report
        self.source_lines = source_lines or []

    def _flag(self, level, code, message, node):
        lineno = getattr(node, "lineno", 0) or 0
        snippet = ""
        if 1 <= lineno <= len(self.source_lines):
            snippet = self.source_lines[lineno - 1].strip()[:120]
        self.report.add("static", level, code, message, self.rel, lineno, getattr(node, "col_offset", 0), snippet=snippet)

    def _qualified(self, node):
        root, tail = _dotted(node)
        module = self.aliases.get(root)
        return ".".join(filter(None, (module, tail))) if module else ""

    def _check_module_import(self, module, node):
        top = module.split(".")[0]
        if top in BANNED_IMPORTS:
            self._flag(ERROR, "banned-import", BANNED_IMPORTS[top], node)
        elif top not in ALLOWED_TOP_IMPORTS | STDLIB_MODULES | self.local_mods:
            self._flag(ERROR, "unapproved-import", f"'{top}' is outside the course whitelist.", node)

    def _check_api(self, full, node):
        if not full or full.split(".")[0] in self.local_mods:
            return
        parts = full.split(".")
        if parts[0] == "cs270_io" and len(parts) > 1 and parts[1] not in CS270_IO_PUBLIC:
            self._flag(ERROR, "private-api", f"'{full}' is internal to the course runtime checker.", node)
            return
        if parts[0] in THIRD_PARTY_PACKAGES and any(
            part.startswith("_") and not (part.startswith("__") and part.endswith("__")) for part in parts[1:]
        ):
            self._flag(ERROR, "private-api", f"'{full}' is a private library internal.", node)
            return
        if parts[0] in RESTRICTED_MODULES:
            self._flag(ERROR, "restricted-api", RESTRICTED_MODULES[parts[0]], node)
            return
        if _OS_PROCESS_RE.match(full) or any(full == api or full.startswith(api + ".") for api in RESTRICTED_APIS):
            self._flag(ERROR, "restricted-api", f"'{full}' gives access to processes, frames or the import system.", node)
            return
        if full == "scipy" or full.startswith("scipy."):
            if not _scipy_allowed(full):
                self._flag(
                    ERROR,
                    "scipy-restricted",
                    f"'{full}' is prohibited; SciPy is restricted to basic convolution/correlation "
                    "(scipy.signal: convolve, convolve2d, fftconvolve, oaconvolve, correlate, correlate2d; "
                    "scipy.ndimage: convolve, convolve1d, correlate, correlate1d) and the numerical modules "
                    "scipy.fft, scipy.linalg, scipy.sparse, scipy.sparse.linalg.",
                    node,
                )
            return
        for prefix, reason in BANNED_DOTTED.items():
            if full == prefix or full.startswith(prefix + "."):
                self._flag(ERROR, "banned-call", reason, node)
                return
        if full.startswith("PIL.Image.") and full.rsplit(".", 1)[-1] in PILLOW_BANNED_MODULE_FUNCS:
            self._flag(ERROR, "pillow-non-io", f"'{full}' performs image processing.", node)
        if full.startswith("PIL.Image.Image.") and full.rsplit(".", 1)[-1] not in PILLOW_ALLOWED_ATTRS:
            self._flag(ERROR, "pillow-non-io", f"'{full}' performs image processing.", node)
        if full.split(".")[0] in BANNED_IMPORTS and full.rsplit(".", 1)[-1] in BANNED_ATTR_CALLS:
            self._flag(ERROR, "banned-call", BANNED_ATTR_CALLS[full.rsplit(".", 1)[-1]], node)

    def visit_Import(self, node):
        for alias in node.names:
            self._check_module_import(alias.name, node)
            self._check_api(alias.name, node)
            bound = alias.asname or alias.name.split(".")[0]
            self.aliases[bound] = alias.name if alias.asname else bound
            self.pil_vars.discard(bound)

    def visit_ImportFrom(self, node):
        module = node.module or ""
        if not node.level:
            self._check_module_import(module, node)
        for alias in node.names:
            bound = alias.asname or alias.name
            full = f"{module}.{alias.name}" if not node.level else ""
            self._check_api(full, node)
            self.aliases[bound] = full
            self.pil_vars.discard(bound)

    def visit_Module(self, node):
        # Names the student defines themselves (e.g. a function called `compile`) are not builtins.
        self.defined_names = {
            n.id for n in ast.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)
        } | {
            n.name for n in ast.walk(node) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        } | {n.arg for n in ast.walk(node) if isinstance(n, ast.arg)}
        self.generic_visit(node)

    def visit_Attribute(self, node):
        if node.attr in RED_FLAG_ATTRS:
            self._flag(ERROR, "introspection", f"'.{node.attr}' reaches behind library functions.", node)
        elif isinstance(node.value, ast.Attribute) and node.value.attr == "im" and (
            node.attr in PIL_CORE_METHODS or node.attr.startswith("chop_")
        ):
            self._flag(ERROR, "introspection", f"'.im.{node.attr}' calls Pillow's C core.", node)
        elif node.attr == "im" and self._is_pillow(node.value):
            self._flag(ERROR, "introspection", "'.im' exposes Pillow's C core.", node)
        self._check_api(self._qualified(node), node)
        self.generic_visit(node)

    def visit_Name(self, node):
        if node.id in RED_FLAG_ATTRS:
            self._flag(ERROR, "introspection", f"'{node.id}' reaches behind library functions.", node)

    def _check_store_target(self, target):
        if isinstance(target, ast.Name):
            return
        if isinstance(target, ast.Attribute) and self._qualified(target) and not target.attr.isupper():
            self._flag(ERROR, "monkeypatch", f"Assigning '{self._qualified(target)}' modifies a library.", target)
        self.visit(target)

    def _is_pillow(self, node):
        if isinstance(node, ast.Name):
            return node.id in self.pil_vars
        if isinstance(node, ast.Call):
            full = self._qualified(node.func)
            if full.startswith("PIL.Image.") and full.rsplit(".", 1)[-1] in _PIL_CONSTRUCTORS:
                return True
            if isinstance(node.func, ast.Attribute) and node.func.attr in ("copy", "convert"):
                return self._is_pillow(node.func.value)
        return False

    def _assign(self, target, pillow=False, alias=""):
        if isinstance(target, ast.Name):
            self.pil_vars.discard(target.id)
            self.aliases.pop(target.id, None)
            if pillow:
                self.pil_vars.add(target.id)
            if alias:
                self.aliases[target.id] = alias
        elif isinstance(target, (ast.Tuple, ast.List)):
            for item in target.elts:
                self._assign(item)

    def visit_Assign(self, node):
        self.visit(node.value)
        for target in node.targets:
            self._check_store_target(target)
        pillow, alias = self._is_pillow(node.value), self._qualified(node.value)
        for target in node.targets:
            self._assign(target, pillow, alias)

    def visit_AnnAssign(self, node):
        if node.value:
            self.visit(node.value)
        self._check_store_target(node.target)
        self._assign(node.target, self._is_pillow(node.value), self._qualified(node.value))

    def visit_With(self, node):
        for item in node.items:
            self.visit(item.context_expr)
            self._assign(item.optional_vars, self._is_pillow(item.context_expr))
        for statement in node.body:
            self.visit(statement)

    visit_AsyncWith = visit_With

    def visit_For(self, node):
        self.visit(node.iter)
        self._assign(node.target)
        aliases, pillow = self.aliases.copy(), self.pil_vars.copy()
        for statement in node.body:
            self.visit(statement)
        # A loop can execute zero times, so retain only agreed provenance.
        self.aliases = {k: v for k, v in self.aliases.items() if aliases.get(k) == v}
        self.pil_vars &= pillow
        for statement in node.orelse:
            self.visit(statement)

    visit_AsyncFor = visit_For

    def _visit_comprehension(self, node):
        aliases, pillow = self.aliases, self.pil_vars
        self.aliases, self.pil_vars = aliases.copy(), pillow.copy()
        for generator in node.generators:
            self.visit(generator.iter)
            self._assign(generator.target)
            for condition in generator.ifs:
                self.visit(condition)
        if isinstance(node, ast.DictComp):
            self.visit(node.key)
            self.visit(node.value)
        else:
            self.visit(node.elt)
        self.aliases, self.pil_vars = aliases, pillow

    visit_ListComp = _visit_comprehension
    visit_SetComp = _visit_comprehension
    visit_DictComp = _visit_comprehension
    visit_GeneratorExp = _visit_comprehension

    def visit_FunctionDef(self, node):
        for value in node.decorator_list + node.args.defaults + [v for v in node.args.kw_defaults if v]:
            self.visit(value)
        aliases, pillow = self.aliases, self.pil_vars
        self.aliases, self.pil_vars = aliases.copy(), pillow.copy()
        # Local bindings hide outer names throughout the function.
        for child in ast.walk(node):
            if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Store):
                self._assign(child)
            if isinstance(child, ast.arg):
                self._assign(ast.Name(id=child.arg))
        for statement in node.body:
            self.visit(statement)
        self.aliases, self.pil_vars = aliases, pillow
        self._assign(ast.Name(id=node.name))

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ClassDef(self, node):
        aliases, pillow = self.aliases, self.pil_vars
        self.aliases, self.pil_vars = aliases.copy(), pillow.copy()
        self.generic_visit(node)
        self.aliases, self.pil_vars = aliases, pillow
        self._assign(ast.Name(id=node.name))

    def visit_If(self, node):
        self.visit(node.test)
        aliases, pillow = self.aliases.copy(), self.pil_vars.copy()
        for statement in node.body:
            self.visit(statement)
        body_aliases, body_pillow = self.aliases, self.pil_vars
        self.aliases, self.pil_vars = aliases, pillow
        for statement in node.orelse:
            self.visit(statement)
        self.aliases = {k: v for k, v in self.aliases.items() if body_aliases.get(k) == v}
        self.pil_vars &= body_pillow

    def _check_attribute_builtin(self, node):
        func, args = node.func.id, node.args
        target = self._qualified(args[0])
        name = args[1] if len(args) > 1 else None
        literal = name.value if isinstance(name, ast.Constant) and isinstance(name.value, str) else None
        if func in ("setattr", "delattr") and (target or self._is_pillow(args[0])):
            self._flag(ERROR, "monkeypatch", f"{func}() on '{target or 'a Pillow image'}' modifies a library.", node)
        elif literal is not None:
            if target:
                self._check_api(f"{target}.{literal}", node)
            if literal == "im" and self._is_pillow(args[0]):
                self._flag(ERROR, "introspection", "'.im' exposes Pillow's C core.", node)
        elif target:
            self._flag(ERROR, "dynamic-attribute", f"{func}() with a computed name on '{target}' hides which API is used.", node)

    def visit_Call(self, node):
        full = self._qualified(node.func)
        if isinstance(node.func, ast.Name):
            self._check_api(full, node)
            if node.func.id == "input" and not full:
                self._flag(ERROR, "interactive-input", "Use CLI arguments instead of input().", node)
            builtin = not full and node.func.id not in getattr(self, "defined_names", ())
            if builtin and node.func.id in RESTRICTED_BUILTINS:
                self._flag(ERROR, "restricted-api", f"'{node.func.id}()' executes code dynamically.", node)
            if builtin and node.func.id in ("getattr", "hasattr", "setattr", "delattr") and node.args:
                self._check_attribute_builtin(node)
        if full in ("matplotlib.pyplot.show", "matplotlib.pylab.show"):
            self._flag(WARNING, "plt-show", "Save report figures with savefig().", node)
        for keyword in node.keywords:
            if keyword.arg in FFMPEG_KEYWORDS:
                self._flag(ERROR, "ffmpeg-filter", f"'{keyword.arg}=' passes processing options to ffmpeg/plugins.", node)
        if isinstance(node.func, ast.Attribute) and self._is_pillow(node.func.value):
            if node.func.attr not in PILLOW_ALLOWED_ATTRS:
                self._flag(ERROR, "pillow-non-io", f"Pillow '{node.func.attr}' performs image processing.", node)
            elif node.func.attr == "convert":
                mode = node.args[0] if node.args else next((k.value for k in node.keywords if k.arg == "mode"), None)
                extra = len(node.args) > 1 or any(k.arg != "mode" for k in node.keywords)
                if extra or not isinstance(mode, ast.Constant) or mode.value not in PILLOW_CONVERT_MODES:
                    self._flag(ERROR, "pillow-non-io", "Pillow convert() is limited to 'L', 'RGB' or 'RGBA' decoding.", node)
        self.generic_visit(node)

    def visit_Constant(self, node):
        if not isinstance(node.value, str):
            return
        if _ABS_PATH_RE.match(node.value):
            self._flag(ERROR, "hardcoded-path", "Use input_dir and output_dir instead of local absolute paths.", node)
        if node.value in RED_FLAG_ATTRS:
            self._flag(ERROR, "introspection", f"'{node.value}' reaches behind library functions.", node)
        if "library_usage" in node.value or "CS270_AUDIT_REPORT" in node.value:
            self._flag(ERROR, "audit-tamper", "The runtime audit report belongs to the course checker.", node)


def _python_sources(root: Path) -> list[Path]:
    sources = []
    for directory, dirs, files in os.walk(root, followlinks=False):
        here = Path(directory)
        dirs[:] = sorted(d for d in dirs if d not in IGNORED_DIRS and not (here == root and d in ("input", "output")))
        sources.extend(
            here / name for name in sorted(files)
            if name.endswith(".py") and not _is_os_junk(name) and not (here / name).is_symlink()
        )
    return sources


def check_static_ast(root: Path, report: VerificationReport) -> None:
    report.stages["static"] = "passed"
    sources = _python_sources(root)
    # Any module in the submission counts as local, including ones imported via sys.path tweaks.
    local_mods = {p.stem for p in sources} | {
        p.relative_to(root).parts[0] for p in sources if len(p.relative_to(root).parts) > 1
    }
    local_mods -= ALLOWED_TOP_IMPORTS | STDLIB_MODULES | set(BANNED_IMPORTS)
    for path in sources:
        relative = path.relative_to(root)
        if relative.as_posix() in ("verify_submission.py", "cs270_io.py"):
            continue
        source = path.read_text(encoding="utf-8-sig", errors="replace")
        source_lines = source.splitlines()
        report.files_scanned += 1
        report.lines_scanned += source.count("\n") + 1
        try:
            tree = ast.parse(source, filename=str(relative))
        except (SyntaxError, ValueError, RecursionError) as exc:
            lineno = getattr(exc, "lineno", 0) or 0
            snippet = source_lines[lineno - 1].strip()[:120] if 1 <= lineno <= len(source_lines) else ""
            report.add("static", ERROR, "syntax-error", str(exc), str(relative), lineno, snippet=snippet)
            continue
        try:
            _ASTComplianceVisitor(relative.as_posix(), local_mods, report, source_lines=source_lines).visit(tree)
        except RecursionError:
            report.add("static", ERROR, "source-complexity", "Split deeply nested expressions into smaller steps.", str(relative))


# ----------------------------------------------------------------------------------
# Stage 4: Runtime Execution & Output Check (input -> output)
# ----------------------------------------------------------------------------------


MAX_JSON_BYTES = 1024 * 1024
MAX_LOG_BYTES = 1024 * 1024


def _load_json_object(path: Path) -> dict:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"{path.name} must be a regular file.")
    with path.open("rb") as stream:
        data = stream.read(MAX_JSON_BYTES + 1)
    if len(data) > MAX_JSON_BYTES:
        raise ValueError(f"{path.name} exceeds 1 MiB.")
    def reject_constant(value):
        raise ValueError(f"Non-finite JSON value {value}.")
    payload = json.loads(data.decode("utf-8"), parse_constant=reject_constant)
    if not isinstance(payload, dict):
        raise ValueError(f"{path.name} must contain a JSON object.")
    # The decoder can produce infinity from a finite-looking exponent such as 1e999.
    json.dumps(payload, allow_nan=False)
    return payload


def validate_outputs(output_dir: Path, project: int | None, report: VerificationReport) -> None:
    """Check runtime observations and actual files, independent of project accuracy."""
    report.output_files = []
    if output_dir.is_symlink() or not output_dir.is_dir():
        report.add("smoke", ERROR, "invalid-output-directory", "Output must be a regular directory.")
        return
    try:
        audit = _load_json_object(output_dir / "library_usage.json")
        violations = audit.get("violations")
        if audit.get("guard_installed") is not True or not isinstance(violations, list):
            raise ValueError("Runtime checker initialization or violations list is missing.")
        if not isinstance(audit.get("allowed_api_calls"), dict) or type(audit.get("pillow_io_only")) is not bool:
            raise ValueError("Invalid runtime audit fields.")
        if any(type(count) is not int or count < 0 for count in audit["allowed_api_calls"].values()):
            raise ValueError("Runtime call counts must be nonnegative integers.")
        if audit["pillow_io_only"] != (not violations):
            raise ValueError("Runtime audit fields disagree.")
        for violation in violations:
            if not isinstance(violation, dict) or not isinstance(violation.get("api"), str):
                raise ValueError("Invalid runtime observation.")
            report.add("smoke", ERROR, "runtime-policy-violation", f"Runtime checker reported {violation['api']}.")
    except (OSError, ValueError, UnicodeError, RecursionError) as exc:
        report.add("smoke", ERROR, "invalid-audit-json", str(exc), "library_usage.json")

    from PIL import Image
    image_extensions = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp", ".ppm", ".pgm", ".gif"}
    def walk_error(error):
        raise error
    try:
        for directory, dirs, files in os.walk(output_dir, followlinks=False, onerror=walk_error):
            dirs[:] = sorted(name for name in dirs if not name.startswith(".") and not (Path(directory) / name).is_symlink())
            for name in sorted(files):
                path = Path(directory) / name
                if name.startswith(".") or name == "library_usage.json":
                    continue
                info = path.lstat()
                if not stat.S_ISREG(info.st_mode):
                    continue
                relative = path.relative_to(output_dir).as_posix()
                entry = {"path": relative, "size_bytes": info.st_size}
                if path.suffix.lower() in image_extensions:
                    try:
                        with Image.open(path) as image:
                            image.verify()
                        with Image.open(path) as image:
                            image.load()
                            if image.width <= 0 or image.height <= 0:
                                raise ValueError("Image dimensions must be positive.")
                            entry.update(width=image.width, height=image.height)
                    except (OSError, ValueError, SyntaxError, EOFError, Image.DecompressionBombError) as exc:
                        report.add("smoke", ERROR, "invalid-output-image", f"Image does not decode cleanly: {exc}", relative)
                if info.st_size > 0:
                    report.output_files.append(entry)
    except OSError as exc:
        report.add("smoke", ERROR, "output-inspection", str(exc))
    report.output_files.sort(key=lambda entry: entry["path"])
    if not report.output_files:
        report.add("smoke", ERROR, "missing-output", "Write at least one non-empty output file; library_usage.json, hidden paths and links do not count.")


def make_smoke_fixture(directory: Path, project: int) -> None:
    """Seed starter examples and test fixtures; verification uses submitted data."""
    import numpy as np
    from PIL import Image
    directory.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(270)
    scene = rng.integers(0, 256, (128, 256, 3), dtype=np.uint8)
    def save(name, array):
        path = directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.fromarray(array).save(path)
    if project == 6:
        import imageio.v3 as iio
        frames = np.zeros((4, 64, 64, 3), dtype=np.uint8)
        for index in range(4):
            frames[index, 16:32, 16 + index:32 + index] = scene[:16, :16]
        iio.imwrite(directory / "crosswalk.avi", frames, plugin="FFMPEG", fps=5, codec="ffv1", macro_block_size=1)
        (directory / "crosswalk.csv").write_text("".join(f"{16+i},16,16,16\n" for i in range(4)), encoding="utf-8")
    elif project == 3:
        for group in range(3):
            for index in range(10):
                save(f"scene_{group + 1}/sample_{index:02}.png", np.roll(scene, group * 9, axis=0)[:, index * 8:index * 8 + 128])
    elif project == 4:
        reference = scene[:, :128]
        shadow = reference.copy()
        shadow[:, 32:80] //= 2
        save("input/sample_00.png", shadow)
        save("ground_truth/sample_00.png", reference)
    elif project == 1:
        plate = np.full((128, 128, 3), 220, dtype=np.uint8)
        for x in range(25, 105, 16):
            plate[44:84, x:x + 6] = 20
        save("sample_00.png", plate)
    elif project == 5:
        underwater = scene[:, :128].astype(np.float64) * [0.2, 0.65, 0.8] + [0, 35, 45]
        save("sample_00.png", np.clip(underwater, 0, 255).astype(np.uint8))
        save("sample_01.png", np.clip(underwater * 0.7, 0, 255).astype(np.uint8))
    else:
        save("sample_00.png", scene[:, :128])
        save("sample_01.png", scene[:, 32:160])


def _stop_process_group(proc):
    if os.name == "posix":
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    elif proc.poll() is None:
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, timeout=10)
        proc.kill()


def run_project(root: Path, project: int | None, input_dir: Path, output_dir: Path,
                timeout_sec: int | None, report: VerificationReport) -> dict:
    """Run an attempt with explicit course bootstrap, bounded logs and process cleanup."""
    root, input_dir, output_dir = root.resolve(), input_dir.resolve(), output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    report.stages["smoke"] = "passed"
    report.smoke_test_ran = True
    started = time.monotonic()
    result = {"exit_code": 1, "timed_out": False, "wall_seconds": 0.0, "stdout": "", "stderr": ""}
    official = Path(__file__).resolve().with_name("cs270_io.py")
    try:
        if timeout_sec is not None and timeout_sec <= 0:
            raise ValueError("Timeout must be positive.")
        if any(output_dir.iterdir()):
            raise ValueError("Each attempt requires an empty output directory.")
        with tempfile.TemporaryDirectory(prefix="cs270_runtime_") as runtime_tmp:
            runtime_dir = Path(runtime_tmp).resolve()
            runtime_dir.chmod(0o755)
            course_module = runtime_dir / "course_io.py"
            shutil.copyfile(official, course_module)
            course_module.chmod(0o444)
            state_dir = runtime_dir / "state"
            state_dir.mkdir()
            env = {key: os.environ[key] for key in ("PATH", "SYSTEMROOT", "WINDIR") if key in os.environ}
            env.update(HOME=str(state_dir), TMPDIR=str(state_dir), TEMP=str(state_dir),
                       TMP=str(state_dir), MPLCONFIGDIR=str(state_dir / "mpl"),
                       XDG_CACHE_HOME=str(state_dir / "cache"), MPLBACKEND="Agg",
                       PYTHONDONTWRITEBYTECODE="1", PYTHONHASHSEED="0",
                       CS270_AUDIT_REPORT=str(output_dir / "library_usage.json"))
            # -I excludes submission paths and startup environment overrides. Load course
            # code before adding the student's modules and invoking its ordinary CLI.
            bootstrap = (
                "import importlib.util,sys,runpy\n"
                f"spec=importlib.util.spec_from_file_location('cs270_io', {str(course_module)!r})\n"
                "module=importlib.util.module_from_spec(spec)\n"
                "sys.modules['cs270_io']=module\n"
                "spec.loader.exec_module(module)\n"
                "if not module._GUARD_INSTALLED: raise RuntimeError('Course checker did not initialize')\n"
                f"sys.path.insert(0,{str(root)!r})\n"
                f"sys.argv={[str(root / 'main.py'), '--ta-input', str(input_dir), '--ta-output', str(output_dir)]!r}\n"
                f"runpy.run_path({str(root / 'main.py')!r},run_name='__main__')\n"
            )
            with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
                proc = subprocess.Popen([sys.executable, "-I", "-B", "-c", bootstrap],
                                        cwd=root, env=env, stdout=stdout, stderr=stderr,
                                        start_new_session=(os.name == "posix"),
                                        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0)
                try:
                    while proc.poll() is None:
                        if timeout_sec is not None and time.monotonic() - started > timeout_sec:
                            result["timed_out"] = True
                            report.add("smoke", ERROR, "smoke-timeout", f"Execution exceeded {timeout_sec} seconds.")
                            break
                        if os.fstat(stdout.fileno()).st_size + os.fstat(stderr.fileno()).st_size > MAX_LOG_BYTES:
                            report.add("smoke", ERROR, "output-limit", "Execution output exceeds 1 MiB.")
                            break
                        try:
                            proc.wait(timeout=0.05)
                        except subprocess.TimeoutExpired:
                            continue
                finally:
                    _stop_process_group(proc)
                    proc.wait()
                result["exit_code"] = 124 if result["timed_out"] else proc.returncode
                stdout.seek(0)
                stderr.seek(0)
                result["stdout"] = stdout.read(MAX_LOG_BYTES).decode("utf-8", errors="replace")
                result["stderr"] = stderr.read(MAX_LOG_BYTES).decode("utf-8", errors="replace")
                if os.fstat(stdout.fileno()).st_size + os.fstat(stderr.fileno()).st_size > MAX_LOG_BYTES:
                    report.add("smoke", ERROR, "output-limit", "Execution output exceeds 1 MiB.")
        if result["exit_code"] != 0:
            detail = (result["stderr"] or result["stdout"])[-2000:]
            report.add("smoke", ERROR, "smoke-exit-nonzero", f"main.py exited {result['exit_code']}. {detail}")
        validate_outputs(output_dir, project, report)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        report.add("smoke", ERROR, "execution-error", str(exc))
        result["stderr"] = str(exc)
    result["wall_seconds"] = round(time.monotonic() - started, 3)
    return result


def run_smoke_test(root: Path, project: int | None, timeout_sec: int | None,
                   report: VerificationReport, output_dir: Path | None = None) -> None:
    with tempfile.TemporaryDirectory(prefix="cs270_verify_") as tmp:
        base = Path(tmp)
        base.chmod(0o755)
        input_dir, output_dir = base / "input", output_dir or base / "output"
        try:
            stage_input_directory(root / "input", input_dir)
            run_project(root, project, input_dir, output_dir, timeout_sec, report)
        except (OSError, ValueError) as exc:
            report.add("smoke", ERROR, "input-staging", f"Could not stage input/: {exc}", "input")
        finally:
            restore_directory_permissions(input_dir)


def submission_files(root: Path) -> list[tuple[str, Path]]:
    """The code package: everything except data, outputs, environments, caches and OS clutter.

    Gradescope receives exactly these files; EPAN receives them plus input/.
    """
    root = root.resolve()
    root_excluded = {"input", "output", "venv", "env"} | IGNORED_DIRS | CACHE_DIRS
    entries: list[tuple[str, Path]] = []
    for directory, dirs, files in os.walk(root, followlinks=False):
        cur = Path(directory)
        skip = root_excluded if cur == root else IGNORED_DIRS | CACHE_DIRS
        dirs[:] = sorted(d for d in dirs if d not in skip and not (cur / d).is_symlink())
        for name in sorted(files):
            path = cur / name
            if _is_os_junk(name) or name == ".gitkeep":
                continue
            if cur == root and (name in LOCAL_ARCHIVES or (name.startswith(".submission_") and name.endswith(".zip.tmp"))):
                continue
            if stat.S_ISREG(path.lstat().st_mode):
                entries.append((path.relative_to(root).as_posix(), path))
    entries.sort(key=lambda item: item[0])
    return entries


def submission_fingerprint(root: Path) -> str:
    """Short hash of the code package, shown on Gradescope and recomputed by TAs from the EPAN copy."""
    digest = hashlib.sha256()
    for arcname, path in submission_files(root):
        digest.update(arcname.encode("utf-8") + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()[:12]


def _write_zip(dest: Path, entries: list[tuple[str, Path]]) -> int:
    fd, tmp_name = tempfile.mkstemp(prefix=".submission_", suffix=".zip.tmp", dir=str(dest.parent))
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for arcname, src_path in entries:
                # Images and videos are already compressed; storing them keeps large datasets fast to pack.
                zf.write(src_path, arcname=arcname,
                         compress_type=zipfile.ZIP_STORED if arcname.startswith("input/") else None)
        os.replace(tmp_path, dest)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    return len(entries)


def build_submission_archives(root: Path) -> dict[str, tuple[Path, int]]:
    """Build the Gradescope archive (code + report) and the EPAN archive (same files + input/)."""
    root = root.resolve()
    code = submission_files(root)
    data = sorted(
        (f"input/{path.relative_to(root / 'input').as_posix()}", path)
        for path in _regular_input_files(root / "input")
        if path.name != ".gitkeep" and not _is_os_junk(path.name)
    )
    return {
        name: (root / name, _write_zip(root / name, entries))
        for name, entries in ((ARCHIVE_GRADESCOPE, code), (ARCHIVE_EPAN, code + data))
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CS270 Frozen Submission Verification Script")
    parser.add_argument("path", nargs="?", default=".", help="Path to submission directory (default: current directory)")
    parser.add_argument("--zip", action="store_true",
                        help="After all checks pass, build submission_gradescope.zip (Gradescope) and submission_epan.zip (EPAN)")
    parser.add_argument("--project", type=int, choices=[1, 2, 3, 4, 5, 6], help=argparse.SUPPRESS)
    parser.add_argument("--no-smoke", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--skip-input", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--official-dir", type=Path, default=None, help=argparse.SUPPRESS)
    parser.add_argument("--timeout", type=int, default=None, help=argparse.SUPPRESS)
    parser.add_argument("--strict", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--json", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--require-report", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--ta-output", type=Path, default=None, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.timeout is not None and args.timeout <= 0:
        parser.error("--timeout must be positive")
    if args.zip and (args.no_smoke or args.skip_input):
        parser.error("--zip requires running the full local verification")

    target = Path(args.path).resolve()
    report = VerificationReport(project=args.project)

    check_environment(report)
    check_structure_and_hygiene(
        target, report, require_input=not args.skip_input, require_report=args.zip or args.require_report,
    )
    if target.is_dir() and not target.is_symlink() and report.stages["structure"] == "passed":
        report.fingerprint = submission_fingerprint(target)
        if report.language == "matlab":
            for stage in ("version", "integrity", "static", "smoke"):
                report.stages[stage] = "not-applicable"
        else:
            check_kit_version(target, report, official_dir=args.official_dir)
            if report.stages["version"] == "passed":
                check_official_integrity(target, report, official_dir=args.official_dir)
            check_static_ast(target, report)
            if not args.no_smoke and not report.errors:
                run_smoke_test(target, args.project, args.timeout, report, output_dir=args.ta_output)

    failed = len(report.errors) > 0 or (args.strict and len(report.warnings) > 0)
    archives: dict[str, tuple[Path, int]] = {}
    stale_removed = False
    if args.zip:
        if failed:
            for name in (ARCHIVE_GRADESCOPE, ARCHIVE_EPAN):
                existing_zip = target / name
                if not existing_zip.is_symlink() and existing_zip.is_file():
                    existing_zip.unlink(missing_ok=True)
                    stale_removed = True
        else:
            archives = build_submission_archives(target)

    if args.json:
        out = report.to_dict()
        out["failed"] = failed
        out["archives"] = {name: {"path": str(path), "files": count} for name, (path, count) in archives.items()}
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return 1 if failed else 0

    print("=" * 76)
    proj_str = PROJECT_TITLES.get(args.project, f"Project {args.project or 'Unspecified'}")
    print(f"CS270 Submission Verifier (Kit {KIT_VERSION} / {POLICY_VERSION}) — {proj_str}")
    print(f"Target : {target}")
    print(f"Language: {'MATLAB (Python kit checks not applicable)' if report.language == 'matlab' else 'Python'}")
    print("=" * 76)
    print(f"  [1/6] Environment Check        : Python {sys.version.split()[0]}")
    print(f"  [2/6] Structure & Hygiene      : {report.stages['structure']}")
    print(f"  [3/6] Starter Kit Version      : {KIT_VERSION} ({report.stages['version']})")
    print(f"  [4/6] Official Script Integrity: {report.stages['integrity']}")
    print(f"  [5/6] Static AST Compliance    : Scanned {report.files_scanned} file(s), {report.lines_scanned} line(s) ({report.stages['static']})")
    print(f"  [6/6] Runtime Execution & Output Check (input -> output): {report.stages['smoke']}")
    if report.output_files:
        print("  Generated output files:")
        for entry in report.output_files:
            dimensions = f", {entry['width']} x {entry['height']}" if "width" in entry else ""
            print(f"    {entry['path']} ({entry['size_bytes']} bytes{dimensions})")
    print("-" * 76)

    if report.errors:
        print(f"\n{len(report.errors)} ERROR(S) FOUND (must be fixed before submission):\n")
        for idx, f in enumerate(report.errors, start=1):
            print(f.format_block(idx))
            print()
    if report.warnings:
        print(f"\n{len(report.warnings)} WARNING(S) FOUND (review before submission):\n")
        for idx, f in enumerate(report.warnings, start=1):
            print(f.format_block(idx))
            print()
    if not report.errors and not report.warnings:
        print("\nAll checks passed cleanly with zero errors and zero warnings.")

    print("-" * 76)
    if report.fingerprint:
        print(f"Code fingerprint: {report.fingerprint}  (Gradescope shows the same value for the same code + report)")
    if failed:
        if stale_removed:
            print("Removed outdated submission archives because verification failed.")
        print("VERDICT: FAIL — Do not submit until all errors are resolved.")
        return 1
    if report.stages["smoke"] == "skipped":
        print("VERDICT: PRECHECK PASS — Runtime verification was skipped. Run again without --no-smoke before submitting.")
    elif archives:
        for name, destination in ((ARCHIVE_GRADESCOPE, "Gradescope"), (ARCHIVE_EPAN, "EPAN")):
            path, count = archives[name]
            print(f"Packaged : {path.name} ({count} files, {path.stat().st_size / 1e6:.1f} MB)  ->  upload to {destination}")
        print(f"VERDICT: PASS (0 errors, {len(report.warnings)} warning(s)) — Upload BOTH archives: "
              f"{ARCHIVE_GRADESCOPE} to Gradescope and {ARCHIVE_EPAN} to EPAN.")
    else:
        print(f"VERDICT: PASS (0 errors, {len(report.warnings)} warning(s)) — Run `python verify_submission.py --zip` "
              "to build the Gradescope and EPAN archives.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
