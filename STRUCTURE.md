<!-- SPDX-License-Identifier: LicenseRef-PolyForm-Strict-1.0.0 -->
# 项目结构对照表 —— 工作区 ↔ 打包产物

一句话：**工作区根目录里「运行时会用到的那一部分」，和打包后
`win-unpacked/resources/runtime/` 是同一个形状。** 别的地方（训练、文档、
上游脚本）只存在于工作区，不会进包。

打包产物在 [`web/release/`](web/release/)（gitignore，不入库）。

---

## 1. 顶层全景

```
vocal-stems/                      ← 工作区根（= 开发态 MSST）
│
├──────────────────────────────────────────────── ① 运行时切片（会进包）
│   bin/ffmpeg.exe                → resources/runtime/bin/ffmpeg.exe
│   svc/                          → resources/runtime/svc/
│   utils/                        → resources/runtime/utils/
│   models/                       → resources/runtime/models/
│   inference.py                  → resources/runtime/inference.py
│   ensemble.py                   → resources/runtime/ensemble.py
│   分离输出/                     → win-unpacked/分离输出/   （可写产物目录，运行时才建）
│
├──────────────────────────────────────────────── ② 本机环境（不进包）
│   .venv/                        Python 3.11 虚拟环境（uv 建，无 pip）
│   __pycache__/ 各层缓存          （已清理，跑起来会重新长）
│
├──────────────────────────────────────────────── ③ 文档 / 素材（不进包）
│   docs/                         仅剩 ensemble.md + pretrained_models.md
│   test_input/                   冒烟素材（不入库）
│   拖拽启动/                     4 个 .bat 拖拽入口（GBK + CRLF）
│   tools/ffmpeg/                 随包分发的 ffmpeg 权威副本（exe 不入库）
│   tools/check-layout.mjs        布局一致性自检
│   tools/audit-imports.py        推理链路依赖审计
│   web/                          Electron 桌面版（独立 pnpm monorepo）
│
└── README.md  AGENTS.md  STRUCTURE.md  LICENSE
    pyproject.toml  requirements.txt  THIRD-PARTY-NOTICES.md
    .gitignore  .gitattributes
```

### 2026-11 裁剪掉了什么

训练/验证链路整体删除，因为本机从未用过、依赖也一个没装：

| 已删                                            | 原来是什么                                                                                                |
| ----------------------------------------------- | --------------------------------------------------------------------------------------------------------- |
| `train.py` `train_ddp.py` `train_accelerate.py` | 训练入口                                                                                                  |
| `valid.py` `valid_ddp.py`                       | 验证入口                                                                                                  |
| `configs/`（47 个）                             | 上游训练用模型配置 —— **运行时不读它**，推理读 `models/*.yaml`                                            |
| `gui/`（7 个）                                  | 上游 wxPython GUI，wxPython 未装，本来就跑不了                                                            |
| `scripts/`（9 个）                              | 数据集转换、配置脱敏等训练辅助                                                                            |
| `tests/`（2 个）                                | 上游「配置自检」，不是单测套件                                                                            |
| `docs/` 里 8 篇                                 | dataset_types / augmentations / LoRA / gui / test / changes / bs_roformer_info / mel_roformer_experiments |
| `utils/{dataset,losses,metrics,muon}.py`        | 推理链路完全不可达（`audit-imports.py` 静态验证）                                                         |
| `models/` 里 8 个 yaml                          | 三件套 STEPS 未引用的模型配置                                                                             |

保留 `utils/{audio_utils,model_utils,settings}.py` —— 这三个是 `inference.py` 的硬依赖。
保留 `models/` 下全部 `.py` 模型实现 —— `get_model_from_config` 是统一分派点，
删了会让 `elif` 链指向不存在的文件。但**只有 `mel_band_roformer` 与 `bs_roformer`
有配套权重与配置**，其余模型调用会因缺文件失败。

---

## 2. ① 运行时切片：逐项对照

