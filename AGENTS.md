# AGENTS.md — vocal-stems

给在本仓库里改代码的 agent 看的现场说明。先读这份，再动手。

## 0. 铁规则（压过下面所有章节）

这五条是**不可协商**的。任何改动与它们冲突时，先停下来说明冲突，不要自作主张折中。

1. **授权闸必须在 Python，不能只在 JS。** `svc/svc_common.py` 与 `inference.py` 是权威防线；Electron 那层只做 UX（激活窗、提示）。**禁止**把任何授权判断写成「只在主进程/渲染进程里 `if` 一下」——改 asar 就破。
2. **打包时 `svc/` 白名单是硬校验。** 往 `svc/` 加 `.py` 必须同步加进 `scripts/prepare-runtime.mjs` 的 `svcFiles`，否则 `pnpm dist` 抛错。**不要**为了让打包过去而删掉 `unlisted` 那段反向校验。
3. **签卡私钥（`license_priv*.pem`）永不进仓库。** 不进 git、不进网盘、不写进客户端。只在 VPS（`0400`）+ 离线加密备份。客户端只能有公钥。
4. **`gate()` 必须在重型 `import` 之前跑。** `svc_common.py` 模块级只 import 标准库，这个性质要保住。**禁止**把 `torch` / `librosa` 提到 `gate()` 上面——否则客户要等 8 秒才看到「未激活」。
5. **网络失败绝不上锁。** 心跳任何失败（超时 / 5xx / 证书错）都必须静默忽略、继续用本地缓存。只有在服务端明确返回 `revoked` / `superseded` 时才锁。客户在离线录音棚工作是常态，这一条写错等于产品事故。

完整设计见 [`docs/licensing.md`](docs/licensing.md)，实施前必读。实施状态：**设计定稿，未写代码**。

## 1. 这是什么

ZFTurbo/MSST(Music-Source-Separation-Training)的本地改造版：推理框架源自上游代码，本地新增了**三条干声分离脚本**（SVC 三件套）和**融合算法修正**，并针对 RTX 3070 8GB 做过裁剪。全仓库统一 PolyForm Strict 1.0.0。

**2026-11 二次裁剪：训练/验证链路已整体删除**，仓库现在只保留推理可用部分。

| 链路                 | 入口                                                                                    | 用途                                            | 是否本地原创                     |
| -------------------- | --------------------------------------------------------------------------------------- | ----------------------------------------------- | -------------------------------- |
| 干声分离（唯一在用） | `svc/svc_stems.py` / `svc/svc_karaoke.py` / `svc/svc_dereverb.py` + `svc/svc_common.py` | 拖拽或命令行分轨（人声/乐器轨）、去和声、去混响 | 是，PolyForm Strict              |
| 底层推理与融合       | `inference.py` / `ensemble.py`                                                          | 单模型推理、多模型融合                          | 否，上游派生，只在两处有本地补丁 |

`inference.py` / `ensemble.py` 是上游文件，但被本地**改过**（见 §5）。改它们前先确认改的是本地补丁还是上游逻辑。

### 已删除的内容（别再找）

`train.py`、`train_ddp.py`、`train_accelerate.py`、`valid.py`、`valid_ddp.py`、
`configs/`（47 个）、`gui/`（7 个）、`scripts/`（9 个）、`tests/`（2 个）、
`docs/` 里 8 篇训练文档、`utils/{dataset,losses,metrics,muon}.py`、
`models/` 里 8 个未被引用的 yaml。

删除理由：本机从未使用，训练依赖（`wandb`/`accelerate`/`auraloss`/`pedalboard`/
`transformers`/`torch_l1_snr`/…）一个都没装，`configs/` 在运行时代码里 0 处引用。
需要训练能力时从上游仓库取回，别在这个仓库里重建。

**保留了 `models/` 下全部模型实现 `.py`** —— `utils/settings.py:get_model_from_config`
是按 `model_type` 的 elif 链，删任何一个都会让那条分支报 `ModuleNotFoundError`。
但只有 `mel_band_roformer` 与 `bs_roformer` 有配套权重与 yaml，其余模型调用会缺文件。

## 2. 环境（已实测）

