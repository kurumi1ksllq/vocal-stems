# -*- coding: utf-8 -*-
# SPDX-License-Identifier: LicenseRef-PolyForm-Strict-1.0.0
# Copyright (c) 2026 kurumi1ksllq
# PolyForm Strict 1.0.0: 允许阅读与个人非商业实验, 禁止分发/修改/商用。
# 完整条款见仓库根目录 LICENSE。本文件为原创, 不受上游 MIT 约束。
"""
svc_common.py — SVC 干声三件套的共用层

被以下三个脚本 import,不单独运行:
    svc_stems.py     去伴奏(vocals / instrumental)
    svc_karaoke.py   去和声(纯主唱 / 和声)
    svc_dereverb.py  去混响(noreverb)

提供:常量、ffmpeg 工具、并行推理、融合、产物归档、mp3 导出。
"""
import glob
import os
import sys
import json
import re
import shutil
import subprocess
import tempfile
import datetime

# ---------------- 路径 / 全局参数 ----------------
# 两层基准:
#   HERE  = 本文件所在目录(svc/)
#   MSST  = 仓库根(或打包后的 runtime 根),SVCP 之上一层
# 其它路径都相对 MSST,所以从根目录跑或从 svc/ 里跑结果一致。
# 打包成桌面应用后资源会挪位,所以每个路径仍可用环境变量覆盖。
HERE = os.path.dirname(os.path.abspath(__file__))
MSST = os.path.dirname(HERE)


def _env_path(name, default):
    v = os.environ.get(name)
    return os.path.abspath(v) if v else default


def _default_python():
    """默认解释器:优先仓库里的 .venv,其次当前解释器。

    打包后 layout 是 <runtime>/python/python.exe + <runtime>/svc/*.py,
    没有 .venv,这时应直接用正在跑自己的 sys.executable,
    而不是拼一个不存在的路径 —— 否则 inference.py 起不来,
    报的却是难以理解的 WinError 2。
    """
    venv = os.path.join(MSST, ".venv", "Scripts", "python.exe")
    if os.path.exists(venv):
        return venv
    return sys.executable


PY = _env_path("VS_PYTHON", _default_python())

# 兜底:显式指定了解释器但文件不在(比如打包后 VS_PYTHON 写错),
# 直接用当前解释器,而不是让子进程启动失败。
if not os.path.exists(PY):
    PY = sys.executable

# 这些都在仓库根(MSST)下,不在 svc/ 里
INF = _env_path("VS_INFERENCE", os.path.join(MSST, "inference.py"))
ENS = _env_path("VS_ENSEMBLE", os.path.join(MSST, "ensemble.py"))
MODELS = _env_path("VS_MODELS", os.path.join(MSST, "models"))
OUT_ROOT = _env_path("VS_OUT", os.path.join(MSST, "分离输出"))

# ffmpeg:只认包内自带的那份。
#
# 以前这里还有"本机硬编码路径"兜底,那个兜底在开发机上永远命中,
# 所以打包出去缺 ffmpeg 也发现不了;到了别人机器上要么报 WinError 2,
# 要么用到 PATH 里版本不对的 ffmpeg,产出莫名其妙的音频。
# 现在只认这两处(都不存在就在用到它时明确报错,不静默回退):
#   <MSST>/bin/ffmpeg.exe          打包后: runtime/bin/ffmpeg.exe
#   <MSST>/tools/ffmpeg/ffmpeg.exe 开发态: 仓库里提交的那份
_FFMPEG_CANDIDATES = [
    os.path.join(MSST, "bin", "ffmpeg.exe"),
    os.path.join(MSST, "tools", "ffmpeg", "ffmpeg.exe"),
]
FFMPEG = os.environ.get("VS_FFMPEG") or _FFMPEG_CANDIDATES[0]
for _cand in _FFMPEG_CANDIDATES:
    if os.path.exists(_cand):
        FFMPEG = os.environ.get("VS_FFMPEG") or _cand
        break

# CPU 回退:桌面版检测到没有可用 CUDA 时,会通过这个变量让所有推理走 CPU
FORCE_CPU = os.environ.get("VS_FORCE_CPU", "").strip() in ("1", "true", "yes")


BIGSHIFTS = 1          # 循环平移平均次数(1=最快,2=略好但耗时×2)
TARGET_LUFS = -16.0    # 输入响度规范化目标
SAMPLE_RATE = 44100

# ---------------- 分轨定义 ----------------
# 多轨模型的输出全集。顺序与 BS-Roformer SW 的 training.instruments 一致,
# 改这里之前先对照 models/config_bs_roformer_sw6.yaml。
MULTI_STEM_KEYS = ("vocals", "drums", "bass", "guitar", "piano", "other")

