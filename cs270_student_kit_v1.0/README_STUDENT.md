# CS270 (Fall 2026) — Student Project Starter Kit (`v1.0`)

> **Starter Kit Version**: `v1.0` — Check the `VERSION` file in your project root to confirm you are on the latest official kit.

This kit provides the official directory layout, I/O helpers and the pre-submission verifier for **Projects 1–6** in Python.
Teams working in **MATLAB** do not need this kit: follow the MATLAB section of the course submission guide.

**You submit twice, from one command:**

| Platform | Archive | Contents | Purpose |
| :--- | :--- | :--- | :--- |
| **Gradescope** | `submission_gradescope.zip` | code + report PDF | Automatic policy & integrity checks |
| **EPAN** | `submission_epan.zip` | the same code + report PDF **+ all of `input/`** | What TAs run and grade |

`python verify_submission.py --zip` builds both archives at once from the same files, so they always match.

---

## 1. Environment Setup

Use **Python 3.12 or newer** in a clean virtual environment and install the 6 official course packages:

```bash
python3 -m venv .venv
source .venv/bin/activate          # macOS / Linux
# .venv\Scripts\Activate.ps1       # Windows PowerShell
python -m pip install -r requirements.txt
```

---

## 2. Directory Structure & What You Can Modify

```text
cs270_student_kit_v1.0/
├── VERSION                 # [DO NOT MODIFY]   Starter kit version (`v1.0`, verified on Gradescope)
├── input/                  # [ALL YOUR DATA]   Official dataset + data you captured or collected yourselves
├── output/                 # [AUTO-GENERATED]  Your code saves all generated output files here
├── main.py                 # [EDIT Section 1]  Implement run(); DO NOT modify below the divider line
├── your_modules/           # [CREATE & EDIT]   Your own .py files or subpackages
├── report.pdf              # [ADD]             Your project report (any file name, PDF, top level)
├── DECLARATION.md          # [EDIT]            Names, student IDs, implemented components
├── PYTHON_POLICY.md        # [READ ONLY]       Library & function whitelist/prohibition rules
├── requirements.txt        # [DO NOT MODIFY]   Official pinned dependency list
├── cs270_io.py             # [DO NOT MODIFY]   Official image/video I/O helpers & runtime checker
└── verify_submission.py    # [DO NOT MODIFY]   Official submission verifier
```

| Path | Can I Modify It? | Purpose & Requirements |
| :--- | :---: | :--- |
| **`./input/`** | **Yes (data only)** | Put **all** the data your code needs here: the official dataset **and** anything you captured or collected yourselves (Project 3 photo sets, Project 5 extra images, Project 6 recordings, extra Project 4 images). `main.py` must process it from `./input/`. It goes to **EPAN only**. Data files only (images, videos, CSV/text): no scripts, executables, or archives (extract `.zip` datasets). Trim or downscale very large phone videos. |
| **`./output/`** | **Auto-generated** | Your code writes all generated images, plots, videos and text results here. Not submitted: TAs regenerate it. |
| **`main.py` (Section 1)** | **Yes (`run()` only)** | Import your modules and run your pipeline inside `run(input_dir, output_dir)`. **Do not modify anything from `# DO NOT MODIFY BELOW THIS LINE` onward.** |
| **Your `.py` modules** | **Yes** | Organise your code freely (`filters.py`, `src/stitcher.py`, ...). Notebooks (`.ipynb`) are not accepted: move the code you need into `.py` files. |
| **Report PDF** | **Yes** | Required. Put it at the top level, next to `main.py`. It is included in both archives. |
| **`DECLARATION.md`** | **Yes** | Complete the placeholders before submitting. |
| **`PYTHON_POLICY.md`** | **No** | Read-only reference document listing allowed vs. prohibited packages and functions. |
| **`VERSION`**, **`verify_submission.py`**, **`cs270_io.py`**, **`requirements.txt`** | **No** | Official course infrastructure. Keep them unmodified: Gradescope compares them with its own copies. |

---

## 3. Daily Development vs. Submission

Run all commands from your project root directory.

### A. Develop and debug → `python main.py`
Runs `run()` in `main.py`, reading `./input/` and writing `./output/`.