- 工作区：`E:\Project-hub\vocal-stems`（git 分支 `master`，远端 `github.com/kurumi1ksllq/vocal-stems`）。
- Python：`.venv\Scripts\python.exe`（3.11.15，uv 建的 venv，**venv 里没有 pip**；装包用 `uv pip install --python .venv\Scripts\python.exe ...`）。
- torch 2.7.1+cu118，CUDA 可用；GPU 是 RTX 3070 8GB。
- 关键依赖实测版本：numpy **1.26.4**、librosa 0.11.0、soundfile 0.14.0、ml-collections 1.1.0、omegaconf 2.3.1、einops 0.8.2、rotary-embedding-torch 0.9.1。`pyproject.toml` 已把 numpy 约束改成 `>=1.24` 与实际环境对齐，不要按 numpy 2.x 的 API 写代码。
- **没有 pytest、没有 CI**（`tests/` 已删除）。Python 侧唯一能跑的自检是 `tools/audit-imports.py`（静态依赖审计）和 `svc/*.py --help`。
- 依赖清单以 **`requirements.txt`** 为准，它由 `tools/audit-imports.py` 静态推导（15 个包），不是手抄上游。改推理链路后跑一次重新核对。

### ffmpeg 查找顺序

`svc/svc_common.py` 只认两个候选，**没有硬编码兜底、不搜 PATH**（旧版本的
`C:\Users\admin\ffmpeg\...` 兜底已删除，别再按它排查）：

```python
_FFMPEG_CANDIDATES = [
    os.path.join(MSST, "bin", "ffmpeg.exe"),              # ① 打包后：runtime/bin/ffmpeg.exe
    os.path.join(MSST, "tools", "ffmpeg", "ffmpeg.exe"),  # ② 开发态：仓库里那份
]
FFMPEG = os.environ.get("VS_FFMPEG") or 命中项 or ①
```

工作区根的 `bin/ffmpeg.exe` 是指向 `tools/ffmpeg/ffmpeg.exe` 的**硬链接**
（同一份数据，不占第二份磁盘，`bin/*.exe` 已 gitignore），这样开发态与打包态
走**同一条**路径分支。两个候选都不存在时 `require_ffmpeg()` 抛带路径的错，
不静默回退。换机器优先设 `VS_FFMPEG`。

目录 / 打包布局的完整对照见 [`STRUCTURE.md`](STRUCTURE.md)。

### 模型权重不入库

`models/` 里 4 个 `*.ckpt` 共约 1.7 GB，被 `.gitignore` 忽略（`*.ckpt`/`*.pth`/`*.onnx`）。`models/` 下的 `*.yaml` 是结构定义，**要入库**。当前本机已有的 4 个权重：

| 脚本                  | `models/` 下权重                                                                                           |
| --------------------- | ---------------------------------------------------------------------------------------------------------- |
| `svc/svc_stems.py`    | 单轨 `kimmel_unwa_ft2.ckpt`；多轨 `BS-Rofo-SW-Fixed.ckpt`（**2026-11-17 定稿，旧的 kj/gabox 权重已删除**） |
| `svc/svc_karaoke.py`  | `karaoke_bs_roformer_anvuew_fp16.ckpt`                                                                     |
| `svc/svc_dereverb.py` | `dereverb_bs_roformer_anvuew_sdr_22.5050_fp16.ckpt`                                                        |
| 配置（要入库）        | `config_mel_band_roformer_kimft.yaml`、`config_bs_roformer_sw6.yaml`                                       |

**2026-11-17 选型定稿**：多轨用 BS Roformer SW（六轨一次出全），单轨人声用
MelBand RoFormer Kim-FT(unwa)。取舍理由、验证结果、配置陷阱、淘汰候选的完整清单
都在 [`docs/model-selection.md`](docs/model-selection.md)，换模型前先读那份。

## 3. 三件套怎么跑

