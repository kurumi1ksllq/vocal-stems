# Issue #4:级联任务产物汇总到单一任务文件夹

## 目标

级联任务(整曲→分轨→去混响、整曲→分轨→去和声)只产出一个任务文件夹
`<时间戳>_<歌名>_<最后一步标签>`,各步骤产物进 `step1/`、`step2/` 子目录。
单步任务统一为同构(只有 `step1/`)。

## 背景

现状:级联每步各自 `make_out_dir()` 建一个平级目录,第一步目录名还带桌面端上传
临时编号(`6c8d6ca4513c_分轨`),用户按歌名找不到,误以为第一步结果丢了。
诊断结论(2026-12-02):文件都在,只是散在两个目录且命名不可读。

## 输出结构(定稿,2026-12-02 review 后修订)

```
分离输出/<ts>_<歌名>_<最后一步标签>/
├── step1/        ← 第一步交付产物(wav 平铺在 stepN 里)
├── step2/        ← 第二步交付产物
├── mp3_试听/     ← 全部 stepN 的 wav 各转一份 mp3(平铺,带 stepN 前缀)
└── stepN/        ← 内部目录:模型原始输出(_prep_input.wav, step1_kimft/ 等)
```

- **交付文件号 = 任务内步骤号**(变更点,原定稿「保留现有命名」作废):
  stepN 里的交付文件前缀为 `0N_`,级联时恰好回到 01/02/03 历史命名,
  单步时统一 01_(去混响单步产出 01_去混响_*.wav)。
  理由:「文件夹号=文件号」零歧义,与用户对 stepN 的直觉一致;
  classify()/pick_stem() 按标签匹配,不受前缀影响,已实测。
- mp3_试听 放任务文件夹根部(一处试听所有步骤);文件名加 stepN 前缀防同名。
- mp3 导出收敛到入口最后一步统一做;前置步骤不导(级联中途失败不会留下
  半套 mp3)。单步任务在入口收尾时导。
- 内部中间目录(_prep_input.wav、step1_kimft/、_in/)进对应 stepN/ 内部,
  以 `_` 开头或与交付命名共存;scanStems 只收 .wav 且排除 `_` 开头——
  stepN 子目录本身不带 `_` 前缀,内部模型目录递归时排除。

## 设计决策

1. **任务文件夹在第一次 make_out_dir 时创建,后续步骤复用**:
   `C.begin_task(src, tag)` 返回任务根;级联调用方把 tag 固定为「最后一步」的标签。
   - 级联:svc_dereverb/svc_karaoke 先 begin_task(整曲, "去混响"/"去和声"),
     再把任务根传给前置步骤。
2. **交付写入点集中**:各脚本的交付文件从「直接写 out_dir」改成写
   `C.step_dir(task_root, n)` 返回的 stepN 目录;模型内部 store_dir 与
   _prep_input.wav 也放 stepN 里(收敛追溯材料,免得任务根被中间文件污染)。
3. **单步=step1**:无级联时脚本走同一原语,只有 step1,统一心智。
4. **历史目录兼容**:桌面端 scanStems/listLibrary 改为递归(深度≤3),
   平铺旧目录与 stepN 新目录都能读;findOutputDir 仍按目录名认领(不变)。
5. **CLI --out 不变**:级联内部共享同一 OUT_ROOT。

## 边界

- 不改授权、打包白名单、模型路由、融合(已删)逻辑。
- 不迁移历史目录;旧目录保持原样可读。
- 桌面端 UI 组件不改布局,只改数据来源(scanStems 递归)。

## 验收

1. `svc_dereverb.py 整曲.mp3 --from-vocals` 产生单一目录:
   step1/01_人声_kimft.wav + 01_伴奏_kimft.wav,step2/02_去混响_*.wav + 02_混响成分_*.wav
2. `svc_karaoke.py 整曲.mp3 --from-mix` 产生单一目录:
   step1/01_人声_kimft.wav,step2/02_纯主唱_anvuew.wav + 02_和声_anvuew.wav
3. 单步 `svc_stems.py x.wav` 只有 step1/(01_人声 + 01_伴奏);单步去混响/去和声同理(step1 + 01_ 前缀)
4. mp3_试听 含 step1_01_人声_kimft.mp3 等全步骤试听;级联中途失败不产生半套 mp3
5. 桌面端 scanStems 能从 stepN 子目录读出文件;旧平铺目录仍可读
6. `pnpm verify`、`pnpm test` 全绿

## 裁剪

- 无 CI workflow(仓库没有 .github/workflows),验收 6 以本地 pnpm verify/test 代替;
  按 FLOW「无 CI」条款本应自动补最小 workflow,但本 PR 打包搬迁时已有独立决定,
  不在本 issue 范围内新增,PR 描述已点明。

## 变更点

1. **交付文件号 = 任务内步骤号**(替代原定稿「保留现有命名」):
   review 发现原定稿与实现(0N_ 前缀)冲突;裁决保留实现——文件夹号与文件号一致
   零歧义,且级联时自然回到历史 01/02/03 命名。spec §输出结构与验收 1/3 已同步。
2. **mp3 导出收敛到入口最后一步**:review 指出前置步骤各自导出会在级联中途失败时
   留下半套 mp3;已改为入口统一导出,验收 4 补充该语义。
3. **review 修复**(2026-12-02 双轴):findOutputDir 由「jobId 过滤(实为巧合)」改为
   「jobId=uploadId 代码保证」;normalizeStems 未知 key 改抛错(与 parse_stems 同语义);
   task_stem_dirs/list_deliverables 的 OSError 加警告行;假引擎集成测试正式入库
   tools/test-output-layout.py。
