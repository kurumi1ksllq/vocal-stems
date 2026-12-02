# 干声分离台 / vocal-stems

> **本地改造版 (2026-11)** — 基于 ZFTurbo/MSST 追加了三条干声分离脚本(SVC 三件套),
> 并针对 RTX 3070 8GB 做了模型裁剪与 fp16 化。仓库只跟踪代码,模型权重与音频资产不入库,
> 见文末「本地改造说明」。
>
> **2026-11 二次裁剪**:训练/验证链路整体移除(`train*.py`、`valid*.py`、`configs/`、
> `gui/`、`scripts/`、`tests/` 及 4 个训练专用 `utils`)。原因是这些代码在本机
> 从未被使用、依赖(`wandb`/`accelerate`/`auraloss`/…)一个都没装。现在仓库只保留
> **推理可用**的部分。需要训练能力时从上游
> [ZFTurbo/Music-Source-Separation-Training](https://github.com/ZFTurbo/Music-Source-Separation-Training)
> 取回。

上游简介(仅作来源说明):本仓库的推理框架与模型实现派生自
[ZFTurbo/Music-Source-Separation-Training](https://github.com/ZFTurbo/Music-Source-Separation-Training),
后者基于 [kuielab code](https://github.com/kuielab/sdx23/tree/mdx_AB/my_submission/src)
为 [SDX23 challenge](https://github.com/kuielab/sdx23/tree/mdx_AB/my_submission/src) 而写,
由 [MVSep.com](https://mvsep.com) 维护。

## 这个仓库现在能做什么

三件事,全部围绕**推理**:

```bash
.venv/Scripts/python.exe svc/svc_stems.py     整曲.wav     # 默认:人声 + 伴奏(单轨模型)
.venv/Scripts/python.exe svc/svc_stems.py     整曲.wav --stems drums,bass   # 多轨模型,只交这两条
.venv/Scripts/python.exe svc/svc_karaoke.py   人声.wav     # 纯主唱 + 和声
.venv/Scripts/python.exe svc/svc_dereverb.py  纯主唱.wav   # 干声 + 混响成分
```

`svc_stems.py` 按选中的轨**自动换模型**:只勾 `vocals` 走 Kim-FT 单轨(最快最准,
顺带给伴奏);勾了任意一条乐器轨就换 BS-RoFormer SW 多轨,一次出全六轨再挑。
可选轨:`vocals` / `drums` / `bass` / `guitar` / `piano` / `other`。

外加一个 Electron 桌面版(`apps/` + `packages/`),把上面三件事做成拖拽界面。

**没有训练、没有验证、没有 GUI(wxPython)。** 这些已在 2026-11 裁剪时移除。

## 保留的模型

代码层保留了上游全部模型实现(`models/` 下的 `bs_roformer`、`scnet`、`bandit`、
`bandit_v2`、`scnet_unofficial`、`bs_mamba2_code`、`look2hear` 及根层若干 `.py`),
因为 `utils/settings.py:get_model_from_config` 是统一分派点。但**当前实际使用、
且有对应权重与配置的只有两个**:

| `--model_type`      | 用途                | 结构定义                                                                                                            |
| ------------------- | ------------------- | ------------------------------------------------------------------------------------------------------------------- |
| `mel_band_roformer` | Mel-Band RoFormer   | `config_mel_band_roformer_kimft.yaml`（单轨人声）                                                                   |
| `bs_roformer`       | Band Split RoFormer | `config_bs_roformer_sw6.yaml`（六轨）、`karaoke_bs_roformer_anvuew.yaml`、`config_dereverb_bs_roformer_anvuew.yaml` |

本地实际存在的权重只有 4 个:单轨 `kimmel_unwa_ft2.ckpt`、多轨 `BS-Rofo-SW-Fixed.ckpt`、
`karaoke_bs_roformer_anvuew_fp16.ckpt`、`dereverb_bs_roformer_anvuew_sdr_22.5050_fp16.ckpt`。

2026-11-17 定稿后淘汰的 2-stem 候选,**权重已删除**(`model_melband_kj_fp16.ckpt` 等三个),
对应的 `config_melband_kj.yaml` / `config_mel_band_roformer_vocals_gabox.yaml` /
`config_mel_band_roformer_karaoke_gabox_vocals.yaml` 只剩结构定义、没有权重,
`svc_stems.py` 也零引用。要重新启用得自己补回 `*.ckpt`。

其余模型实现没有配套权重/配置,调用会因缺文件而失败 —— 它们只是**没有删**,
不是"能用"。要真正启用某个模型,得自己补 `*.yaml` 与 `*.ckpt`。

- BS RoFormer [[Paper](https://arxiv.org/abs/2309.02612), [Repository](https://github.com/lucidrains/BS-RoFormer)]
- Mel-Band RoFormer [[Paper](https://arxiv.org/abs/2310.01809), [Repository](https://github.com/lucidrains/BS-RoFormer)]
- 模型架构代码的作者感谢 [@lucidrains](https://github.com/lucidrains)

## How to: Inference

```bash
# 单模型直接跑（等价于拖拽 分离干声_单模型_拖拽.bat）
.venv/Scripts/python.exe inference.py \
    --model_type mel_band_roformer \
    --config_path models/config_mel_band_roformer_kimft.yaml \
    --start_check_point models/kimmel_unwa_ft2.ckpt \
    --input_folder input/wavs/ \
    --store_dir separation_results/
```

推理参数全部在 `utils/settings.py` 的 `parse_args_inference`。
**注意 `--config_path` 指向 `models/` 下的 yaml**，不是上游的 `configs/`（已删除）。

融合多个模型的结果（**手动工具；三件套已不再调用它**）：

```bash
.venv/Scripts/python.exe ensemble.py \
    --files a.wav b.wav --type mag_median_fft --output out.wav
```

详见 [`docs/ensemble.md`](docs/ensemble.md)。

## Useful notes

- 权重存 fp16 只为省磁盘,`inference.py` 加载后 `model.float()` **计算全程 fp32**,
  老卡兼容,SNR 61~70 dB。
- **每个任务只跑一个模型**,三件套里没有并行也没有融合。显存紧就把 yaml 里的
  `inference.chunk_size` 调小,没有 `--parallel` 可调了。

## Code description

- `models/*` - 模型实现 + 结构定义(`*.yaml`) + 权重(`*.ckpt`,不入库)
- `utils/settings.py` - 配置加载 + 参数解析 + 模型分派
- `utils/model_utils.py` - 权重加载、demix、TTA、bigshift
- `utils/audio_utils.py` - 音频归一化 / 反归一化 / 频谱图
- `inference.py` - 单模型推理(支持单文件或目录)
- `ensemble.py` - 多模型结果融合(独立工具,三件套不再调用)
- `svc/` - 干声三件套(本地原创)
- `apps/` `packages/` - Electron 桌面版(本地原创)

**已移除**(2026-11 裁剪):`train.py`、`train_ddp.py`、`train_accelerate.py`、
`valid.py`、`valid_ddp.py`、`configs/`、`gui/`、`scripts/`、`tests/`、
`utils/{dataset,losses,metrics,muon}.py`。

### 本地新增的目录

- `svc/` - 干声三件套（分轨 / 去和声 / 去混响）+ 共用层
- `拖拽启动/` - 四个 Windows 拖拽批处理入口
- `apps/` `packages/` - Electron 桌面版（React 渲染进程 + Node 主进程 Hono + Python sidecar）
- `bin/` - `ffmpeg.exe`，指向 `tools/ffmpeg/ffmpeg.exe` 的硬链接，对应打包后的 `runtime/bin/`
- `tools/ffmpeg/` - 随包分发的 ffmpeg（二进制不入库）
- `分离输出/` - 运行产物（不入库）

**工作区与打包产物的逐项对照见 [`STRUCTURE.md`](STRUCTURE.md)** ——
`bin/ svc/ utils/ models/ inference.py ensemble.py` 这六项在工作区根和
`release/win-unpacked/resources/runtime/` 里形状完全相同，其余目录只存在于工作区。

## Pre-trained models

权重来源清单见 [`docs/pretrained_models.md`](docs/pretrained_models.md)。本机当前用到的
5 个 `*_fp16.ckpt` 见 `svc/svc_stems.py` / `svc/svc_karaoke.py` / `svc/svc_dereverb.py`
的 `STEPS` 定义，权重本身不入库（`.gitignore` 忽略 `*.ckpt`）。

## Citation

上游论文（本仓库的模型实现源自它）：

- [arxiv paper](https://arxiv.org/abs/2305.07489)

```text
@misc{solovyev2023benchmarks,
      title={Benchmarks and leaderboards for sound demixing tasks}, 
      author={Roman Solovyev and Alexander Stempkovskiy and Tatiana Habruseva},
      year={2023},
      eprint={2305.07489},
      archivePrefix={arXiv},
      primaryClass={cs.SD}
}
```

---

## 本地改造说明 (Local modifications, 2026-11)

### 三条分离脚本 (SVC 三件套)

拆自旧的 `karaoke_pipeline.py`,现在各自独立、可单独跑。都在 [`svc/`](svc/) 目录:

| 脚本                                         | 作用                                              | 模型                                          |
| -------------------------------------------- | ------------------------------------------------- | --------------------------------------------- |
| [`svc/svc_stems.py`](svc/svc_stems.py)       | 分轨:只勾人声出「人声」+「伴奏」;勾乐器轨出对应轨 | 单轨 Kim-FT / 多轨 BS-RoFormer SW(按选择路由) |
| [`svc/svc_karaoke.py`](svc/svc_karaoke.py)   | 去和声:出「纯主唱」+「和声」                      | anvuew BS-RoFormer(单模型)                    |
| [`svc/svc_dereverb.py`](svc/svc_dereverb.py) | 去混响:出「干声」+「混响成分」                    | anvuew dereverb(BS)                           |

共用层 [`svc/svc_common.py`](svc/svc_common.py)(ffmpeg 响度规范化、串行推理、mp3 导出)。
拖拽入口在 [`拖拽启动/`](拖拽启动/):`svc_去伴奏` / `svc_去和声` / `svc_去混响`,
外加一个 `分离干声_单模型_拖拽.bat`(直接调 inference.py,跑单个 KJ 模型)。

```bash
# 单独跑（在仓库根目录执行）
.venv\Scripts\python.exe svc\svc_stems.py     整曲.wav
.venv\Scripts\python.exe svc\svc_stems.py     整曲.wav  --stems drums,bass   # 只要鼓和贝斯
.venv\Scripts\python.exe svc\svc_karaoke.py   人声.wav
.venv\Scripts\python.exe svc\svc_dereverb.py  纯主唱.wav

# 级联(给整曲,自动串联)
.venv\Scripts\python.exe svc\svc_karaoke.py   整曲.wav  --from-mix       # 分轨取人声 -> 去和声
.venv\Scripts\python.exe svc\svc_dereverb.py  整曲.wav  --from-vocals    # 分轨取人声 -> 去混响
.venv\Scripts\python.exe svc\svc_dereverb.py  整曲.wav  --from-karaoke   # 分轨 -> 去和声 -> 去混响
```

级联时前置的 `svc_stems` 会自动只请求 `vocals`（走单轨模型），拿到最准的人声。

脚本内部自己按 `__file__` 反推仓库根,所以从 `svc/` 里直接跑也可以。

### Web 前端 (干声分离台)

`apps/desktop` 是给三件套做的 React 界面:拖入音频、勾要哪几条轨、实时看日志、直接试听对比产物。
推理仍走上面三个脚本,前端只是个壳。

**没有 HTTP 后端。** 三条链路是 `React 渲染进程 → (IPC) → Node 主进程 Hono → (subprocess) → Python`,
不监听任何端口。旧版的 FastAPI + uvicorn 已删除。

```bash
pnpm install                  # 首次
pnpm dev                      # Vite dev server + Electron 热更新
pnpm test                     # vitest（38 个用例）
pnpm verify                   # biome ci + 三包 typecheck
```

也可以打包成桌面应用(双击即用,内置 Python 运行时与权重):

```bash
pnpm prepare:runtime          # 组装 runtime/（Python + 权重 + ffmpeg，约 6.5 GB）
pnpm dist                     # -> release/干声分离台-<version>-x64.zip
pnpm dist:dir                 # 只出 release/win-unpacked/（E2E 用这个）
```

打包产物怎么跟工作区对应,见 [`STRUCTURE.md`](STRUCTURE.md)。

### 授权与售卖（设计定稿，未实施）

面向**售卖**的授权方案已定稿,但**尚未写代码**。方案要点:

- **半离线**:首次激活联网一次,之后纯本地验签,每 6 小时静默心跳;**网络失败绝不上锁**
- **Ed25519 签名 license**:私钥只在售卖者 VPS,客户端只硬编码公钥
- **机器绑定三取二**:`MachineGuid` / C 盘卷序列号 / 网卡 MAC,命中两项即通过
- **封卡**:服务端置 `revoked_at`,下次心跳下发 `revoked`,客户端上锁
- **服务端零依赖**:单文件 `node:license-server.mjs`,只用 `node:http` / `node:sqlite` / `node:crypto`

**明确不做**(理由见文档):反调试/反虚拟机、权重加密、PyArmor/Cython、代码签名证书、固定 TLS 证书。

完整设计、威胁模型、协议、验收清单见 [`docs/licensing.md`](docs/licensing.md);
改代码前的铁规则见 [`AGENTS.md`](AGENTS.md) §0 与 §10。

### 融合算法（历史，svc 已不再调用）

原 `ensemble.py` 直接对复数做 median/mean。`np.median` 作用在复数上按**实部**排序而非模,
偶数个模型时取中间两个的均值,会让幅度腰斩——听感上表现为细频段「被抹掉」。

新增两种算法(原 8 种行为完全不变):

- `mag_median_fft` — 幅度取中位,相位取幅度最大那一路
- `mag_avg_fft` — 幅度加权平均,相位取幅度最大那一路

实测(4 模型,16k-20k 频段能量保持率):`median_fft` 0.851 → `mag_median_fft` 0.963。

**2026-11-17 起三件套里不再有融合**：每个任务只跑一个模型，没有可融的第二路。
`ensemble.py` 保留为独立工具，想手动对比两版输出时仍可用它。

### 模型裁剪与 fp16

优先保证 RTX 3070 8GB 上的速度与显存:

- 分轨按选择路由:只勾人声走 Kim-FT 单轨(1 个模型);勾乐器轨走 BS-RoFormer SW 多轨(1 个模型出六轨)。
  不做「人声 A + 乐器 B」——两套模型出的轨相位与残差不一致,拼不回原曲。
- 去和声曾 4 模型 → 2 模型融合 → **1 模型**(anvuew,lead SDR 10.23)。融合只比单模型高 0.1 档,
  却要多跑一遍推理加一遍 STFT,2026-11-17 起去掉。
- 历史:去伴奏曾 3 → 2 模型(砍掉 viperx ep3005,它单独占 62% 耗时);那两个都是 2-stem,
  给不了吉他/钢琴,2026-11-17 起不再引用。
- 全部权重存为 fp16(体积减半)。`inference.py` 加载后 `model.float()`,**计算全程仍是 fp32**,
  因此不影响老显卡兼容性,实测 SNR 61~70 dB。

### 模型权重不入库

`.gitignore` 忽略 `*.ckpt` 与所有音频目录。`models/` 下的 `*.yaml`(模型结构定义)要入库。
需要权重时从以下来源下载后放到 `models/`:

- [ZFTurbo/MSST Releases](https://github.com/ZFTurbo/Music-Source-Separation-Training/releases)
- [FractalSurfer/BS-RoFormer-SW-6stem](https://huggingface.co/FractalSurfer/BS-RoFormer-SW-6stem)(六轨)
- [pcunwa/Kim-Mel-Band-Roformer-FT](https://huggingface.co/pcunwa/Kim-Mel-Band-Roformer-FT)(单轨人声)
- [KimberleyJSN/melbandroformer](https://huggingface.co/KimberleyJSN/melbandroformer)
- [anvuew](https://huggingface.co/anvuew) 系列

本机当前用到的 7 个权重见 [`docs/model-selection.md`](docs/model-selection.md) 与三个脚本的
`STEPS` / `VOCAL_STEPS` / `MULTI_STEPS` 定义。

---

## 许可证 (License)

本仓库**整体采用 PolyForm Strict 1.0.0 单一许可**,覆盖全部文件与目录 —— 包括
`svc/`、`拖拽启动/`、`apps/`、`packages/`(桌面版全部源码)、`models/`、`utils/`、`docs/`、
`inference.py`、`ensemble.py` 以及全部文档。见 [`LICENSE`](LICENSE)。
不存在按目录拆分的第二种许可。

所有文件保留 SPDX 头:

```
# SPDX-License-Identifier: LicenseRef-PolyForm-Strict-1.0.0
```

### PolyForm Strict 1.0.0 意味着什么

允许:**阅读源码、个人研究、实验、测试、个人学习、私人娱乐、业余项目**,
以及非商业组织 / 教育科研机构内部使用。

禁止:**分发本软件、修改本软件、基于本软件创作新作品、任何商业用途**。

也就是说 —— 你可以看、可以自己跑着玩,但不能拿去改、不能二次分发、不能商用。

### 上游 MIT 代码的地位

`models/`、`utils/` 等部分文件派生自
[ZFTurbo/Music-Source-Separation-Training](https://github.com/ZFTurbo/Music-Source-Separation-Training) (MIT)。
MIT 授权对**上游原作者发布的原始代码本身**不可撤销,该部分的历史授权见
[`THIRD-PARTY-NOTICES.md`](THIRD-PARTY-NOTICES.md) —— 它是第三方归属声明,不是本仓库的许可选项。

本仓库作为一个整体、以及全部本地改造与新增部分(三件套、双模型分轨、桌面版等),
仅以 PolyForm Strict 1.0.0 提供。

### 上游致谢

- [ZFTurbo/Music-Source-Separation-Training](https://github.com/ZFTurbo/Music-Source-Separation-Training) — 训练/推理框架 (MIT)
- [lucidrains/BS-RoFormer](https://github.com/lucidrains/BS-RoFormer) — RoFormer 架构
- 模型权重作者: KimberleyJensen / anvuew / aufr33 / viperx / gabox 等
