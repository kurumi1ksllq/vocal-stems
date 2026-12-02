#!/usr/bin/env python
# -*- coding: utf-8 -*-
# SPDX-License-Identifier: LicenseRef-PolyForm-Strict-1.0.0
# Copyright (c) 2026 kurumi1ksllq
# PolyForm Strict 1.0.0: 允许阅读与个人非商业实验, 禁止分发/修改/商用。
# 完整条款见仓库根目录 LICENSE。本文件为原创, 不受上游 MIT 约束。

"""
svc_karaoke.py — ② 去和声(纯主唱 / 和声)

单模型:anvuew 的 BS-RoFormer karaoke,一次出「纯主唱」+「和声(背景人声)」。
Multisong lead SDR 10.23,比原先 anvuew+gabox 双模型融合只低 0.1 档,
但省掉一半推理时间和一整套融合。

输入要求:人声轨(含和声)。三种给法:
    python svc_karaoke.py 人声.wav                直接给人声文件
    python svc_karaoke.py 人声目录/                目录里每个音频当人声处理
    python svc_karaoke.py 整曲.mp3 --from-mix      先跑分轨拿到人声,再自动去和声

输出目录(<项目>/分离输出/<时间戳>_<文件名>_去和声/):
    stepN 子目录里的交付文件号 = 任务内步骤号:
        --from-mix 级联: step1/01_人声_*.wav, step2/02_纯主唱_*.wav + 02_和声_*.wav
        直接给人声:      step1/01_纯主唱_*.wav + 01_和声_*.wav
    mp3_试听/

用法:
    python svc_karaoke.py <人声文件或目录> [--from-mix] [--bigshifts 1]
                          [--out 输出根目录] [--no-mp3]
"""
import argparse
import os
import shutil
import sys

# 直接跑脚本时本文件所在目录不在 sys.path,显式补上,
# 这样 `python svc/svc_karaoke.py` 和 `python -m svc.svc_karaoke` 都能用。
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import svc_common as C

# (model_type, config, ckpt, 子目录, 短名, 交付序号)
#
# 2026-11-17: 从「anvuew + gabox 双模型融合」改成只跑 anvuew。
# 理由:融合那套是给同架构/跨架构互补多模型准备的,这里两个模型融合后
# 与单 anvuew 只差 0.1 档 lead SDR(10.36 对 10.23),却要多跑一遍推理
# 加一遍 STFT 融合。现在整个程序每类任务只跑一个模型。
# 注意 inference.py 加载后会 model.float(),计算仍是 fp32,fp16 权重只省磁盘。
STEPS = [
    ("bs_roformer", "karaoke_bs_roformer_anvuew.yaml",
     "karaoke_bs_roformer_anvuew_fp16.ckpt", "step2_anvuew", "anvuew", "02"),
]


def build_steps():
    return [dict(model_type=m, cfg=c, ckpt=k, sub=s, short=sh, seq=q,
                 need=("vocals", "instrumental"))
            for m, c, k, s, sh, q in STEPS]


def run_karaoke(vocals_path, out_root_hint, args, task_root=None, stem_step=1):
    """对单个人声文件跑去和声,返回 (任务根目录, 是否收尾)。

    task_root 为空时自己建单步任务文件夹,本步就是 step1,并负责收尾(导 mp3);
    级联调用方传入 task_root 与 stem_step=2,收尾交给级联入口 —— mp3 只在
    所有步骤完成后统一导一遍。
    stem_step 是本步骤在任务里的编号:级联 --from-mix 是 2,单步是 1。
    """
    standalone = task_root is None
    if standalone:
        task_root = C.begin_task(vocals_path, "去和声")
    sn = C.step_dir(task_root, stem_step)

    name = os.path.basename(vocals_path)
    C.say(f"\n{'=' * 60}\n[去和声] {name}")
    C.say(f"任务目录: {task_root}\n")

    # 人声输入统一成 44.1k float32 立体声,并保留一份 _prep_input 便于追溯
    prep = os.path.join(sn, "_prep_input.wav")
    C.prepare_input(vocals_path, prep)

    in_dir = os.path.join(sn, "_in_vocals")
    os.makedirs(in_dir, exist_ok=True)
    shutil.copy2(prep, os.path.join(in_dir, "vocals.wav"))

    C.say(f"[去和声] 纯主唱/和声 分离 → step{stem_step}/…")
    res = C.run_inference(build_steps(), in_dir, sn)

    num = f"{stem_step:02d}"
    for step in build_steps():
        short = step["short"]
        stems = res[short]
        lead = os.path.join(sn, f"{num}_纯主唱_{short}.wav")
        back = os.path.join(sn, f"{num}_和声_{short}.wav")
        shutil.copy2(stems["vocals"], lead)
        shutil.copy2(stems["instrumental"], back)
        C.say(f"  纯主唱 → step{stem_step}/{os.path.basename(lead)}")
        C.say(f"  和声   → step{stem_step}/{os.path.basename(back)}")

    # mp3 导出由调用方(main/级联入口)在收尾统一做;这里不导
    C.say(f"\n完成 → {task_root}")
    for line in C.list_deliverables(task_root):
        C.say(line)
    return task_root


def vocals_from_mix(src, args, task_root):
    """--from-mix:先跑分轨取人声当输入。

    只请求 vocals,让 svc_stems 走单轨模型(Kim-FT)—— 级联要的是最准的人声,
    不是六轨全套。分轨产物写进级联任务文件夹的 step1/。
    """
    import svc_stems
    C.say(f"\n[前置] 先从整曲分离人声: {os.path.basename(src)}")
    prev = getattr(args, "stems", None)
    args.stems = "vocals"
    try:
        stems_dir = svc_stems.process_one(src, args, task_root=task_root)
    finally:
        args.stems = prev
    vocal = C.pick_stem(stems_dir, "vocals")
    if vocal is None:
        raise RuntimeError("分轨没有产出人声,无法继续去和声")
    C.say(f"[前置] 用人声: {os.path.basename(vocal)}")
    return vocal


def main():
    C.setup_stdout()
    p = argparse.ArgumentParser(description="去和声:从人声(含和声)中分出纯主唱与和声")
    p.add_argument("input", help="人声文件或目录;配合 --from-mix 可传整曲")
    p.add_argument("--from-mix", action="store_true",
                   help="输入是整曲:先跑分轨取人声,再去和声")
    C.add_common_args(p)
    args = p.parse_args()
    C.apply_common_args(args)

    for src in C.list_dir_input(os.path.abspath(args.input)):
        try:
            if args.from_mix:
                # 级联入口:任务文件夹以「去和声」命名,分轨进 step1,去和声进 step2
                task_root = C.begin_task(src, "去和声")
                vocals = vocals_from_mix(src, args, task_root)
                run_karaoke(vocals, None, args, task_root=task_root, stem_step=2)
                if not args.no_mp3:
                    C.say(f"试听 mp3: {C.export_mp3(task_root)}")
            else:
                task_root = run_karaoke(src, None, args)
                if not args.no_mp3:
                    C.say(f"试听 mp3: {C.export_mp3(task_root)}")
        except Exception as e:
            C.say(f"  [失败] {os.path.basename(src)}: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