```bash
.venv/Scripts/python.exe svc/svc_stems.py     整曲.wav              # 默认:人声 + 伴奏(单轨模型)
.venv/Scripts/python.exe svc/svc_stems.py     整曲.wav --stems drums,bass   # 多轨模型,只交这两条
.venv/Scripts/python.exe svc/svc_karaoke.py   人声.wav              # 纯主唱 + 和声
.venv/Scripts/python.exe svc/svc_dereverb.py  纯主唱.wav            # 干声 + 混响成分

# 级联（输入给整曲）
.venv/Scripts/python.exe svc/svc_karaoke.py   整曲.wav --from-mix
.venv/Scripts/python.exe svc/svc_dereverb.py  整曲.wav --from-vocals
.venv/Scripts/python.exe svc/svc_dereverb.py  整曲.wav --from-karaoke
```

- 输入既可以是**单个文件**也可以是**目录**（`svc_common.list_dir_input`，扩展名白名单 `AUDIO_EXT`）。
- 公共参数：`--out`（默认 `<项目>/分离输出`）、`--bigshifts`（默认 1）、`--no-mp3`。
  **没有 `--parallel` / `--no-ensemble` / `--fuse`** —— 2026-11-17 起每个任务只跑一个模型，
  并行与融合两个概念一起消失了。`ensemble.py` 文件还在（上游工具，可单独用），
  但没有任何 svc 脚本调用它。
- **只有 `svc_stems.py` 有 `--stems`**：取值 `vocals,drums,bass,guitar,piano,other`，逗号分隔，不给默认 `vocals`。勾了 vocals 会顺带给伴奏（模型里现成的 `原曲 - 人声`，不额外耗时）；多轨模型会算全六轨，但**只归档勾中的**，没勾的不落盘。
- 输出目录 `<项目>/分离输出/<时间戳>_<文件名>_<标签>/`，交付 wav 在 `step1/`、`step2/`… 子目录里（级联一步一个 stepN，单步只有 step1）+ `mp3_试听/` 子目录（全步骤各一份 mp3，stepN 里的带 `stepN_` 前缀）。以 `_` 开头的中间文件（`_prep_input.wav`、`_in/`、`_in_vocals/`）与 `stepN/` 里的模型内部目录（`step1_kimft/` 等）不算交付物。
- 单文件失败只打印 `[失败]`，不中断目录里的其他文件，退出码仍为 0。批量跑完要看日志里的 `[失败]` 行。

### 拖拽 bat

都在 [`拖拽启动/`](拖拽启动/) 目录：`svc_去伴奏_拖拽.bat` / `svc_去和声_拖拽.bat` / `svc_去混响_拖拽.bat` / `分离干声_单模型_拖拽.bat`。

因为挪进了一层子目录，`ROOT` 不再是 `%~dp0` 而是 `%~dp0..\`（指向仓库根）。除这一行外其余约定不变：

- **脚本路径必须带 `svc\`**：`"%ROOT%svc\svc_stems.py"`。历史上这里写的是 `"%ROOT%svc_stems.py"`，脚本搬进 `svc/` 后一直指向不存在的文件（报 `can't open file ...\svc_stems.py`）。只有 `分离干声_单模型_拖拽.bat` 调 `inference.py`，它仍在根目录，路径不带前缀。
- 编码 **GBK**（`.gitattributes` 规定 `*.bat` 必须 CRLF）。用 UTF-8 重写会让 cmd 里中文全变乱码。
- 第二行必须是 `chcp 936 >nul`。不钉代码页时，`%~dp0` + 中文字面量（如 `%ROOT%分离输出`）在非 936 控制台下会被展开成 U+FFFD 替换符，直接建出 `�������` 这种垃圾目录。
- 改完用 `cmd /c "(echo.) | 脚本.bat 某个音频"` 验证（`echo.` 用来喂掉末尾的 `pause`），确认输出目录名是正常中文、里面没有 U+FFFD。

## 4. 设计上的硬约束（改前必读）

### 每类任务只跑一个模型

- `svc_stems` 按选中的轨路由到**一套**模型（`VOCAL_STEPS` / `MULTI_STEPS`），每套只有 1 条：
  只勾人声走 Kim-FT（228.2M 参数，vocals SDR 11.06）；勾了任一乐器轨走
  BS-RoFormer SW（174.7M，六轨一次出全，vocals 11.30 / drums 14.11 / bass 14.62）。
