<!-- SPDX-License-Identifier: LicenseRef-PolyForm-Strict-1.0.0 -->
# 选型记录：2026-11-17 定稿

本文件记录**已定下的模型组合**，改 STEPS 前先看这里，别凭印象换模型。

## 决策

| 场景 | 模型 | `model_type` | 输出 |
|---|---|---|---|
| **多轨（六轨乐器）** | **BS Roformer SW** | `bs_roformer` | bass / drums / other / vocals / guitar / piano |
| **单轨（只要人声）** | **MelBand RoFormer Kim-FT (unwa)** | `mel_band_roformer` | vocals（+ instrumental 由复数相减得到） |

两者的取舍：多轨要一次出全六条就必然牺牲单轨精度（SW 的 vocals 11.30），
只做人声时 Kim-FT 更高（11.06，专精单目标训练）。**不要指望一个模型同时干两件事。**

## 本机已就位的文件

权重不入库（`.gitignore` 的 `*.ckpt`），配置入 `models/`（结构定义，要入库）。

| 文件 | 大小 | 来源 |
|---|---|---|
| `models/BS-Rofo-SW-Fixed.ckpt` | 699,412,152 B | hf-mirror，sha256 `24e7d35e…5916e` |
| `models/config_bs_roformer_sw6.yaml` | 4,613 B | 同上（`BS-Rofo-SW-Fixed.yaml` 原样） |
| `models/kimmel_unwa_ft2.ckpt` | 913,100,690 B | hf-mirror `pcunwa/Kim-Mel-Band-Roformer-FT` |
| `models/config_mel_band_roformer_kimft.yaml` | 1,722 B | 同上（`config_kimmel_unwa_ft.yaml` 原样） |

下载地址（hf-mirror 直连，国内可用）：

```
https://hf-mirror.com/FractalSurfer/BS-RoFormer-SW-6stem/resolve/main/BS-Rofo-SW-Fixed.ckpt
https://hf-mirror.com/FractalSurfer/BS-RoFormer-SW-6stem/resolve/main/BS-Rofo-SW-Fixed.yaml
https://hf-mirror.com/pcunwa/Kim-Mel-Band-Roformer-FT/resolve/main/kimmel_unwa_ft2.ckpt
https://hf-mirror.com/pcunwa/Kim-Mel-Band-Roformer-FT/resolve/main/config_kimmel_unwa_ft.yaml
```

## 验证状态（本机实测）

两个权重都过了完整一致性检查，**可以直接接 STEPS，不需要改模型代码**：

```
BS Roformer SW      : 174.7M 参数, num_stems=6, fp32, 1939 tensors
                      missing 0 / unexpected 0 / shape_mismatch 0
                      输出顺序(bass, drums, other, vocals, guitar, piano)

MelBand RoFormer Kim-FT : 228.2M 参数, num_stems=1, fp32, 684 tensors
                      missing 0 / unexpected 0 / shape_mismatch 0
```

**未验证**：显存峰值、实际耗时（RTX 3070 8GB 上没跑真推理）。真要跑之前先看下面的显存提示。

## 配置要点（别乱删）

### SW 六轨 `config_bs_roformer_sw6.yaml`

- `model.num_stems: 6` —— 少一个都炸
- `training.target_instrument: null` —— **必须保持 null**。写了值 `prefer_target_instrument`
  就只返回那一路，另外五轨全丢
- `training.instruments: ['bass','drums','other','vocals','guitar','piano']` —— 这是输出顺序，
  改顺序会让文件名和内容错位
- `audio.chunk_size: 588800` / `inference.chunk_size: 882000` / `inference.num_overlap: 2`
  —— 8GB 卡显存吃紧时把 inference 降成 `chunk_size: 588800` / `dim_t: 801`

### Kim-FT 单轨 `config_mel_band_roformer_kimft.yaml`

- `training.target_instrument: vocals` —— 单目标，`need=("vocals","instrumental")` 能对上
- `inference.num_overlap: 8` —— 原作者设的，比三件套默认的 1/2 高很多，
  **耗时约为 overlap=2 的 4 倍**。嫌慢改小，但会掉质量
- `audio.chunk_size: 485100` / `inference.dim_t: 1101`

## 质量依据（MVSEP Multisong 榜，同口径）

| 模型 | bass | drums | other | vocals | instr |
|---|---|---|---|---|---|
| BS Roformer SW (6 stems) | 14.624 | 14.113 | 8.717 | 11.302 | 17.509 |
| Kim-FT2 (unwa) | — | — | — | **11.056** | 17.363 |
| Kim-FT2 bleedless (unwa) | — | — | — | 11.052 | 17.359 |
| 榜首 MVSep Ensemble (闭源) | 14.852 | 14.334 | 9.007 | 11.928 | 18.235 |

SW 是该榜**公开权重里唯一进前五的六轨单模型**；前四名全是闭源或权重不明。
Kim-FT2 与 `_bleedless` 变体只差 0.004 dB，选哪个都行，`ft2` 是社区里更常引用的主版本。

## 还没做（要动手时按顺序）

**2026-11-17 已完成**：`svc_stems.py` 已改成「按选中的轨路由」。只勾人声走 Kim-FT
单轨，勾了任意乐器轨走 BS-RoFormer SW 多轨。规则实现是 `svc_common.needs_multi()`，
前端镜像在 `apps/desktop/src/renderer/lib/modes.tsx` 的 `modelFor()`，两处必须同步。

命令行用法：

```bash
.venv/Scripts/python.exe svc/svc_stems.py 整曲.wav                        # 人声 + 伴奏
.venv/Scripts/python.exe svc/svc_stems.py 整曲.wav --stems drums,bass     # 只交鼓和贝斯
.venv/Scripts/python.exe svc/svc_stems.py 整曲.wav --stems vocals,guitar  # 人声+伴奏+吉他
```

没勾的轨不落盘 —— 多轨模型内部会算全六轨，但只归档勾中的那几条。

## 其它候选为什么没选

| 模型 | 淘汰原因 |
|---|---|
| MVSep Mega 53 Stems | 681.7M 参数 / 1.3GB / 官方要求 16GB 显存；且官方承认单项不如专门模型（guitar 8.25 < SW 9.01，piano 6.85 < SW 7.80） |
| htdemucs_6s | 6 源版 `other` 轨崩溃（实测 SDR 0.168，4 源版 7.38） |
| SCNet XL IHF | 4 轨，没有 guitar / piano |
| SubRoformer (2026-11) | 4 轨，且本仓库没有 `models/sub_roformer/`，`utils/settings.py` 0 处引用 |
| BS PolarFormer | 11.00，比 Kim-FT 低 0.05，且 `use_pope` 需要 flash_attn（本机没装，走 math attention 极慢） |
| Logic Pro 13 鼓组 6 分轨 | 是**鼓组内部**分离（kick/snare/hh/toms/cymbals），不是乐器六轨；模型是从 `MAMLStemSplitter.framework` 逆向提取，**非开源授权**；`model_type: logic_drums` 本仓库无此分支 |
