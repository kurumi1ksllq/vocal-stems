# SPDX-License-Identifier: LicenseRef-PolyForm-Strict-1.0.0
"""静态依赖审计：从推理入口出发，算出**真正**需要的本地文件与第三方包。

纯 ast 解析，不执行推理、不加载 torch。

    .venv\\Scripts\\python.exe tools\\audit-imports.py

三个层次，越往下越"聪明"，也越依赖对代码结构的假设：

  1. 硬依赖 —— 只顺着**模块级 import** 走。
     文件被 import 就执行，所以这条链上的第三方包一个都不能少。

  2. 条件依赖 —— 函数体内 `from models.xxx import ...` 这种。
     `utils/settings.py:get_model_from_config` 是个按 model_type 分派的大
     elif 链，每个分支都在函数体里延迟 import。所以「条件可达」不等于「必需」。

  3. 实质依赖 —— 只展开 model_type 命中三件套 STEPS 的那几个分支
     （mel_band_roformer / bs_roformer）。这才是真正会执行的模型代码。

判断 requirements.txt 该写什么，看第 1 + 3 层。
"""
import ast
import os
import sys

ROOTS = [
    "inference.py",
    "ensemble.py",
    "svc/svc_stems.py",
    "svc/svc_karaoke.py",
    "svc/svc_dereverb.py",
    "svc/svc_common.py",
]

# 三件套 STEPS 里实际用到的 model_type（grep "model_type" 得到）
USED_MODEL_TYPES = {"mel_band_roformer", "bs_roformer"}

# 按 model_type 分派的那张表
DISPATCH_FILE = "utils/settings.py"
DISPATCH_FUNC = "get_model_from_config"

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)

STDLIB = set(sys.stdlib_module_names)


def norm(p):
    return p.replace("\\", "/")


def resolve(name, from_file=None, level=0):
    """模块名 → 本地文件路径；相对导入按所在目录解析。"""
    if level and from_file:
        base = os.path.dirname(from_file)
        for _ in range(level - 1):
            base = os.path.dirname(base)
        p = name.replace(".", "/") if name else ""
        for c in (os.path.join(base, p + ".py"), os.path.join(base, p, "__init__.py")):
            if os.path.exists(c):
                return norm(c)
        return None
    p = name.replace(".", "/")
    for c in (p + ".py", p + "/__init__.py"):
        if os.path.exists(c):
            return norm(c)
    return None


def _lazy_nodes(tree):
    lazy = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for c in ast.walk(n):
                lazy.add(id(c))
    return lazy


def _imports_of(node, path):
    """从任意 ast 子树里收集 (本地文件, 是否延迟) 与 (外部包, 是否延迟)。"""
    lazy = _lazy_nodes(node)
    local, external = [], []
    for n in ast.walk(node):
        if isinstance(n, ast.ImportFrom):
            entries = [(n.module, n.level)]
        elif isinstance(n, ast.Import):
            entries = [(a.name, 0) for a in n.names]
        else:
            continue
        is_lazy = id(n) in lazy
        for name, lvl in entries:
            if not name:
                continue
            lm = resolve(name, path, lvl)
            if lm:
                local.append((lm, is_lazy))
            elif not lvl:
                external.append((name.split(".")[0], is_lazy))
    return local, external


def collect(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        src = f.read()
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return [], []
    return _imports_of(tree, path)


def dispatch_branches(path, func_name, wanted):
    """从 if/elif 分派链里，抠出 model_type 命中 wanted 的分支。

    返回 [(model_type, [本地文件...], [外部包...])]。
    """
    with open(path, encoding="utf-8", errors="replace") as f:
        tree = ast.parse(f.read())

    func = None
    for n in ast.walk(tree):
        if isinstance(n, ast.FunctionDef) and n.name == func_name:
            func = n
            break
    if func is None:
        return []

    out = []
    # 遍历所有 if 节点，匹配 `model_type == 'xxx'`
    for n in ast.walk(func):
        if not isinstance(n, ast.If):
            continue
        test = n.test
        if not (
            isinstance(test, ast.Compare)
            and isinstance(test.left, ast.Name)
            and test.left.id == "model_type"
            and len(test.comparators) == 1
            and isinstance(test.comparators[0], ast.Constant)
        ):
            continue
        tag = test.comparators[0].value
        if tag not in wanted:
            continue
        local, external = _imports_of(ast.Module(body=n.body, type_ignores=[]), path)
        out.append((tag, [lm for lm, _ in local], [m for m, _ in external]))
    return out


def tidy(mods):
    own = {p[:-3] for p in os.listdir(".") if p.endswith(".py")}
    own |= {d for d in os.listdir(".") if os.path.isdir(d)}
    own |= {"svc_common", "svc_stems", "svc_karaoke", "svc_dereverb"}
    return sorted(m for m in mods if m not in STDLIB and m not in own)


def main():
    # ---- 第 1 层：硬依赖（只走模块级 import）
    seen, queue, ext = set(), [norm(r) for r in ROOTS], set()
    while queue:
        f = queue.pop()
        if f in seen or not os.path.exists(f):
            continue
        seen.add(f)
        local, external = collect(f)
        for lm, is_lazy in local:
            if not is_lazy and lm not in seen:
                queue.append(lm)
        ext.update(m for m, is_lazy in external if not is_lazy)

    print(f"[1] 硬依赖：本地 {len(seen)} 个文件")
    for p in sorted(seen):
        print(f"    {p}")

    # ---- 第 3 层：实质依赖（跟着分派链只走命中的分支）
    branch_files, branch_ext = set(), set()
    for tag, files, exts in dispatch_branches(DISPATCH_FILE, DISPATCH_FUNC, USED_MODEL_TYPES):
        print(f"    分派分支 {tag} → {files}")
        branch_files.update(files)
        branch_ext.update(exts)

    # 这些分支里的文件本身还要继续展开（模块级 import）
    stack, seen3, ext3 = list(branch_files), set(), set()
    while stack:
        f = stack.pop()
        if f in seen3 or not os.path.exists(f):
            continue
        seen3.add(f)
        local, external = collect(f)
        for lm, is_lazy in local:
            if not is_lazy:
                stack.append(lm)
        ext3.update(m for m, is_lazy in external if not is_lazy)

    print()
    print("[3] 实质依赖：模型实现 " + ", ".join(sorted(seen3)))
    req = tidy(ext | branch_ext | ext3)
    print()
    print(f"==> requirements.txt 需要 {len(req)} 个第三方包：")
    for m in req:
        print(f"    {m}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