- `svc_karaoke.STEPS` 只有 anvuew（lead SDR 10.23）；`svc_dereverb` 只有 anvuew dereverb。
- **没有并行、没有融合。** `run_inference()` 串行跑完 `steps` 就返回；
  `ensemble_files` / `pick_fused` / `FUSE_MODES` / `PARALLEL` 已从 `svc_common` 删除。

**两条纪律：**

1. **不要为了「更稳」加第二个模型再融合。** 融合的意义是同架构模型互相补救；
   现在每个任务只有一个模型，融合等于把同一份信号平均一遍，白花一倍时间。
   要提升某条轨就换模型（见 `docs/model-selection.md`），不是叠模型。
2. 显存也只按单模型算：8GB 够跑 SW 六轨，不需要再降并行——那个开关已经不存在了。

### 分轨路由只有一条规则

`svc_common.needs_multi()`：**勾中的轨里只要有一条不是 `vocals`，就走多轨模型。**

不做「人声走 A、乐器走 B」——两套模型出的轨相位与残差不一致，拼不回原曲。
多轨模型会算全六轨但只归档勾中的那几条（没勾的不落盘，省磁盘也省得混淆）。
前端 `modelFor()`（`apps/desktop/src/renderer/lib/modes.tsx`）是这条规则的镜像，
改规则时两处一起改。

### 融合已整体移除（历史记录）

`np.median` 作用在复数上按实部排序而非模，偶数个模型时取中间两个的均值会让幅度腰斩 ——
这曾是本地补丁的核心（`mag_median_fft` 把幅度和相位拆开，16k–20k 频段能量保持率
0.851 → 0.963）。

**2026-11-17：`svc_common` 里的融合整段删除**（`ensemble_files` / `run_ensemble` /
`pick_fused` / `FUSE_MODES`），因为每个任务现在只跑一个模型，没有可融的第二路。
`ensemble.py` 文件本身保留（上游工具，带那两个新算法，可单独调用），只是 svc 不再引用它。
要恢复「多模型」时再拿回来，别在 svc 里重新长一遍。

### fp16 权重 ≠ fp16 计算

权重存 fp16 只为省磁盘。`inference.py:228` 有本地补丁 `model = model.float()`，**计算全程 fp32**，所以老卡兼容、SNR 61~70 dB。删掉这行会导致 dtype 不匹配。

### 配置文件的编码陷阱

`utils/settings.py:load_config` 用 `open(config_path, 'r')` **不带 encoding**，Windows 默认 cp936。所以 `models/*.yaml` 必须保持 **ASCII-only**（目前已全部是 0 个非 ASCII 字节）。往 yaml 里写中文注释会在加载时炸。

### 输入规范化

`svc_common.prepare_input` 只做纯增益到 `TARGET_LUFS=-16`、峰值 ≤ -1 dBTP，不动动态，统一 44.1k / float32 / 立体声。失败时静默回退复制原文件并打印提示——不要把它改成强制失败。

`svc_dereverb` 的“混响成分”是 `输入 - noreverb` 的时域相减（同采样率、已对齐长度），相减后不再做响度处理。

## 5. 相对上游的本地补丁清单

只有这几处，其余 `inference.py`/`ensemble.py`/`models/`/`utils/` 都是上游代码：

- `inference.py:61-63` — `--input_folder` 传单个文件也支持（拖拽场景）；上游只吃目录。
- `inference.py:228` — `model.float()` 强制 fp32 推理（fp16 权重）。
- `ensemble.py` — 新增 `magnitude_median_fft` / `magnitude_avg_fft`；`stft`/`istft` 支持任意声道数；`ensemble_files` 内置声道对齐 + 长度对齐（取最短）。
- `models/config_mel_band_roformer_karaoke_gabox_vocals.yaml` — 显式声明 `target_instrument: Vocals`，并把 instruments 收敛为单目标。原因写在文件注释里：原 2-stem 配置 `num_stems=1` 且无 `target_instrument`，demix 会把同一份预测广播到两个 stem，只因为 Windows 大小写不敏感让 `Instrumental`/`instrumental` 撞成同一个文件才“看起来能跑”。

