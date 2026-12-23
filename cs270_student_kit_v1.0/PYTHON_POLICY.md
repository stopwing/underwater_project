# CS270 (Fall 2026) — Python Library & Function Policy (`v1.0`)

> **Starter Kit Version**: `v1.0` (matches the `VERSION` file in your project root)

## Core Principle

In **CS270: Digital Image Processing**, you are allowed to use standard Python utilities for **file I/O, array containers, dense & sparse linear algebra, FFT/DCT/DST, and figure plotting**, but **all image processing and computer vision algorithms must be implemented by your team in NumPy**.

Calling high-level library functions that directly perform filtering, morphology, feature detection, geometric warping, stitching, shadow removal, enhancement, or optical flow is strictly prohibited and will be flagged by both `verify_submission.py` and the Gradescope Autograder.

---

## 1. Whitelisted Packages & Function-Level Boundaries

Only the **6 third-party packages** pinned in `requirements.txt` (plus the Python standard library and your own `.py` modules) may be imported. Because some whitelisted packages (especially **SciPy** and **Pillow**) also contain high-level image processing methods, **function-level boundaries** apply as shown below:

| Package (`requirements.txt`) | Role in CS270 | ✅ Allowed Functions & Modules | ❌ Prohibited Functions / Submodules in This Package |
| :--- | :--- | :--- | :--- |
| **`numpy`** (`2.5.4`) | Core numerical array & matrix computation | • Array creation, indexing, slicing, broadcasting (`np.ndarray`, `np.pad`, `np.meshgrid`, `np.where`, `np.clip`)<br/>• Linear algebra (`np.linalg.svd`, `eigh`, `lstsq`, `solve`, `inv`, `norm`)<br/>• Fourier transforms (`np.fft.fft2`, `ifft2`, `fftshift`, `ifftshift`, `rfft2`) & 1D conv/corr (`np.convolve`, `np.correlate`)<br/>• Random sampling (`np.random.default_rng`) & basic reductions (`sum`, `mean`, `std`, `median`, `percentile`, `histogram`) | *None — all standard NumPy array and math operations are allowed.* |
| **`scipy`** (`1.18.1`) | **Basic convolution & correlation + generic numerics** | • **`scipy.signal`**: `convolve`, `convolve2d`, `fftconvolve`, `oaconvolve`, `correlate`, `correlate2d`<br/>• **`scipy.ndimage`**: `convolve`, `convolve1d`, `correlate`, `correlate1d`<br/>• **Whole modules**: `scipy.fft` (FFT/DCT/DST), `scipy.linalg`, `scipy.sparse`, `scipy.sparse.linalg` (e.g. `spsolve`, `cg` for Poisson blending) | • **All other `scipy.ndimage` / `scipy.signal` functions**: `gaussian_filter`, `median_filter`, `minimum_filter`, `maximum_filter`, `sobel`, `laplace`, `binary_erosion`, `label`, `affine_transform`, `map_coordinates`, `zoom`, `rotate`, `medfilt2d`, `wiener`, `find_peaks`, `windows.*`, etc.<br/>• **All other `scipy` submodules**: `scipy.sparse.csgraph` (connected components), `scipy.spatial` (`cKDTree`, `cdist`), `scipy.optimize`, `scipy.interpolate`, `scipy.stats`, `scipy.cluster`, etc. |
| **`Pillow` / `PIL`** (`12.3.0`) | **File I/O & color mode decoding ONLY** | • Opening & saving files (`Image.open`, `Image.fromarray`, `im.save`)<br/>• Converting image arrays (`np.asarray(im)`, `im.tobytes`, `im.getdata`)<br/>• Basic color mode decoding: only `im.convert("L")`, `im.convert("RGB")`, `im.convert("RGBA")`<br/>• Metadata inspection (`im.size`, `im.mode`, `im.format`, `im.getexif`, `im.getbands`, `im.copy`, `im.close`) | • **Image geometry & resampling**: `im.resize()`, `im.rotate()`, `im.transform()`, `im.crop()`, `im.transpose()`<br/>• **Filtering & enhancement**: `im.filter()`, `im.point()`, `im.quantize()`, `im.histogram()`, `im.entropy()`, `im.paste()`<br/>• **Module-level processing**: `Image.blend()`, `Image.composite()`, `Image.alpha_composite()`, `Image.eval()`, `Image.merge()`<br/>• **Other colour conversions**: `convert("HSV")`, `"LAB"`, `"YCbCr"`, `"P"`, `"1"`, or a `matrix=` (implement them in NumPy)<br/>• **Processing submodules**: `PIL.ImageFilter`, `PIL.ImageOps`, `PIL.ImageEnhance`, `PIL.ImageChops`, `PIL.ImageDraw`, `PIL.ImageStat`, `PIL.ImageMorph`, `PIL.ImageMath`, `PIL.ImageCms`, `PIL.ImageFont`<br/>• **The C core**: `im.im`, `Image.core` |
| **`matplotlib`** (`3.11.2`) | Plotting, report figures & image I/O | • Creating and saving figures (`plt.figure`, `plt.subplots`, `plt.imshow`, `plt.plot`, `plt.scatter`, `plt.bar`, `plt.hist`, `plt.colorbar`, `plt.savefig`, `plt.close`)<br/>• Basic file I/O (`plt.imread`, `plt.imsave`) | • **Interactive GUI blocking calls**: `plt.show()` and `matplotlib.widgets` (grading is headless; always save figures to `./output/` via `plt.savefig()`)<br/>• **Image resampling engines**: `matplotlib.image.resample`, `matplotlib.image.thumbnail`, `matplotlib.tri` interpolators, private modules such as `matplotlib._image` |
| **`imageio`** (`2.38.1`) & **`imageio-ffmpeg`** (`0.6.0`) | Video & image sequence I/O ONLY | • Reading & writing images and `.avi` / `.mp4` videos (`imageio.v3.imread`, `imwrite`, `imiter`, `imopen`, `immeta`)<br/>• Course helper wrappers in `cs270_io.py` (`load_image`, `save_image`, `iter_video`, `read_video`, `write_video`) | • Importing `imageio_ffmpeg` directly<br/>• Passing processing options to ffmpeg/plugins (`output_params=`, `input_params=`, `ffmpeg_params=`, `filter_sequence=`, `filter_graph=`) |
| **Python Standard Library** (`Python >= 3.12`) | General programming & file handling | • `pathlib`, `os.path`, `math`, `cmath`, `csv`, `json`, `itertools`, `functools`, `collections`, `dataclasses`, `typing`, `time`, `argparse` | • **Dynamic execution & process spawning**: `eval()`, `exec()`, `compile()`, `__import__()`, `importlib`, `runpy`, `subprocess`, `os.system()` / `popen` / `exec*` / `spawn*` / `fork`, `ctypes`, `cffi`, `multiprocessing`, `ProcessPoolExecutor` (threads via `ThreadPoolExecutor` are fine)<br/>• **Import-system & introspection access**: `sys.modules`, `sys.meta_path`, `sys._getframe`, `inspect`, `gc.get_referents`/`get_objects`, `atexit`, `builtins` |

