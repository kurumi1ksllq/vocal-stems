<!-- SPDX-License-Identifier: LicenseRef-PolyForm-Strict-1.0.0 -->
### Ensemble usage

`ensemble.py` 把多个模型/算法的输出融合成一路。三件套内部的融合也走它
（`svc_common.run_ensemble`），所以这里的 `--type` 选哪个会直接影响成品听感。

参数：

* `--files` - 要融合的音频文件（≥2 个）
* `--type` - 融合算法，见下表。默认 `avg_wave`；**三件套内部默认是 `mag_median_fft`**
* `--weights` - 各文件的权重，个数必须与 `--files` 相同
* `--output` - 输出 wav 路径（默认 `res.wav`）

示例：

```bash
.venv/Scripts/python.exe ensemble.py \
    --files a.wav b.wav --type mag_median_fft --output out.wav
```

> ⚠️ `--type` 在 CLI 里**没有 `choices` 限制**。传错名字不会报错，会一路跑到
> `average_waveforms` 返回 `None`，然后下游写文件时才炸。改这一行前先确认拼写。

### 时域算法（对波形逐采样点运算）

* `avg_wave` - 逐点取平均
* `median_wave` - 逐点取中位
* `min_wave` - 逐点取绝对值最小
* `max_wave` - 逐点取绝对值最大

### 频域算法（对 STFT 频谱图逐像素运算，再逆变换回波形）

* `avg_fft` - 复频谱逐点取平均
* `median_fft` - 复频谱逐点取中位（3 个以上模型才有意义）
* `min_fft` - 复频谱逐点取最小（减弱激进模型的贡献）
* `max_fft` - 复频谱逐点取最大（最激进）

#### ⚠️ 上面这 4 个直接对**复数**做统计，有缺陷

`np.median` 作用在复数上按**实部**排序而不是模；偶数个模型时取中间两个的均值，
会让幅度腰斩 —— 听感上就是细频段「被抹掉了」。

实测（4 模型，16k–20k 频段能量保持率）：

| 算法 | 能量保持率 |
|---|---|
| `median_fft` | 0.851 |
| `mag_median_fft` | **0.963** |

### 幅度/相位分离算法（**本地新增，推荐**）

把幅度和相位拆开处理：幅度取统计量，相位取幅度最大那一路。

* `mag_median_fft` - 幅度取中位，相位取幅度最大那一路。**三件套默认值**
* `mag_avg_fft` - 幅度加权平均，相位取幅度最大那一路

这两种是 `svc_common.FUSE_MODES` 的默认组合（`("mag_median_fft", "mag_avg_fft")`），
新增它们时旧的 8 种行为完全没动，所以 `ensemble.py` 向后兼容。

### 选型建议

* **默认用 `mag_median_fft`**。不要再用 `median_fft` / `avg_fft`。
* 模型质量要接近才有增益。一个明显差的模型会拖低整体。
* 上游作者的经验是 `avg_wave` 在 SDR 上总是最好或持平 —— 但那是针对上游的
  评测集，本地实测 `mag_median_fft` 在高频保持上更稳。
* 同架构模型犯同样的错，融合补不上。`svc_karaoke` 坚持 anvuew(BS) +
  gabox(Mel-Band) 跨架构组合，就是因为同架构（becruily + anvuew）差异达 10.09%。
