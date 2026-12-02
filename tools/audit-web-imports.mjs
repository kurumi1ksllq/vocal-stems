// SPDX-License-Identifier: LicenseRef-PolyForm-Strict-1.0.0
/**
 * Web 前端未被引用的模块扫描（粗糙但够用）。
 *
 *   node tools/audit-web-imports.mjs
 *
 * 从 apps 的三个入口（main/index.ts、preload/index.ts、renderer/main.tsx）
 * 出发，顺着 import/export-from 走，算出「入口可达」的文件集合；
 * 再列出 src 里没被任何文件 import 的模块。
 *
 * 只读分析，不改任何文件。
 */
import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join, relative, resolve } from 'node:path'

const ROOT = resolve(import.meta.dirname, '..')
const WEB = ROOT

const ENTRIES = [
  'apps/desktop/src/main/index.ts',
  'apps/desktop/src/preload/index.ts',
  'apps/desktop/src/renderer/main.tsx',
]

const SCAN_DIRS = ['apps/desktop/src', 'packages/ui/src', 'packages/shared/src']

const EXTS = ['.ts', '.tsx', '.css']

function walk(dir, out = []) {
  if (!existsSync(dir)) return out
  for (const e of readdirSync(dir, { withFileTypes: true })) {
    const p = join(dir, e.name)
    if (e.isDirectory()) walk(p, out)
    else if (EXTS.includes(e.name.slice(e.name.lastIndexOf('.')))) out.push(p)
  }
  return out
}

const all = SCAN_DIRS.flatMap((d) => walk(join(ROOT, d)))
const rel = (p) => relative(ROOT, p).replace(/\\/g, '/')

/** 解析一条 import 说明符到本地文件；返回 null 表示外部包/解析不到。 */
function resolveSpec(spec, fromFile) {
  // @vs/ui/...  @vs/shared/...  → packages/<name>/src/...
  const m = /^@vs\/(ui|shared)(?:\/(.*))?$/.exec(spec)
  if (m) {
    const pkg = m[1]
    const sub = m[2] ?? 'index'
    const base = join(WEB, 'packages', pkg, 'src', sub)
    for (const c of [base, `${base}.ts`, `${base}.tsx`, join(base, 'index.ts')]) {
      if (existsSync(c) && statSync(c).isFile()) return c
    }
    return null
  }
  // @renderer/...  → apps/desktop/src/renderer/...（tsconfig paths 别名）
  if (spec.startsWith('@renderer/')) {
    const base = join(WEB, 'apps', 'desktop', 'src', 'renderer', spec.slice('@renderer/'.length))
    for (const c of [base, `${base}.ts`, `${base}.tsx`, `${base}.css`, join(base, 'index.ts')]) {
      if (existsSync(c) && statSync(c).isFile()) return c
    }
    return null
  }
  if (!spec.startsWith('.')) return null
  const base = resolve(dirname(fromFile), spec)
  for (const c of [base, `${base}.ts`, `${base}.tsx`, `${base}.css`, join(base, 'index.ts')]) {
    if (existsSync(c) && statSync(c).isFile()) return c
  }
  return null
}

function importsOf(file) {
  const src = readFileSync(file, 'utf8')
  const specs = new Set()
  const re = /(?:import\s[^'"]*?from\s*|import\s*|export\s[^'"]*?from\s*)['"]([^'"]+)['"]/g
  for (const m of src.matchAll(re)) specs.add(m[1])
  // 动态 import()
  for (const m of src.matchAll(/import\(\s*['"]([^'"]+)['"]\s*\)/g)) specs.add(m[1])
  return [...specs]
}

const seen = new Set()
const queue = ENTRIES.map((e) => join(ROOT, e)).filter(existsSync)
while (queue.length) {
  const f = queue.pop()
  if (seen.has(f)) continue
  seen.add(f)
  for (const spec of importsOf(f)) {
    const r = resolveSpec(spec, f)
    if (r && !seen.has(r)) queue.push(r)
  }
}

const orphans = all.filter((f) => !seen.has(f) && !/(\.test\.|\.spec\.|\.stories\.)/.test(f))

console.log(`入口可达: ${seen.size} 个文件`)
console.log(`扫描范围: ${all.length} 个文件`)
console.log()
if (orphans.length === 0) {
  console.log('没有未被引用的模块。')
} else {
  console.log(`未被任何文件 import（测试/stories 已排除）: ${orphans.length} 个`)
  for (const o of orphans) console.log(`  ${rel(o)}`)
}