打包脚本 [`web/scripts/prepare-runtime.mjs`](web/scripts/prepare-runtime.mjs)
把工作区这几个位置拷进 `web/runtime/`，electron-builder 再把 `web/runtime/`
整个塞成 `resources/runtime`。

| 打包后路径                         | 工作区来源                                   | 内容                                                                                                     |
| ---------------------------------- | -------------------------------------------- | -------------------------------------------------------------------------------------------------------- |
| `resources/runtime/inference.py`   | `inference.py`                               | 单模型推理（含 `model.float()` 本地补丁）                                                                |
| `resources/runtime/ensemble.py`    | `ensemble.py`                                | 融合（含 `mag_median_fft` / `mag_avg_fft`）                                                              |
| `resources/runtime/svc/*.py`       | `svc/`                                       | 三件套 + `svc_common.py`（授权实施后多一个 `license_guard.py`）                                          |
| `resources/runtime/manifest.json`  | 打包时生成                                   | 完整性清单（`.py`/`.pyd` 的 sha256 + 签名）。**未实施**，见 [`docs/licensing.md`](docs/licensing.md) §10 |
| `resources/runtime/utils/*.py`     | `utils/`                                     | `inference.py` 的依赖（只带 `.py`）                                                                      |
| `resources/runtime/models/`        | `models/`                                    | `*.ckpt` 权重 + `*.yaml` 结构 + `*.py` 实现 + 子包                                                       |
| `resources/runtime/bin/ffmpeg.exe` | `bin/ffmpeg.exe` ⇢ `tools/ffmpeg/ffmpeg.exe` | 195 MB，硬链接，不占第二份磁盘                                                                           |
| `resources/runtime/python/`        | `.venv/` 的 base CPython + `site-packages`   | 4.9 GB，打包时组装，工作区没有对应目录                                                                   |

### 为什么工作区要有 `bin/`

`svc/svc_common.py` 里 `MSST = svc/ 的上一层`，ffmpeg 只认两处：

```
<MSST>/bin/ffmpeg.exe              ← 打包后：resources/runtime/bin/ffmpeg.exe
<MSST>/tools/ffmpeg/ffmpeg.exe     ← 开发态：仓库里那份
```

开发态的 `MSST` 就是工作区根，所以根下必须有 `bin/ffmpeg.exe`，代码路径
才和打包后**完全一致**（不再靠 `VS_FFMPEG` 或硬编码兜底）。这个文件是
指向 `tools/ffmpeg/ffmpeg.exe` 的**硬链接**（`LinkType: HardLink`），
同一份数据两个名字，删除其一不影响另一。`bin/*.exe` 已在 `.gitignore`。

### `分离输出/` 两边都在

| 场景     | 写到哪里                                           | 由谁决定                                                                                         |
| -------- | -------------------------------------------------- | ------------------------------------------------------------------------------------------------ |
| 工作区跑 | `<仓库根>/分离输出/`                               | `svc_common.OUT_ROOT`（`MSST/分离输出`）                                                         |
| 打包后跑 | `<安装目录>/分离输出/` 即 `win-unpacked/分离输出/` | [`web/apps/desktop/src/main/index.ts`](web/apps/desktop/src/main/index.ts) 的 `resolveOutRoot()` |

产物目录名两边一致：`<时间戳>_<输入文件名>_<标签>/`，wav 平铺 + `mp3_试听/`。
以 `_` 开头的中间文件（`_prep_input.wav`、`_in/`、`_in_vocals/`）不算交付物。

---

## 3. 打包产物全景

