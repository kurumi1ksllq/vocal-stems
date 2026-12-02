# SPDX-License-Identifier: LicenseRef-PolyForm-Strict-1.0.0
"""issue-4 集成测试:假推理引擎驱动完整 CLI 级联(不占 GPU)。

把 svc_common.run_inference 换成"把输入复制成模型产物"的假引擎,
跑 svc_dereverb --from-karaoke 全链路(分轨→去和声→去混响),
验收任务文件夹结构与 mp3 组织。响度规范化/相减/mp3 都是真实执行。

跑法: .venv/Scripts/python.exe tools/test-output-layout.py
(依赖 test_input/ 的素材与 bin/ffmpeg.exe;AI 验证与手工验收共用)
"""
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = os.path.join(ROOT, ".tmp", "it-out")
shutil.rmtree(TMP, ignore_errors=True)
os.makedirs(TMP, exist_ok=True)

# 输入裁到 30 秒,缩短 loudnorm 与 mp3 时间
SRC = os.path.join(ROOT, "test_input", "When_You_Wish_Upon_a_Star.mp3")
CLIP = os.path.join(TMP, "song.mp3")
FF = os.path.join(ROOT, "bin", "ffmpeg.exe")
r = subprocess.run([FF, "-y", "-i", SRC, "-t", "30", "-c:a", "libmp3lame", "-q:a", "4", CLIP],
                   capture_output=True, text=True)
assert os.path.exists(CLIP) and os.path.getsize(CLIP) > 100_000, r.stderr[-300:]

sys.path.insert(0, ROOT)
from svc import svc_common as C


def fake_run_inference(steps, input_path, out_dir):
    """假引擎:把输入按 need 复制成模型产物。"""
    results = {}
    for step in steps:
        store = os.path.join(out_dir, step["sub"])
        os.makedirs(store, exist_ok=True)
        stems = {}
        for key in step["need"]:
            dst = os.path.join(store, f"{key}.wav")
            shutil.copyfile(input_path, dst)
            stems[key] = dst
        results[step["short"]] = stems
    return results


C.run_inference = fake_run_inference

import svc.svc_dereverb as D

sys.argv = ["svc_dereverb.py", CLIP, "--from-karaoke", "--out", TMP]
rc = D.main()
assert rc == 0, rc

dirs = [d for d in os.listdir(TMP) if d.endswith("_去混响")]
assert len(dirs) == 1, dirs
task = os.path.join(TMP, dirs[0])
print("任务文件夹:", dirs[0])

def rel(p):
    return os.path.relpath(p, task).replace("\\", "/")


# 只收 stepN/*.wav 顶层交付物(模型内部目录 stepN_model/ 不算)
wavs = []
for n in (1, 2, 3):
    sn = os.path.join(task, f"step{n}")
    if not os.path.isdir(sn):
        continue
    for f in sorted(os.listdir(sn)):
        if f.endswith(".wav") and not f.startswith("_"):
            wavs.append(f"step{n}/{f}")
print("wav 布局:")
for w in wavs:
    print("   ", w)

expect = [
    "step1/01_人声_kimft.wav",
    "step1/01_伴奏_kimft.wav",
    "step2/02_和声_anvuew.wav",
    "step2/02_纯主唱_anvuew.wav",
    "step3/03_去混响_02_纯主唱_anvuew.wav",
    "step3/03_混响成分_02_纯主唱_anvuew.wav",
]
assert wavs == expect, f"\n实得: {wavs}\n期望: {expect}"

mp3s = sorted(os.listdir(os.path.join(task, "mp3_试听")))
print("mp3:", mp3s)
assert "step1_01_人声_kimft.mp3" in mp3s and "step3_03_去混响_02_纯主唱_anvuew.mp3" in mp3s, mp3s

# 级联内不再有第二个任务文件夹
others = [d for d in os.listdir(TMP)
          if os.path.isdir(os.path.join(TMP, d)) and ("_分轨" in d or "_去和声" in d)]
assert not others, f"级联漏出了独立目录: {others}"

# 人声能从 step1 找到(桌面端 pick 逻辑同源)
v = C.pick_stem(task, "vocals")
assert v and "step1" in v, v
lead = C.pick_stem(task, "纯主唱")
assert lead and "step2" in lead, lead

print("INTEGRATION-PASS")
