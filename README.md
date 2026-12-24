# CS270 Project 5 — 水下图像增强（A 与 C 联调）

现有 8 张课程图和 A、C 各 2 张拓展图。B 的融合方法及另外 2 张拓展图待合入。详见 [C 的复现、结果说明和融合接口](cs270_student_kit_v1.0/README_C.md)。项目源码仅供本组课程作业使用。

## 仓库结构

```text
.
├── README.md
└── cs270_student_kit_v1.0/
    ├── main.py                   # 官方入口（仅修改 Section 1）
    ├── part_a.py                 # 新增：Part A 核心实现
    ├── part_c.py                 # 统一评价与批处理
    ├── c_metrics.py              # sRGB、CIELAB 和 UCIQE
    ├── c_baselines.py            # 简化暗通道与直接加权
    ├── c_plots.py                # 配对图与变化量图
    ├── input/                    # 当前 12 张原图
    ├── output/part_a/            # 两张候选图、掩膜和参数
    └── output/part_c/            # 本地生成的评价结果
```

---

## 1. 算法流程设计

基于 Ancuti et al. (CVPR 2012) §2.1 双输入架构与课程课件（Lecture 03、Lecture 08），使用纯 NumPy 实现，从单张水下图像生成两张同尺寸、`[0, 1]` 浮点 RGB 候选图：

```text
原始水下图像 (RGB / RGBA / Gray)
  ├─ 1. 归一化与有效区域掩膜 (valid_mask)
  │     • 像素归一化至 [0, 1] 浮点 RGB
  │     • 带 Alpha 图（img1, img2）：alpha > 0 为有效区
  │     • 无 Alpha 图（img3–img5）：四边全纯黑且边界 4-连通纯黑占比 ≤ 15% 时排除黑框
  │
  ├─ 2. 限幅灰世界白平衡 ────────────────────────→ 候选图 1 (candidate_1_wb.png)
  │     • 有效区通道均值 μ_c，参考亮度 m = 0.299μ_R + 0.587μ_G + 0.114μ_B
  │     • 增益 g_c = clip(m / max(μ_c, 1e-6), 0.65, 1.35)
  │
  ├─ 3. RGB → HSI（保持 H、S，仅处理强度 I = (R+G+B)/3）
  ├─ 4. 掩膜感知空间双边滤波 (I → J)：5×5 窗口，σ_s = 1.5，σ_r = 0.05，镜像边界
  ├─ 5. 掩膜感知 CLAHE (J → K)：8×8 分块，256 灰度箱，clip_factor = 2，双线性插值
  └─ 6. 保色域 HSI → RGB 重建 ──────────────────→ 候选图 2 (candidate_2_clahe.png)
        • 逆变换前约束 I ≤ I_0 / max(R, G, B)，防止单通道溢出变色
```

---

## 2. Part A 相比官方套件新增与修改的代码

官方自带文件（`VERSION`、`cs270_io.py`、`requirements.txt`、`verify_submission.py`、`PYTHON_POLICY.md`、`README_STUDENT.md`）均未修改。仅做以下两处变动：

- **修改 `cs270_student_kit_v1.0/main.py`**：仅更新 `# 1. Student Entry Point` 中的 `run(input_dir, output_dir)`，遍历 `input/` 并调用 `part_a.process_image` 与 `part_a.save_result`；`# DO NOT MODIFY BELOW THIS LINE` 以下保持原样。
- **新增 `cs270_student_kit_v1.0/part_a.py`**：完整实现 Part A 算法与接口。

### 2.1 对外接口与数据结构

| 接口 / 类型 | 说明 |
| :--- | :--- |
| `PartAResult` | 返回数据结构，含 `candidate_1` / `candidate_2` / `denoised`（`(H, W, 3)`, `float64`, `[0, 1]`）、`valid_mask`（`(H, W)`, `bool`）、`parameters`（`dict`） |
| `process_image(image, *, remove_black_border=None) -> PartAResult` | 支持路径或 NumPy 数组输入，返回完整 `PartAResult`（推荐用于代码联调） |
| `generate_candidates(image, *, remove_black_border=None) -> (c1, c2)` | 直接返回两张候选图 `(candidate_1, candidate_2)` |
| `save_result(output_dir, result) -> None` | 保存两张候选图、`valid_mask.png` 与 `params.json` |

### 2.2 `part_a.py` 内部核心函数

- **读图与掩膜**：`_read_image`、`_normalize_image`、`_boundary_connected`、`_remove_black_border`
- **白平衡与色彩空间**：`_white_balance`、`_rgb_to_hsi`、`_hsi_rgb_coefficients`、`_restore_rgb`
- **滤波与局部增强**：`_bilateral`、`_clip_histogram`、`_tile_neighbors`、`_clahe`

### 2.3 调用方式

**Python 代码直接调用**（在 `cs270_student_kit_v1.0/` 目录下，保留 `float64` 精度）：

```python
from pathlib import Path
from part_a import process_image

res = process_image(Path("input/img1.png"))
c1, c2 = res.candidate_1, res.candidate_2   # (H, W, 3), float64, [0, 1]
mask = res.valid_mask                       # (H, W), bool
params = res.parameters                     # dict
```

**命令行运行**：

```bash
cd cs270_student_kit_v1.0
python -B main.py                                    # 批量处理 ./input -> ./output/part_a/ 和 ./output/part_c/
python -B part_a.py input/img1.png output/debug_img1 # 单图调试
```

**读取磁盘输出**：

```python
import json
from pathlib import Path
import numpy as np
from PIL import Image

folder = Path("output/part_a/img1")
c1 = np.asarray(Image.open(folder / "candidate_1_wb.png"), dtype=np.float64) / 255.0
c2 = np.asarray(Image.open(folder / "candidate_2_clahe.png"), dtype=np.float64) / 255.0
mask = np.asarray(Image.open(folder / "valid_mask.png")) > 0
params = json.loads((folder / "params.json").read_text(encoding="utf-8"))
```

> **联调提示**：`img1`–`img5` 带有透明边或黑框，融合与指标计算请结合 `valid_mask` 排除无效边框像素。

---

## 3. 新增拓展图片

除课程提供的 8 张原图（`img1.png`～`img8.png`）外，在 `cs270_student_kit_v1.0/input/` 中新增 2 张来自 UIEB 数据集的拓展图（以 `extra_A_` 前缀区分）：

| 文件名 | 尺寸 | 场景类型 |
| :--- | :---: | :--- |
| `extra_A_1_clear_coral.png` | `640×480` | 清澈浅海多彩珊瑚 + 阳光焦散（近无色偏对照） |
| `extra_A_2_green_statue.png` | `1200×999` | 重度均匀偏绿雾化水下石雕（强绿偏限幅测试） |

---

## 4. 输出结果与保存位置

A 的输出位于 `cs270_student_kit_v1.0/output/part_a/<图像名>/`。A 最初上传了 10 张图的结果，运行入口后会对所有原图重新生成以下文件。

| 文件 | 格式 | 说明 |
| :--- | :--- | :--- |
| `candidate_1_wb.png` | 8 位 RGB PNG | 候选图 1（限幅灰世界白平衡） |
| `candidate_2_clahe.png` | 8 位 RGB PNG | 候选图 2（HSI 双边滤波 + CLAHE，兼作独立增强基线） |
| `valid_mask.png` | 8 位灰度 PNG | 有效区域掩膜（`255` 有效 / `0` 无效） |
| `params.json` | JSON | 尺寸、有效像素数、白平衡增益、色域限幅比例与运行耗时 |