> [!IMPORTANT]
> **Transitive Dependencies Are Not Whitelisted**: Installing `matplotlib` or `imageio` may pull in helper packages inside your virtual environment, or your base Conda installation may already contain `cv2` or `skimage`. Do **not** import any package outside the table above—both the static AST checker and the runtime import guard block non-whitelisted imports (and non-whitelisted `scipy` / `PIL` functions) even if they are installed on your machine.

---

## 2. Rules That Apply to All Code

The checkers read every `.py` file in your submission (helper scripts included) and reject:

- **Private internals**: names starting with `_` inside libraries (`scipy.ndimage._filters`, `matplotlib._image`, `PIL._imaging`) and anything in `cs270_io` other than its documented helpers (`load_image`, `load_raw`, `save_image`, `list_images`, `iter_video`, `read_video`, `write_video`).
- **Reaching behind library functions**: `__closure__`, `cell_contents`, `__wrapped__`, `__globals__`, `__code__`, frame attributes (`f_globals`, `f_back`, ...), `getattr()` with a computed name on a library module.
- **Modifying libraries** (monkeypatching): assigning to or `setattr()` on library or `cs270_io` attributes. Upper-case configuration constants such as `PIL.Image.MAX_IMAGE_PIXELS = None` are fine.
- **Touching the runtime audit** (`library_usage.json`, `CS270_AUDIT_REPORT`).
- **Code the checker cannot read**: `.pyc`, `.zip`, `.egg`, `.ipynb`, native binaries, model weights.

Code written to get around these checks is treated as academic misconduct, whether a person or an AI assistant wrote it.