### B. Check your work → `python verify_submission.py`
Runs all **6 verification stages** locally:
1. **Environment**: Python ≥ 3.12 and the 6 packages in `requirements.txt`.
2. **Structure & Hygiene**: `main.py`, data in `./input/`, report PDF present, no binaries, weights, archives, notebooks or compiled code.
3. **Starter Kit Version**: `VERSION` and `verify_submission.py` are from kit `v1.0`.
4. **Official Script Integrity**: official files and the `main.py` footer are unmodified; `run(input_dir, output_dir)` exists.
5. **Static Compliance**: every `.py` file uses only allowed libraries and functions (see **[PYTHON_POLICY.md](./PYTHON_POLICY.md)**).
6. **Runtime Execution & Output Check**: runs `main.py` on a read-only copy of `./input/` with the runtime checker active and checks that valid output files are produced.

Gradescope runs stages 1–5 on its own trusted copy of the verifier. TAs run all 6 stages offline on your EPAN archive.

### C. Package → `python verify_submission.py --zip`
Runs all 6 stages and, if they pass, builds:
- **`submission_gradescope.zip`** → upload to **Gradescope**
- **`submission_epan.zip`** → upload to **EPAN**

It also prints a **code fingerprint** (12 characters). Gradescope prints the same value for the same code and report. TAs compare it with your EPAN archive, so **always rebuild and re-upload both archives together**.

---

## 4. Common Error Codes & How to Fix Them

| Code | Stage | What It Means | How to Fix It |
| :--- | :---: | :--- | :--- |
| `outdated-kit-version` / `missing-kit-version` | version | Old or missing kit files. | Download kit `v1.0`, copy your modules, Section 1 of `main.py` and your report into it. |
| `missing-official-file` / `modified-official-file` | integrity | An official file was edited or omitted. | Restore the original file from the kit. |
| `modified-main-wrapper` / `invalid-run-entrypoint` | integrity | The bottom of `main.py` was changed, or `run(input_dir, output_dir)` is missing. | Restore the footer; keep `def run(input_dir, output_dir)` in Section 1. |
| `missing-report` / `invalid-report` | structure | No valid report PDF at the top level. | Export your report as PDF and place it next to `main.py`. |
| `forbidden-artifact` | structure | Binaries, weights, `.pyc`, `.zip`, `.ipynb` or other unreadable code. | Remove the file (move notebook code into `.py` modules). |
| `module-name-conflict` | structure | Your file or package shadows a standard/course module (e.g. `random.py`). | Rename it. |
| `banned-import` / `unapproved-import` / `scipy-restricted` | static | Prohibited or non-whitelisted package or SciPy function. | Implement it in NumPy. See **[PYTHON_POLICY.md](./PYTHON_POLICY.md)**. |
| `pillow-non-io` / `banned-call` | static | Pillow/matplotlib/ffmpeg processing instead of I/O. | Load with Pillow or `cs270_io`, process in NumPy. |
| `restricted-api` / `private-api` / `introspection` / `dynamic-attribute` / `monkeypatch` / `ffmpeg-filter` / `audit-tamper` | static | Dynamic execution, process spawning, private library internals, reaching behind library functions, or modifying libraries. | Use plain imports and public functions. Code written to get around the checker is treated as academic misconduct. |
| `hardcoded-path` | static | A personal path such as `/Users/alice/...`. | Use `input_dir` / `output_dir`. |
| `runtime-policy-violation` | smoke | A prohibited call happened while running (even inside `try/except`). | Replace it with NumPy code. |
| `missing-output` / `invalid-output-image` | smoke | No output files, or a corrupted image. | Make `run()` save at least one valid file into `output_dir`. |

---

## 5. Submission Checklist

1. Put **all** data your code needs in `./input/` (official + your own) and check that `python main.py` reproduces your report's results.
2. Put your **report PDF** at the top level and fill in `DECLARATION.md`.
3. Run `python verify_submission.py --zip` and confirm `VERDICT: PASS`.
4. Upload **`submission_gradescope.zip` to Gradescope** and check that it passes (5.0 / 5.0) and shows your fingerprint.
5. Upload **`submission_epan.zip` to EPAN**. This is the copy TAs run and grade.
6. If you change anything, repeat steps 3–5: **both** uploads must come from the same `--zip` run.
