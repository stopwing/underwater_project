# Part C 评价与复现

在套件目录使用 Python 3.12 或更高版本的独立环境。第二行会刷新本地 A 的输出，包括记录耗时的 JSON。保留原有文件时可将第二行换为 `python -B main.py --ta-output ../local_run`。

~~~text
python -m pip install -r requirements.txt
python -B main.py
python -B verify_submission.py
~~~

## 评价范围

原图、白平衡、白平衡后去噪、去噪后 CLAHE 和简化暗通道用同一个 `PartAResult.valid_mask`。原图按文件中的像素顺序读取。img1、img2 使用 alpha > 0 的像素，img3 至 img5 去掉与图像边缘连通的纯黑框。原尺寸浮点结果乘 255 加 0.5 后向下取整，和课程保存函数一致。课程示例图不参与计算。分别汇总全体、课程和拓展图。之前 C 单独试跑的十图版本使用了不同掩膜，统计表不能拼接。

| output/part_c 下的文件 | 用途 |
| --- | --- |
| per_image.csv | 每张图每个阶段的得分、相对原图的差、分项、亮度及过亮过暗占比 |
| summary.csv | 按图等权的均值与得分升降张数 |
| timing.csv | 单次 A 整体耗时含解码，DCP 仅算法耗时，单位毫秒。两列计时范围不同 |
| protocol.json | 增强方法、数据量、掩膜和量化约定 |
| overview.png | 每个场景相对于原图的 UCIQE 差值 |
| images/图像名/ | 去噪中间图、暗通道对照、整图和中心三分之一区域对比 |

UCIQE 采用 [Yang 与 Sowmya 2015](https://doi.org/10.1109/TIP.2015.2491020) 的权重。此实现以 D65 白点计算 CIELAB，L = L*/100，C = hypot(a*, b*)/100，S = C/hypot(C, L)，黑色令 S = 0。Q = 0.4680 × 总体色度标准差 + 0.2745 × 亮度第 99 与第 1 百分位之差 + 0.2576 × 平均饱和度。百分位用线性插值。颜色偏移也可能提高饱和度项，需结合图像判断。

简化暗通道对照参考 [He 等 2009](https://people.csail.mit.edu/kaiming/publications/cvpr09.pdf) 第 4.1、4.3、4.4 节。用 15×15 区域、暗通道最高 0.1% 中 RGB 总和最大的像素估计环境光，ω = 0.95，透射率下限 0.1。省略软抠图和曝光补偿。此项单独使用原图。

## 与 B 对接

请保留 A 的两路浮点输出和 `valid_mask`。建议 B 返回融合图及两张同尺寸的二维非负权重图。C 已有 `c_baselines.direct_blend`，按 [Ancuti 等 2012](https://doi.org/10.1109/CVPR.2012.6247661) 式 (6) 做直接加权。比较多尺度融合时共用相同输入与权重，两个权重同为零时取等权。将实际结果传入 `evaluate_image(..., variants={"direct": direct, "full": full})`，每张图需提供相同的方法。当前不生成模拟融合结果。若要做关闭白平衡的消融，还需增加 A 的开关，并重算候选与权重。

## C 的两张拓展图

| 文件 | 来源和授权 |
| --- | --- |
| extra_C_1_kelp.jpg | NOAA，[Kelp forest-blue](https://commons.wikimedia.org/wiki/File:Kelp_forest-blue.jpg)，公有领域，700 × 468 |
| extra_C_2_cenote.jpg | Biomanu58，[Cenote Dos Ojos](https://commons.wikimedia.org/wiki/File:Cenote_Dos_Ojos.jpg)，[CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/)，1134 × 761 |

两张原图仅改名。洞穴照片的衍生图包含白平衡、去噪、CLAHE 或暗通道处理，对照图含裁剪和标注，按相同的 CC BY-SA 3.0 许可提供。保留原作者、来源、修改说明和许可链接。