`ensemble.py` 的 `--type` 在 CLI 里没有 `choices` 限制，传错值会一路跑到 `average_waveforms` 返回 `None`。

## 6. Web 桌面版（`web/`）

pnpm monorepo，**不实现任何分离逻辑**，只是编排与展示：

```
web/apps/desktop      主进程 + preload + 渲染进程
web/packages/shared   Hono 路由 + Drizzle schema + IPC 契约（类型来源）
web/packages/ui       shadcn 组件
```

数据流：`window.vs.rpc()`（preload）→ `ipcMain.handle('vs:rpc')` → Hono
（补 `/api` 前缀）→ `job-runner`（Drizzle + node:sqlite）→ `spawn svc/svc_*.py`。
**没有 HTTP 后端**，旧版 FastAPI + uvicorn 已删除，不监听任何端口。

### 改前端必读的四条硬约束

1. **主进程产物必须是 `.cjs`。** `package.json` 有 `"type": "module"`，`.js` 会被
   Electron 当 ESM，`require`/`__dirname` 全炸。Vite 8 用 rolldown，
   `rollupOptions.output.format` 不生效，要写 `build.lib.formats: ['cjs']`。
2. **Hono 不能用自定义 scheme 当 origin。** `new URL(path, 'vs-app://local')`
   解析出的 pathname 不对，路由全 404；用 `http://localhost`。
3. **迁移路径要数四层。** `__dirname` 是 `apps/desktop/dist-electron/main`，
   四层上溯才是 `web/`。
4. **`app.setName('vocal-stems')`。** 否则 userData 变成
   `AppData/Roaming/@vs/desktop`（包名带 scope 和斜杠）。

其余（命令、目录职责、启动链路、数据流细节、踩过的坑表、Biome 规范、
pnpm-workspace 的 allowBuilds 白名单）都在 **[`web/README.md`](web/README.md)**，
不在这里重复。改前端前先读那份。

## 7. 测试与验证

**Python 侧没有自动化测试**（`tests/` 已随训练框架删除）。
**前端有**：`web/` 下 34 个 vitest 用例 + 8 个 Playwright E2E。

### Python / 三件套

只做**静态检查**，不要随手跑真推理 —— 单次 80~300 秒且吃满 8GB 显存，
用户可能正在用显卡做别的事。

1. 语法/字节码：`.venv/Scripts/python.exe -X utf8 -m py_compile <file>`（全仓库 86 个 `.py` 应在 1 秒内全过）
2. 入口存活：`.venv/Scripts/python.exe svc/svc_stems.py --help`（三个脚本都要 exit 0）
3. 依赖完整性：`.venv/Scripts/python.exe -X utf8 tools/audit-imports.py`
   —— 输出「requirements.txt 需要 N 个第三方包」，与本机 site-packages 对得上才算过
4. 布局一致性：`node tools/check-layout.mjs`
5. 真跑（**只在用户明确要求时**）：`test_input/When_You_Wish_Upon_a_Star.mp3`，
   `collect_inference` 会校验 `need`，缺 stem 抛 `RuntimeError`
6. 融合（**手动工具，svc 已不再调用**）：`ensemble.py --files a.wav b.wav --type mag_median_fft --output out.wav`

### 前端 / 桌面

```bash
cd web
pnpm verify   # biome ci + 三包 tsc --noEmit
pnpm test     # vitest：路由契约 24 个 + sidecar 进程 10 个
pnpm e2e      # Playwright：6 个快检（起真 Electron，验窗口/preload/RPC）
VS_E2E_REAL_JOB=1 pnpm e2e   # 加 2 个真实推理用例（约 2 分钟）
```

E2E 需要先 `pnpm build && pnpm dist:dir`，它跑的是 `release/win-unpacked` 里的真应用。

**改完前端必须跑 `pnpm verify`** —— Biome 查风格，`tsc` 查类型，两者都不能省。

## 8. 仓库卫生