---

## 3. Completely Prohibited Third-Party Packages

Importing, bundling (vendoring), or loading pretrained weights from any of the following packages is strictly forbidden across all projects (P1–P6):

| Category | Prohibited Packages | What You Must Do Instead |
| :--- | :--- | :--- |
| **Computer Vision & Image Processing Suites** | `opencv-python` (`cv2`), `scikit-image` (`skimage`), `SimpleITK`, `itk`, `mahotas`, `vigra`, `pyvips`, `imutils`, `kornia`, `albumentations`, plus all non-conv/corr `scipy` submodules/functions (`scipy.ndimage.gaussian_filter`, `scipy.spatial`, `scipy.optimize`, `scipy.interpolate`, etc.) | Implement your own kernels (Gaussian, Sobel, DoG, etc.) and build filtering, morphology, Canny edges, Harris/SIFT/ORB keypoints, RANSAC, homography/affine warping, Poisson/pyramid blending, and Lucas-Kanade optical flow in **NumPy** (you may call `scipy.signal`/`scipy.ndimage` basic `convolve`/`correlate` with your own explicit kernels). |
| **Deep Learning & Machine Learning Frameworks** | `torch`, `torchvision`, `tensorflow`, `keras`, `jax`, `flax`, `onnxruntime`, `scikit-learn` (`sklearn`), `xgboost`, `lightgbm`, plus any pretrained weight files (`.pt`, `.pth`, `.ckpt`, `.onnx`, `.h5`, `.pb`, `.safetensors`) | Use classical DIP methods implemented in NumPy. If a project involves template matching, PCA/SVM, or clustering (e.g., character recognition in Project 1 or segmentation in Project 4), implement and train it yourself in **NumPy**. |
| **OCR Engines (Project 1)** | `pytesseract`, `easyocr`, `paddleocr`, `mmocr`, `doctr`, `cnocr`, `tesserocr` | Implement plate localization, deskewing, character segmentation, and character recognition yourself in **NumPy**. |
| **JIT Compilers, GPU Arrays & DataFrames** | `numba`, `cupy`, `cython`, `pythran`, `dask`, `pandas`, `polars`, plus compiled native extensions (`.so`, `.dylib`, `.dll`, `.pyd`) | Vectorize your loops using standard **NumPy** array broadcasting and slicing; use Python's built-in `csv` or `json` module for tabular files (such as `crosswalk.csv` in Project 6). |

---

## 4. Quick Code Examples: Prohibited vs. Compliant Usage

### Example 1: Loading an Image and Resizing / Filtering
```python
# ❌ PROHIBITED: Calling Pillow's .resize() or ImageFilter
from PIL import Image, ImageFilter

im = Image.open("./input/plate.png")
im_small = im.resize((256, 128))                       # ❌ Violation: pillow-non-io (Image.resize)
im_blur = im.filter(ImageFilter.GaussianBlur(radius=2)) # ❌ Violation: banned-call (PIL.ImageFilter)
```

```python
# ✅ COMPLIANT: Use Pillow/cs270_io ONLY to load/save; do all processing in NumPy
import numpy as np
from PIL import Image

with Image.open("./input/plate.png") as im:
    img = np.asarray(im.convert("RGB"), dtype=np.float64) / 255.0  # ✅ Allowed I/O + mode conversion

# Implement your own bilinear interpolation & Gaussian convolution in NumPy:
img_small = my_bilinear_resize(img, out_h=128, out_w=256)
img_blur = my_gaussian_blur(img_small, sigma=2.0)

out_u8 = np.clip(img_blur * 255.0 + 0.5, 0, 255).astype(np.uint8)
Image.fromarray(out_u8).save("./output/result.png")                # ✅ Allowed I/O
```

### Example 2: Saving Diagnostic Plots with Matplotlib
```python
# ❌ PROHIBITED: Calling plt.show() blocks headless grading on Gradescope
import matplotlib.pyplot as plt
plt.imshow(img_blur)
plt.show()  # ❌ Warning/Blocks headless execution
```

```python
# ✅ COMPLIANT: Save figures directly to ./output/ and close the figure
import matplotlib.pyplot as plt
fig, ax = plt.subplots(figsize=(6, 4))
ax.imshow(img_blur)
ax.set_title("Filtered Result")
fig.savefig("./output/diagnostic_plot.png", dpi=150, bbox_inches="tight")
plt.close(fig)
```
