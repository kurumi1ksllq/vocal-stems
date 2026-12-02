#!/usr/bin/env python
# -*- coding: utf-8 -*-
# SPDX-License-Identifier: LicenseRef-PolyForm-Strict-1.0.0
# Copyright (c) 2026 kurumi1ksllq
# PolyForm Strict 1.0.0: 允许阅读与个人非商业实验, 禁止分发/修改/商用。
# 完整条款见仓库根目录 LICENSE。本文件为原创, 不受上游 MIT 约束。

"""
svc_stems.py — ① 分轨(可选:只出人声 / 出指定乐器轨)

模型路由由「选中了哪些轨」决定,不是两个脚本:

    只勾「人声」           → 单轨模型 Kim-FT(mel_band_roformer)
                             最快、人声最准,顺便给出伴奏(= 原曲 - 人声)
    勾了任意一条乐器轨     → 多轨模型 BS-Roformer SW(bs_roformer, num_stems=6)
                             一次出全六轨,再挑出勾中的那几条

不用「人声走 A、乐器走 B」的混合方案:两条轨来自不同模型时相位和残差都对不齐,
拼不回原曲。一套模型出全家,才谈得上叠加还原。

用法:
    python svc_stems.py 整曲.wav                        # 默认只出人声 + 伴奏
    python svc_stems.py 整曲.wav --stems vocals         # 同上
    python svc_stems.py 整曲.wav --stems drums,bass     # 走多轨模型,只交这两条
    python svc_stems.py 整曲.wav --stems vocals,guitar  # 多轨模型,人声+伴奏+吉他

输出目录(<项目>/分离输出/<时间戳>_<文件名>_分轨/):
    step1/01_人声_<模型>.wav        勾了人声才有
    step1/01_伴奏_<模型>.wav        勾了人声才顺带给出(原曲 - 人声)
    step1/01_鼓_<模型>.wav          勾了鼓才有
    step1/01_贝斯 / 01_吉他 / 01_钢琴 / 01_其他乐器_<模型>.wav
    mp3_试听/
"""
import argparse
import os
import shutil
import sys

# 直接跑脚本时本文件所在目录不在 sys.path,显式补上,
# 这样 `python svc/svc_stems.py` 和 `python -m svc.svc_stems` 都能用。
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import svc_common as C

# (model_type, config, ckpt, 子目录, 短名)
#
# 2026-11-17: 两套模型,按选中的轨路由,各自只跑**一个**模型。
#   单轨 Kim-FT(unwa): Multisong vocals SDR 11.06, 228.2M 参数。
#   多轨 BS-Roformer SW: 六轨一次出全,vocals 11.30 / drums 14.11 / bass 14.62。
# 没有并联、没有融合。一套模型出一份结果 —— 融合是给同架构多模型准备的,
# 现在两套都只有一条,留着那套逻辑只会多跑一遍 MATLAB 式的对齐与 STFT。
VOCAL_STEPS = [
    ("mel_band_roformer", "config_mel_band_roformer_kimft.yaml",
     "kimmel_unwa_ft2.ckpt", "step1_kimft", "kimft"),
]

MULTI_STEPS = [
    ("bs_roformer", "config_bs_roformer_sw6.yaml",
     "BS-Rofo-SW-Fixed.ckpt", "step1_sw6", "sw6"),
]

# 多轨模型一次吐出的全部轨(顺序无关,need 只用来校验齐不齐)
# instrumental 不在这六轨里,但 inference.py 的 --extract_instrumental 会额外
# 补一条 原曲 - vocals,所以也收进来 —— 勾了人声就要顺带给伴奏。
MULTI_STEM_KEYS = ("vocals", "drums", "bass", "guitar", "piano", "other", "instrumental")

# 兼容旧引用: 级联脚本曾用 len(svc_stems.STEPS)
STEPS = VOCAL_STEPS