- `.gitattributes`：文本 LF；**`*.bat` 必须 CRLF**；`* -text` 兜底不转换。
- `.gitignore` 忽略：所有 `*.ckpt`、`分离输出/`、`test_input/`、`test_output/`、`_probe_*`、`results/`、`wandb/`、`*.log`，以及 `tools/ffmpeg/*.exe` 与 `bin/*.exe`（195 MB，超 GitHub 单文件上限；`bin/` 里是指向 `tools/ffmpeg/` 的硬链接）。
- 顶层布局与打包产物的对照见 [`STRUCTURE.md`](STRUCTURE.md)：工作区根的 `bin/ svc/ utils/ models/ inference.py ensemble.py` 与 `web/release/win-unpacked/resources/runtime/` 同构，改其中任意一侧前先读那张表。
- `分离输出/` 里的 `20261115_i will survive_成品交付/` 是**人工整理的交付目录**（`00_原始`/`01_人声总轨`/`02_纯主唱`/`02_和声`/`03_去混响`/`03_混响成分`），不完全是脚本直出的文件名，别拿它当输出格式规范。
- 权限：仓库**整体单一许可 PolyForm Strict 1.0.0**（禁止分发/修改/商用之外的用途，见 `LICENSE`）。目录/文件不做二次拆分，`web/` 也算在内。新增文件一律带 `# SPDX-License-Identifier: LicenseRef-PolyForm-Strict-1.0.0` 头。`THIRD-PARTY-NOTICES.md` 只是上游 ZFTurbo 的第三方归属声明，不是本仓库的许可选项。改代码前留意：PolyForm Strict 本身禁止修改，除非是版权持有人本人。

## 9. 常见坑速查

| 现象                               | 原因 / 处理                                                                                                                  |
| ---------------------------------- | ---------------------------------------------------------------------------------------------------------------------------- |
| `分离失败 ... ModuleNotFoundError` | 用了系统 python 而非 `.venv\Scripts\python.exe`；`svc_common.start_inference` 会主动 pop `PYTHONPATH`，别指望外部 PYTHONPATH |
| `输出缺失 ...: 缺 ['noreverb']`    | 模型没产出目标 stem：检查 config 的 `target_instrument` 与 `need` 是否一致                                                   |
| 中文注释导致配置加载失败           | `load_config` 以 cp936 读 yaml；改成英文/ASCII 注释                                                                          |
| 显存不足                           | 单模型跑不动就换小一点的 chunk（改 yaml 的 `inference.chunk_size`），并行开关已不存在                                        |
| 拖拽 bat 秒退/找不到路径           | 脚本用 `%~dp0` 定位仓库根；若报找不到 `.venv\Scripts\python.exe`，说明仓库目录结构和预期不一样                               |
| 输出目录名变成 `�������`           | bat 少了 `chcp 936 >nul`，或 bat 被存成 UTF-8。改回 GBK + CRLF 并在第二行钉代码页                                            |
| mp3 没生成                         | ffmpeg 路径不对，或脚本带了 `--no-mp3`                                                                                       |

## 10. 授权系统（售卖用，设计定稿未实施）

完整设计在 **[`docs/licensing.md`](docs/licensing.md)**，改授权相关代码前必读。这里只放动手就会踩的事实。

**定稿方案一句话**：Ed25519 离线签名 license + 首次激活联网 + 每 6 小时静默心跳 + 机器码三取二 + 服务端置 `revoked_at` 封卡。服务端是单文件 `node:license-server.mjs`，零 npm 依赖、零付费。

### 架构分层（决定了代码放哪）

| 层   | 位置                                          | 职责                              | 能不能被绕              |
| ---- | --------------------------------------------- | --------------------------------- | ----------------------- |
| 权威 | `svc/svc_common.py` / `inference.py` 模块顶部 | 不通过就 `SystemExit`，推理起不来 | 不能（除非改 py，见下） |
| UX   | `apps/desktop/src/main/license.ts`            | 激活窗、状态页、心跳、错误提示    | 能，但绕了也没用        |

**改授权相关代码时永远先问：这段判断在 Python 里有没有对应实现？** 只写 JS 的授权等于没写。

### 改这些地方之前必须知道