# 除人声以外的乐器轨。勾中其中任意一条,就必须走多轨模型 ——
# 单轨模型只认 vocals,给不了别的。
INSTRUMENT_KEYS = ("drums", "bass", "guitar", "piano", "other")

# 可选轨的稳定顺序(前端按这个顺序排勾选框,日志和文件名也按它走)
STEM_KEYS = ("vocals",) + INSTRUMENT_KEYS

# 中文名。文件名前缀、fusion 标签、日志都用它,只在这里定义一次。
STEM_LABELS = {
    "vocals": "人声",
    "instrumental": "伴奏",
    "drums": "鼓",
    "bass": "贝斯",
    "guitar": "吉他",
    "piano": "钢琴",
    "other": "其他乐器",
}


def stem_label(key):
    return STEM_LABELS.get(key, key)


def stem_prefix(key):
    """交付文件名的前缀,如 01_人声 / 01_鼓。"""
    return "01_" + stem_label(key)


def stem_filename(out_dir, key, short):
    """某一轨在产出目录里的交付路径。"""
    return os.path.join(out_dir, f"{stem_prefix(key)}_{short}.wav")


def parse_stems(raw):
    """把 --stems / 前端传来的选择规范成有序去重的 key 列表。

    接受 None、字符串("vocals,drums")、或已切好的列表。
    空选择回退到 ("vocals",) —— 什么都不选等于只要人声,不留空跑。
    未知 key 直接报错,别静默丢掉(否则用户以为分了六轨,实际少了)。
    """
    if raw is None:
        return ["vocals"]
    if isinstance(raw, str):
        items = [s.strip() for s in raw.replace("，", ",").split(",")]
    else:
        items = [str(s).strip() for s in raw]
    items = [s for s in items if s]
    if not items:
        return ["vocals"]
    unknown = [s for s in items if s not in STEM_KEYS]
    if unknown:
        raise SystemExit(
            f"未知的分轨: {unknown}\n可选: {', '.join(STEM_KEYS)}"
        )
    picked = set(items)
    return [k for k in STEM_KEYS if k in picked]


def needs_multi(selected):
    """勾了任一乐器轨就走多轨模型;只有 vocals 时走单轨模型。

    注意「人声 + 某个乐器」也走多轨:一套模型出全部轨,
    否则人声来自 A、乐器来自 B,两条轨对不齐也拼不回去。
    """
    return any(k in INSTRUMENT_KEYS for k in selected)


AUDIO_EXT = (".wav", ".mp3", ".flac", ".m4a", ".aac", ".ogg", ".opus",
             ".wma", ".aiff", ".aif", ".ape", ".mp4", ".mkv", ".mov")