def build_steps(steps, need):
    return [dict(model_type=m, cfg=c, ckpt=k, sub=s, short=sh, need=need)
            for m, c, k, s, sh in steps]


def plan(selected):
    """按选中的轨决定跑哪套模型,返回 (steps, need, is_multi)。"""
    if C.needs_multi(selected):
        return (build_steps(MULTI_STEPS, MULTI_STEM_KEYS), MULTI_STEM_KEYS, True)
    return (build_steps(VOCAL_STEPS, ("vocals", "instrumental")),
            ("vocals", "instrumental"), False)


def process_one(src, args, task_root=None):
    """跑一次分轨。

    task_root 为空时自己建一个单步任务文件夹(只有 step1)并收尾(导 mp3);
    级联调用方传入已有任务根,产物进它的 step1/,mp3 交给级联入口统一导。
    返回任务根路径。
    """
    selected = C.parse_stems(getattr(args, "stems", None))
    steps, need, is_multi = plan(selected)

    standalone = task_root is None
    if standalone:
        task_root = C.begin_task(src, "分轨")
    s1 = C.step_dir(task_root, 1)

    name = os.path.basename(src)
    C.say(f"\n{'=' * 60}\n[分轨] {name}")
    C.say(f"  选中: {'、'.join(C.stem_label(k) for k in selected)}  →  "
          f"{'多轨模型' if is_multi else '单轨模型'}({len(steps)} 个)")
    C.say(f"任务目录: {task_root}\n")

    prep = os.path.join(s1, "_prep_input.wav")
    C.say("[1/3] 输入响度规范化…")
    C.prepare_input(src, prep)

    C.say(f"[2/3] 分离 × {len(steps)} 模型…")
    res = C.run_inference(steps, prep, s1)

    # 同一轨可能来自多个模型(以后加模型时),按轨聚合
    per_stem = {}
    for step in steps:
        short = step["short"]
        for key, path in res[short].items():
            if key in need:
                per_stem.setdefault(key, {})[short] = path

    # 只归档「勾中的」+ 人声的伴奏伴生。
    # 多轨模型一次算全六轨,但没勾的那几条不该塞进用户目录 ——
    # 五条没要求的轨既碍事又占磁盘,而且容易让人以为是自己要的。
    want = list(selected)
    if "vocals" in want and "instrumental" not in want:
        want.append("instrumental")

    C.say("[3/3] 归档交付轨 → step1/…")
    made = {}
    for key in want:
        sources = per_stem.get(key)
        if not sources:
            C.say(f"  [警告] 模型没有产出「{C.stem_label(key)}」,跳过")
            continue
        files = {}
        for short, path in sources.items():
            dst = C.stem_filename(s1, key, short)
            shutil.copy2(path, dst)
            files[short] = dst
        made[key] = files

    if not made:
        raise RuntimeError("没有任何选中的轨可以交付")

    if standalone and not args.no_mp3:
        mp3_dir = C.export_mp3(task_root)
        C.say(f"试听 mp3: {mp3_dir}")

    C.say(f"\n完成 → {task_root}")
    for line in C.list_deliverables(task_root):
        C.say(line)
    return task_root


def main():
    C.setup_stdout()
    p = argparse.ArgumentParser(
        description="分轨:只选人声走单轨模型,选了乐器轨走多轨模型")
    p.add_argument("input", help="音频文件或目录")
    p.add_argument("--stems", default=None,
                   help="要分离的轨,逗号分隔。可选: "
                        + ", ".join(C.STEM_KEYS)
                        + "。默认 vocals(只出人声,顺带给伴奏)")
    C.add_common_args(p)
    args = p.parse_args()
    C.apply_common_args(args)

    # 参数错误要在开跑第一个文件之前就炸,别跑完一首才发现拼错
    C.parse_stems(args.stems)

    for src in C.list_dir_input(os.path.abspath(args.input)):
        try:
            process_one(src, args)
        except Exception as e:
            C.say(f"  [失败] {os.path.basename(src)}: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