| 你要做的事                                           | 必须同步的                                                                  | 漏了会怎样                                                      |
| ---------------------------------------------------- | --------------------------------------------------------------------------- | --------------------------------------------------------------- |
| `svc/` 下新增 `.py`                                  | `scripts/prepare-runtime.mjs` 的 `svcFiles` 数组                            | **`pnpm dist` 直接抛错**（`unlisted` 反向校验，故意设计成这样） |
| 引入任何 Python 新依赖（如 `cryptography`）          | `requirements.txt` + `pyproject.toml`，跑 `tools/audit-imports.py` 重新推导 | 打包后 `ModuleNotFoundError`，且要到客户机器上才发现            |
| 改 `svc_common.py` / `license_guard.py` 任意一个字节 | 重新生成并签名 `runtime/manifest.json`；两文件互为哈希的常量                | manifest 校验失败，自己打包的版本启动不了                       |
| 发新版客户端                                         | `maxv` 要覆盖新版本号，否则客户端被自己的版本上限挡住                       | 客户升不了级，且看起来像授权 bug                                |
| 加授权相关文件                                       | `.gitignore` 忽略 `license_priv*.pem` / `cards-*.txt`                       | 私钥或卡密可能被 git 吞进去                                     |

### 环境事实（已实测，2026-11-17）

- `.venv` **没有 `cryptography`**（`ModuleNotFoundError`）。要用先 `uv pip install --python .venv\Scripts\python.exe cryptography`，然后重跑 `tools/audit-imports.py`。
- Node 是 **26.13.0**，`node:sqlite`（`DatabaseSync`）与 `node:crypto` 的 Ed25519 都已实测可用 —— 服务端不需要装任何 npm 包。
- 机器码三个来源本机实测可读：`MachineGuid`（`reg query` 21ms）、C 盘卷序列号（`GetVolumeInformationW`）、`uuid.getnode()`。

### 明确不做（别自作主张加）

| 不做                              | 原因                                                           |
| --------------------------------- | -------------------------------------------------------------- |
| 反调试 / 反虚拟机 / 反沙箱        | 收益≈0；客户常在 VM / 远程桌面作业，误伤即退款；且加重杀软误报 |
| 权重 AES 加密                     | 权重本身是公开的，收益低。二期再评估                           |
| PyArmor / Cython                  | 本轮不做。二期只考虑 PyArmor RFT                               |
| Electron 壳加 VMProtect / Themida | 几乎必然崩，且被当木马                                         |
| 固定 TLS 证书                     | 防伪靠签名，证书固定零收益还要跟着发版                         |
| 自签名代码签名证书                | 比不签名更可疑，会让杀软提高怀疑等级                           |

### 已知边界（不要向用户承诺能做到）

- **封不住长期断网客户**：拔网线 / 改 hosts 就免疫封卡。靠 `omax`（45 天）施压 + 更新通道断供，不是强制。
- **挡不住会反编译的人**：本轮无 PyArmor，pycdc 能还原。
- **挡不住拷走 `runtime/models/`**：本轮不加密权重。
- **消除不了 SmartScreen 警告**：不买代码签名证书，只能用 VirusTotal 报告 + 图文说明缓解。

### 商业风险（比技术风险更硬，卖之前必须先查）

**四个权重的商用许可要逐个核对 HuggingFace 页面**（`BS-Rofo-SW-Fixed` / `kimmel_unwa_ft2` / `karaoke_bs_roformer_anvuew_fp16` / `dereverb_bs_roformer_anvuew_sdr_22.5050_fp16`）。其中若标 `CC-BY-NC`（禁止商用），任何加密措施都救不了，后果比盗版严重。详见 `docs/licensing.md` §17。

上游 MIT 部分（`inference.py` / `ensemble.py` / `utils/*` / `models/*.py`）不能改许可，保留 `THIRD-PARTY-NOTICES.md`；本地原创的 `svc/*` 可走专有授权。

## 11. 提交约定

- 本仓库是 git 仓库但**不做自动提交**；用户明确说“提交/推”才 commit/push。
- commit 前跑 `git status`，确认没有把 `*.ckpt`、音频或 `分离输出/` 带进去。
- 新增 yaml 结构文件要入库，权重不入库。
- **授权系统相关：私钥、卡密清单、签好的 license 样例一律不入库**（见 §0 铁规则 3）。
