#!/usr/bin/env python
# -*- coding: utf-8 -*-
# SPDX-License-Identifier: LicenseRef-PolyForm-Strict-1.0.0
# Copyright (c) 2026 kurumi1ksllq
# PolyForm Strict 1.0.0: 允许阅读与个人非商业实验, 禁止分发/修改/商用。
# 完整条款见仓库根目录 LICENSE。本文件为原创, 不受上游 MIT 约束。

"""
svc_dereverb.py — ③ 去混响(noreverb / reverb)

单模型:anvuew 的 BS-RoFormer dereverb,去掉人声里的混响。
输出:
    noreverb.wav  去混响后的人声
    reverb.wav    被去掉的混响成分(原声 - noreverb)

输入建议给「纯主唱」或「人声干声」。也可以:
    python svc_dereverb.py 人声.wav
    python svc_dereverb.py 人声目录/
    python svc_dereverb.py 整曲.mp3 --from-vocals      先跑分轨取人声再去混响
    python svc_dereverb.py 整曲.mp3 --from-karaoke     分轨 → 去和声取纯主唱 → 去混响

输出目录(<项目>/分离输出/<时间戳>_<文件名>_去混响/):
    stepN 子目录里的交付文件号 = 任务内步骤号:
        --from-vocals 级联: step1/01_人声_*.wav, step2/02_去混响_*.wav + 02_混响成分_*.wav
        --from-karaoke 级联: step1/01_人声_*.wav, step2/02_纯主唱_*.wav,
                            step3/03_去混响_*.wav + 03_混响成分_*.wav
        直接给人声: step1/01_去混响_*.wav + 01_混响成分_*.wav
    mp3_试听/

用法:
    python svc_dereverb.py <人声文件或目录> [--bigshifts 1] [--out 输出根目录] [--no-mp3]
"""
import argparse
import os
import shutil
import sys

# 直接跑脚本时本文件所在目录不在 sys.path,显式补上,
# 这样 `python svc/svc_dereverb.py` 和 `python -m svc.svc_dereverb` 都能用。
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import svc_common as C

STEP = dict(
    model_type="bs_roformer",
    cfg="config_dereverb_bs_roformer_anvuew.yaml",
    ckpt="dereverb_bs_roformer_anvuew_sdr_22.5050_fp16.ckpt",
    sub="step3_dereverb",
    short="anvuew_dereverb",
    need=("noreverb",),
)


def run_dereverb(src, args, task_root=None, stem_step=1):
    """跑一次去混响,返回任务根目录。

    task_root 为空时自己建单步任务文件夹(产物在 step1/);
    级联调用方传入已有任务根与步骤编号,产物进它的 stepN/。
    """
    if task_root is None:
        task_root = C.begin_task(src, "去混响")
    sn = C.step_dir(task_root, stem_step)

    name = os.path.basename(src)
    C.say(f"\n{'=' * 60}\n[去混响] {name}")
    C.say(f"任务目录: {task_root}\n")

    prep = os.path.join(sn, "_prep_input.wav")
    C.say("[去混响] 输入响度规范化…")
    C.prepare_input(src, prep)

    C.say(f"[去混响] 推理 → step{stem_step}/…")
    in_dir = os.path.join(sn, "_in")
    os.makedirs(in_dir, exist_ok=True)
    shutil.copy2(prep, os.path.join(in_dir, "vocals.wav"))
    stems = C.run_inference([STEP], in_dir, sn)[STEP["short"]]

    stem_num = f"{stem_step:02d}"
    dry = os.path.join(sn, f"{stem_num}_去混响_{os.path.splitext(name)[0]}.wav")
    shutil.copy2(stems["noreverb"], dry)
    C.say(f"  去混响 → step{stem_step}/{os.path.basename(dry)}")

    # 混响成分 = 输入 - noreverb(两个都是 44.1k float32 立体声,长度已对齐)
    import soundfile as sf
    import numpy as np
    a, sr = sf.read(prep, always_2d=True, dtype="float32")
    b, _ = sf.read(dry, always_2d=True, dtype="float32")
    n = min(len(a), len(b))
    reverb = a[:n] - b[:n]
    wet = os.path.join(sn, f"{stem_num}_混响成分_{os.path.splitext(name)[0]}.wav")
    sf.write(wet, reverb, sr, subtype="FLOAT")
    C.say(f"  混响成分 → step{stem_step}/{os.path.basename(wet)}")

    # mp3 导出由调用方(main/级联入口)在收尾统一做;这里不导
    C.say(f"\n完成 → {task_root}")
    for line in C.list_deliverables(task_root):
        C.say(line)
    return task_root


def vocals_for(src, mode, args, task_root, stem_step):
    """按 --from-vocals / --from-karaoke 准备输入人声。

    前置的 svc_stems / svc_karaoke 都写进同一个级联任务文件夹,
    各占一个 stepN。返回 (输入人声路径, 下一个可用步骤编号)。
    """
    if mode == "vocals":
        import svc_stems
        C.say(f"\n[前置] 先从整曲分离人声: {os.path.basename(src)}")
        prev = getattr(args, "stems", None)
        args.stems = "vocals"
        try:
            d = svc_stems.process_one(src, args, task_root=task_root)
        finally:
            args.stems = prev
        voc = C.pick_stem(d, "vocals")
        if voc is None:
            raise RuntimeError("分轨没有产出人声")
        C.say(f"[前置] 用人声: {os.path.basename(voc)}")
        return voc, stem_step + 1

    # from-karaoke:分轨取人声 → 去和声 → 取纯主唱
    import svc_stems
    import svc_karaoke
    C.say(f"\n[前置] 先从整曲分离人声: {os.path.basename(src)}")
    prev = getattr(args, "stems", None)
    args.stems = "vocals"
    try:
        d1 = svc_stems.process_one(src, args, task_root=task_root)
    finally:
        args.stems = prev

    voc = C.pick_stem(d1, "vocals")
    if voc is None:
        raise RuntimeError("分轨没有产出人声")

    k_dir = svc_karaoke.run_karaoke(voc, None, args, task_root=task_root,
                                    stem_step=stem_step + 1)
    lead = C.pick_stem(k_dir, "纯主唱")
    if lead is None:
        raise RuntimeError("去和声没有产出纯主唱")
    C.say(f"[前置] 用纯主唱: {os.path.basename(lead)}")
    return lead, stem_step + 2


def main():
    C.setup_stdout()
    p = argparse.ArgumentParser(description="去混响:去掉人声里的混响成分")
    p.add_argument("input", help="人声文件或目录")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--from-vocals", action="store_true",
                   help="输入是整曲:先跑分轨取人声,再去混响")
    g.add_argument("--from-karaoke", action="store_true",
                   help="输入是整曲:分轨取人声 → 去和声取纯主唱 → 去混响")
    C.add_common_args(p)
    args = p.parse_args()
    C.apply_common_args(args)

    mode = "vocals" if args.from_vocals else ("karaoke" if args.from_karaoke else None)

    for src in C.list_dir_input(os.path.abspath(args.input)):
        try:
            if mode:
                # 级联入口:任务文件夹以「去混响」命名,前置各步依次进 step1/step2/…
                task_root = C.begin_task(src, "去混响")
                target, dereverb_step = vocals_for(src, mode, args, task_root, 1)
                run_dereverb(target, args, task_root=task_root, stem_step=dereverb_step)
            else:
                task_root = run_dereverb(src, args)
            if not args.no_mp3:
                C.say(f"试听 mp3: {C.export_mp3(task_root)}")
        except Exception as e:
            C.say(f"  [失败] {os.path.basename(src)}: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