```
web/release/
├── 干声分离台-0.3.0-x64.zip     4.5 GB，最终分发物
├── builder-debug.yml
└── win-unpacked/                7.5 GB，解压后的可运行目录
    ├── 干声分离台.exe           250 MB（Electron 壳）
    ├── 分离输出/                ← 运行时产物落点，和 resources 同级
    ├── locales/                 55 个 .pak（Electron 语言包）
    ├── *.dll  *.pak  *.dat  *.bin    Chromium / V8 / ANGLE 运行时
    └── resources/               6.6 GB
        ├── app.asar             1.1 MB —— 只有 JS
        │   ├── dist-electron/main/index.cjs       ← web/apps/desktop/src/main/
        │   ├── dist-electron/preload/index.cjs    ← web/apps/desktop/src/preload/
        │   ├── dist/                              ← web/apps/desktop/src/renderer/ 的 vite 产物
        │   └── package.json
        ├── runtime/             6.5 GB —— 见 §2
        │   ├── bin/ffmpeg.exe          195 MB
        │   ├── models/                1502 MB（5 个权重 + 结构）
        │   ├── python/                4882 MB（CPython + torch 等）
        │   ├── svc/  utils/          ≈ 0 MB（纯 .py）
        │   └── inference.py  ensemble.py
        └── drizzle/             ← web/packages/shared/drizzle/ 的迁移 SQL
            └── 20261116051450_mushy_sunset_bain/{migration.sql,snapshot.json}
```

`app.asar` 故意只有 JS：`electron-builder.config.ts` 把 `files` 收成
`dist/**` + `dist-electron/**` + `package.json`，`node_modules` 全排除
（依赖已被 vite/rolldown 打平进两个 `.cjs`）。Python、权重、迁移全都走
`extraResources`。

---

## 4. Web 源码 ↔ 打包落点

`web/` 是独立 pnpm monorepo，源码树和 `app.asar` 的对应关系：

| 源码                                    | 打包落点                                   | 说明                                                |
| --------------------------------------- | ------------------------------------------ | --------------------------------------------------- |
| `web/apps/desktop/src/main/*.ts`        | `app.asar/dist-electron/main/index.cjs`    | 主进程，CJS 单文件                                  |
| `web/apps/desktop/src/preload/index.ts` | `app.asar/dist-electron/preload/index.cjs` | IPC 桥                                              |
| `web/apps/desktop/src/renderer/**`      | `app.asar/dist/`                           | React 19，vite 产物                                 |
| `web/packages/shared/**`                | 被上面两者打进 bundle                      | 类型 + Hono 路由 + Drizzle schema，**没有独立产物** |
| `web/packages/ui/**`                    | 同上（组件被 renderer import）             | shadcn 组件                                         |
| `web/packages/shared/drizzle/`          | `resources/drizzle/`                       | `extraResources` 原样拷贝                           |
| `web/runtime/`                          | `resources/runtime/`                       | `prepare:runtime` 生成，6.5 GB                      |
| `web/e2e/`、`web/**/test/`              | —                                          | 测试，不进包                                        |

三条**不产生独立文件**的规则（容易误判成「打包漏了」）：

1. `packages/shared` 和 `packages/ui` 没有 `dist/`，它们是被 `apps/desktop`
   的 vite 直接吃进 bundle 的 workspace 包。
2. `dist-electron/` 只在构建后出现，源码里没有。
3. `runtime/` 是 `pnpm prepare:runtime` 的产物，`pnpm install` 之后并不存在。

---

## 5. 三条链路各自的根

代码里三个 `ROOT` 概念，混起来最容易看不懂：

| 名字            | 工作区              | 打包后                | 谁在用                                                                     |
| --------------- | ------------------- | --------------------- | -------------------------------------------------------------------------- |
| 仓库根 / `MSST` | `vocal-stems/`      | `resources/runtime/`  | `svc_common.MSST`（= `svc/` 上一层）                                       |
| `appRoot`       | 仓库根              | `resources/runtime/`  | 主进程 [`index.ts`](web/apps/desktop/src/main/index.ts) `resolveAppRoot()` |
| `repoRoot`      | 仓库根              | 不存在（构建期概念）  | [`prepare-runtime.mjs`](web/scripts/prepare-runtime.mjs) `web/` 上一层     |
| `outRoot`       | `<仓库根>/分离输出` | `<安装目录>/分离输出` | `svc_common.OUT_ROOT` / `resolveOutRoot()`                                 |

`MSST` 和 `appRoot` 是**同一个东西的两种叫法**，都是「运行时根」——
这正是工作区根下要有 `bin/ svc/ utils/ models/ inference.py ensemble.py`
的原因：主进程对两种形态走同一套路径拼接，不需要分支。