def setup_stdout():
    """只把 errors 改成 replace,不改编码。

    控制台是 cp936 时就必须按 cp936 输出;强行改成 utf-8 会让中文变成乱码。
    不动 encoding、只放宽 errors,是为了避免个别字符触发 UnicodeEncodeError 崩掉。
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except Exception:
            pass


def say(msg):
    print(msg, flush=True)


# ---------------- ffmpeg 工具 ----------------
def require_ffmpeg():
    """用到 ffmpeg 之前先确认它在。缺了就抛带路径的错,而不是 WinError 2。"""
    if not os.path.exists(FFMPEG):
        raise RuntimeError(
            "找不到 ffmpeg：{}\n"
            "这个文件应随安装包一起分发；若从 zip 解压，检查 "
            "resources\\runtime\\bin\\ffmpeg.exe 是否被杀毒软件隔离。".format(FFMPEG)
        )
    return FFMPEG


def _ff(args, timeout=None):
    require_ffmpeg()
    return subprocess.run([FFMPEG] + args, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout)


def probe_loudness(path):
    """返回 (integrated LUFS, true peak dBTP),失败返回 (None, None)"""
    r = _ff(["-i", path, "-af", "loudnorm=print_format=json", "-f", "null", "-"])
    idx = r.stderr.rfind("{")
    end = r.stderr.rfind("}", idx) if idx >= 0 else -1
    if idx < 0 or end < 0:
        return None, None
    try:
        info = json.loads(r.stderr[idx:end + 1])
        return float(info.get("input_i")), float(info.get("input_tp"))
    except Exception:
        return None, None


def probe_duration(path):
    r = _ff(["-i", path, "-f", "null", "-"])
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.\d+)", r.stderr)
    if not m:
        return None
    h, mnt, s = m.groups()
    return int(h) * 3600 + int(mnt) * 60 + float(s)


def prepare_input(src, dst):
    """输入规范化:纯增益到 TARGET_LUFS,不动动态、保证 peak ≤ -1 dBTP;输出 float32 wav"""
    li, tp = probe_loudness(src)
    if li is None:
        shutil.copy2(src, dst)
        say("  响度测量失败,沿用原文件")
        return
    gain = TARGET_LUFS - li
    if tp is not None:
        gain = min(gain, -1.0 - tp)
    r = _ff(["-y", "-i", src, "-af", f"volume={gain:.2f}dB",
             "-c:a", "pcm_f32le", "-ar", str(SAMPLE_RATE), "-ac", "2", dst])
    if r.returncode != 0 or not os.path.exists(dst):
        shutil.copy2(src, dst)
        say(f"  响度规范化失败,沿用原文件({r.stderr[-200:]})")
        return
    say(f"  响度规范化: {li:.1f} LUFS → {TARGET_LUFS:.0f} LUFS (增益 {gain:+.2f} dB)")


def trim_wav(src, dst, dur):
    """截断到 dur 秒(融合前长度对齐用)"""
    _ff(["-y", "-i", src, "-t", f"{dur:.3f}", "-c:a", "pcm_f32le", dst])


def to_mp3(src, dst):
    r = _ff(["-y", "-i", src, "-q:a", "2", dst])
    return r.returncode == 0


# ---------------- 推理 ----------------
def _inf_cmd(step, input_path, store_dir):
    cmd = [PY, "-u", INF,
            "--model_type", step["model_type"],
            "--config_path", os.path.join(MODELS, step["cfg"]),
            "--start_check_point", os.path.join(MODELS, step["ckpt"]),
            "--input_folder", input_path,
            "--store_dir", store_dir,
            "--extract_instrumental",
            "--bigshifts", str(BIGSHIFTS)]
    # 没有可用 GPU 时强制走 CPU,避免 inference.py 在 CUDA 初始化上卡住或崩溃
    if FORCE_CPU:
        cmd.append("--force_cpu")
    return cmd


def find_stems(store_dir):
    """把推理产物按文件名归类: {'vocals':p, 'instrumental':p, 'noreverb':p, ...}"""
    found = {}
    for p in glob.glob(os.path.join(store_dir, "**", "*.wav"), recursive=True):
        name = os.path.splitext(os.path.basename(p))[0].lower()
        if "noreverb" in name:
            key = "noreverb"
        elif "vocals" in name:
            key = "vocals"
        elif "instrumental" in name:
            key = "instrumental"
        else:
            key = name
        found.setdefault(key, p)
    return found


def start_inference(step, input_path, store_dir):
    """非阻塞启动一个分离进程(输出重定向到临时文件,避免管道堵死)"""
    os.makedirs(store_dir, exist_ok=True)
    cmd = _inf_cmd(step, input_path, store_dir)
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    say(f"  [{step['short']}] 分离中(bigshifts={BIGSHIFTS})…")
    out_f = tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace")
    err_f = tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace")
    proc = subprocess.Popen(cmd, env=env, stdout=out_f, stderr=err_f, cwd=MSST)
    proc._out_f = out_f
    proc._err_f = err_f
    return proc


def collect_inference(proc, step, store_dir):
    """等待进程结束,校验所需 stem 齐全"""
    proc.wait(timeout=7200)
    proc._out_f.seek(0)
    proc._err_f.seek(0)
    err = proc._err_f.read()
    proc._out_f.close()
    proc._err_f.close()
    if proc.returncode != 0:
        raise RuntimeError(f"分离失败 {step['ckpt']}: {err[-1500:]}")

    stems = find_stems(store_dir)
    need = step.get("need", ("vocals", "instrumental"))
    missing = [k for k in need if k not in stems]
    if missing:
        raise RuntimeError(f"输出缺失 {step['ckpt']}: 缺 {missing},实得 {sorted(stems)}")
    say(f"  [{step['short']}] 完成")
    return stems


def run_inference(steps, input_path, out_dir):
    """逐个跑模型,返回 {short: {stem: path}}。

    2026-11-17: 不再并行。现在每套只有 1 个模型,并行没有可并的东西;
    而多轨模型本来就吃满 8GB,再叠一个只会 OOM。串行也更省显存。
    """
    results = {}
    for step in steps:
        store = os.path.join(out_dir, step["sub"])
        proc = start_inference(step, input_path, store)
        results[step["short"]] = collect_inference(proc, step, store)
    return results


# ---------------- 取交付轨 ----------------
def pick_stem(task_root, key):
    """按标签在任务文件夹里找那一轨的文件。

    key 可以是英文 key("vocals")也可以是中文标签("纯主唱")—— 去和声的产物
    用的是 `02_纯主唱_*`,序号和前缀都跟分轨不一样,所以只按中间的标签匹配,
    不写死 `01_`。交付号(index)留给人工阅读,不参与查找。

    任务文件夹是 stepN 结构(issue #4):交付 wav 在 step1/ step2/ 子目录里,
    旧版平铺结构也兼容 —— 两种位置都搜。
    """
    label = STEM_LABELS.get(key, key)
    hits = []
    for d in task_stem_dirs(task_root):
        for p in glob.glob(os.path.join(d, f"*_{label}_*.wav")):
            if not os.path.basename(p).startswith("_"):
                hits.append(p)
    return sorted(hits)[0] if hits else None


# ---------------- 输出目录 / 收尾 ----------------
def _task_base_name(src):
    """任务文件夹名里的输入名部分:文件去扩展名,目录用原名。"""
    return os.path.splitext(os.path.basename(src.rstrip("\\/")))[0] if os.path.isfile(src) \
        else os.path.basename(src.rstrip("\\/"))


def begin_task(src, tag):
    """创建一个任务文件夹 <时间戳>_<输入名>_<标签>,返回其根路径。

    级联任务的所有步骤共享同一个根:入口脚本(级联的最后一步)先建,
    前置步骤把 task_root 传下来复用;单步任务只调用一次,等价旧版 make_out_dir。
    """
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = os.path.join(OUT_ROOT, f"{ts}_{_task_base_name(src)}_{tag}")
    os.makedirs(out_dir, exist_ok=True)
    return out_dir


def step_dir(task_root, n):
    """任务文件夹里第 n 步的子目录 step1/ step2/…,该步交付产物放这里。"""
    d = os.path.join(task_root, f"step{n}")
    os.makedirs(d, exist_ok=True)
    return d


def task_stem_dirs(task_root):
    """任务文件夹里所有放交付 wav 的目录:根部(旧版)+ 各 stepN 子目录。

    模型内部目录(step1_kimft/ 这类带后缀的)不匹配 stepN,不会混进来。
    """
    dirs = [task_root]
    try:
        entries = sorted(os.listdir(task_root))
    except OSError as e:
        say(f"  [警告] 任务目录不可读,只按根部找产物: {e}")
        return dirs
    for e in entries:
        if re.fullmatch(r"step\d+", e) and os.path.isdir(os.path.join(task_root, e)):
            dirs.append(os.path.join(task_root, e))
    return dirs


def export_mp3(task_root):
    """任务文件夹全部步骤的交付 wav 各转一份 mp3,平铺在 mp3_试听/。

    stepN 里的文件转出来带 stepN 前缀防同名;旧版根部 wav 用原名。
    """
    mp3_dir = os.path.join(task_root, "mp3_试听")
    os.makedirs(mp3_dir, exist_ok=True)
    for d in task_stem_dirs(task_root):
        tag = "" if d == task_root else os.path.basename(d) + "_"
        for f in sorted(glob.glob(os.path.join(d, "*.wav"))):
            base = os.path.basename(f)
            if base.startswith("_"):
                continue
            to_mp3(f, os.path.join(mp3_dir, tag + os.path.splitext(base)[0] + ".mp3"))
    return mp3_dir


def list_deliverables(task_root):
    """任务完成时的产物清单(日志用):按目录列出非 _ 开头的 wav。"""
    lines = []
    for d in task_stem_dirs(task_root):
        try:
            names = sorted(os.listdir(d))
        except OSError as e:
            say(f"  [警告] 产物目录不可读,跳过: {os.path.basename(d)} ({e})")
            continue
        wavs = [n for n in names if n.endswith(".wav") and not n.startswith("_")]
        if not wavs:
            continue
        head = "  " + os.path.basename(d) + "/" if d != task_root else "  ./"
        lines.append(head)
        lines.extend("    " + n for n in wavs)
    return lines


def list_dir_input(path):
    """输入既支持单个音频文件,也支持目录(目录里按扩展名展开)"""
    if os.path.isfile(path):
        return [path]
    if os.path.isdir(path):
        out = [p for p in sorted(glob.glob(os.path.join(path, "*")))
               if os.path.isfile(p) and os.path.splitext(p)[1].lower() in AUDIO_EXT]
        if not out:
            raise SystemExit(f"目录里没有可处理的音频文件: {path}")
        return out
    raise SystemExit(f"路径不存在: {path}")


def add_common_args(parser):
    parser.add_argument("--out", default=None, help="输出根目录(默认 <项目>/分离输出)")
    parser.add_argument("--bigshifts", type=int, default=BIGSHIFTS,
                        help=f"循环平移平均次数,默认 {BIGSHIFTS}")
    parser.add_argument("--no-mp3", action="store_true", help="不导出 mp3 试听")
    return parser


def apply_common_args(args):
    global BIGSHIFTS, OUT_ROOT
    if args.bigshifts and args.bigshifts > 0:
        BIGSHIFTS = args.bigshifts
    if args.out:
        OUT_ROOT = os.path.abspath(args.out)
        os.makedirs(OUT_ROOT, exist_ok=True)