---

## 6. 自检：结构没漂

一条命令：

```bash
node tools/check-layout.mjs        # 退出码 0 = 一致，非 0 = 漂了
```

它查五件事：

1. 工作区根六项切片齐不齐（`bin/ svc/ utils/ models/ inference.py ensemble.py`）
2. 打包产物里同样六项是不是同名同类型（没打包就跳过这段）
3. `bin/ svc/ utils/ models/` 的**一级条目**两边是否逐一对应
   —— 这条能抓到「新增了文件但 `prepare-runtime.mjs` 的拷贝清单没跟上」
4. `bin/ffmpeg.exe` 与 `tools/ffmpeg/ffmpeg.exe` 是否还是同一份数据（`nlink ≥ 2`）
5. 顶层有没有冒出未登记的目录/文件

手动版（脚本不在或想单点验）：

```bash
# svc_common 解析出的路径是否落在工作区根
.venv/Scripts/python.exe -c "import sys;sys.path.insert(0,'svc');import svc_common as C;print(C.MSST,C.FFMPEG,C.MODELS)"

# ffmpeg 真的是硬链接、真能跑
.venv/Scripts/python.exe -c "import os;print(os.stat('bin/ffmpeg.exe').st_nlink)"
bin/ffmpeg.exe -version | head -1

# 三件套入口还活着
.venv/Scripts/python.exe svc/svc_stems.py --help | head -1
```

> `svc/` 和 `utils/` 的条目一致性只在**一侧**有新增时才有意义：
> `prepare-runtime.mjs` 对 `svc/` 用的是**白名单**（5 个固定文件名），
> 对 `utils/` 用的是「所有 `.py`」。所以往 `svc/` 加新脚本必须同步改
> [`prepare-runtime.mjs`](web/scripts/prepare-runtime.mjs) 的数组，否则打包会缺文件，
> 而 `check-layout.mjs` 会当场报出来。

---

## 7. 别做的事

- **不要再把 `configs/` 当推理配置目录**。上游 README 写 `--config_path configs/...`，
  但本地三件套读的是 `models/*.yaml`（`svc_common.MODELS`）。`configs/` 已于
  2026-11 删除，因为运行时代码 0 处引用它。
- **不要删 `models/` 下的模型实现 `.py`**，哪怕"当前用不到"。`utils/settings.py`
  的 `get_model_from_config` 是按 `model_type` 的 elif 链，删任何一个文件都会让
> 那条分支在调用时报 `ModuleNotFoundError`。要减体积就删 `.yaml`/`.ckpt`，别删代码。
- **不要把 `web/runtime/` 提交进 git**。6.5 GB，`prepare:runtime` 随时重建。
- **不要为了「结构一致」把 `.venv` 改成 `python/`**。`resolvePython()` 的候选
  顺序是 `python/python.exe` → `python/bin/python3` → `.venv/Scripts/python.exe`，
  开发态就该落 `.venv`，打包态落 `python/`，两者都合法。
- **不要删 `bin/` 只留 `tools/ffmpeg/`**。删了 `svc_common` 的
  `<MSST>/bin/ffmpeg.exe` 第一候选就落空，开发态与打包态的代码路径重新分叉。
- **`tools/ffmpeg/ffmpeg.exe` 被删掉重下之后，要重建硬链接**：
  `pnpm prepare:runtime` 若走了下载分支，会新建一个 inode，`bin/ffmpeg.exe`
  就从「同一份数据」变成「悬空链接」。重建（PowerShell，硬链接不需要管理员）：

  ```powershell
  Remove-Item bin\ffmpeg.exe -Force
  New-Item -ItemType HardLink -Path bin\ffmpeg.exe -Target tools\ffmpeg\ffmpeg.exe
  ```

  校验：`.venv/Scripts/python.exe -c "import os;print(os.stat('bin/ffmpeg.exe').st_nlink)"`
  输出 `2` 才算成功。`node tools/check-layout.mjs` 的第 4 项也会报。
