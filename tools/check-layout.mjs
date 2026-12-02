#!/usr/bin/env node
// SPDX-License-Identifier: LicenseRef-PolyForm-Strict-1.0.0
/**
 * 校验「工作区根」与「打包后的 resources/runtime」是否同构。
 *
 *   node tools/check-layout.mjs
 *
 * 只查六项运行时切片 + 目录内一级条目，不递归比内容（权重是大文件，
 * 逐字节比没意义）。退出码非 0 表示已经漂了，去读 STRUCTURE.md。
 */
import { existsSync, readdirSync, statSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const repoRoot = resolve(here, '..')
const packaged = join(repoRoot, 'release', 'win-unpacked', 'resources', 'runtime')

/** 运行时切片：这六项在两边必须同名同层级。 */
const SLICES = [
  { name: 'bin', type: 'dir' },
  { name: 'svc', type: 'dir' },
  { name: 'utils', type: 'dir' },
  { name: 'models', type: 'dir' },
  { name: 'inference.py', type: 'file' },
  { name: 'ensemble.py', type: 'file' },
]

/** 只存在于工作区、不进包的顶层项（用来核对「没多塞东西」）。
 *  2026-11 结构重整后，桌面应用前端（apps/ packages/ 等）也在根上，
 *  一并列在这里，避免它们被判成「意外新增」。 */
const DEV_ONLY = new Set([
  '.git',
  '.venv',
  '__pycache__',
  'docs',
  'test_input',
  'test_output',
  'tools',
  '拖拽启动',
  '分离输出',
  'LICENSE',
  // 桌面应用前端
  'apps',
  'packages',
  'e2e',
  'scripts',
  'node_modules',
  'release',
  'runtime',
])

let failed = 0
const fail = (m) => {
  failed += 1
  console.log(`  [x] ${m}`)
}
const ok = (m) => console.log(`  [v] ${m}`)

function kindOf(p) {
  if (!existsSync(p)) return 'missing'
  return statSync(p).isDirectory() ? 'dir' : 'file'
}

function listDir(p) {
  if (!existsSync(p)) return []
  return readdirSync(p)
    .filter((n) => n !== '__pycache__')
    .sort()
}

// ---------------------------------------------------------------- 1. 六项

console.log('[1] 运行时切片')
for (const s of SLICES) {
  const a = kindOf(join(repoRoot, s.name))
  if (a === 'missing') fail(`工作区缺 ${s.name}`)
  else if (a !== s.type) fail(`${s.name} 在工作区是 ${a}，应为 ${s.type}`)
  else ok(`工作区 ${s.name}`)
}

// ---------------------------------------------------------------- 2. 对照

console.log('\n[2] 对照打包产物')
if (!existsSync(packaged)) {
  console.log(`  [!] 还没打包：${packaged}`)
  console.log('      先跑 cd web && pnpm dist:dir，再回来比。')
} else {
  for (const s of SLICES) {
    const a = kindOf(join(repoRoot, s.name))
    const b = kindOf(join(packaged, s.name))
    if (a !== b) fail(`${s.name}：工作区=${a} 打包=${b}`)
    else ok(`${s.name} 两边都是 ${a}`)
  }

  // 目录内一级条目要比：多一项少一项都说明 prepare-runtime 的清单过期了
  //
  // 但方向要分清：
  //   「只在工作区」 = 工作区新增了文件、打包清单没跟上 → 真 bug，fail
  //   「只在打包」   = 打包产物是旧的，工作区已经删过了 → 重打包即可，warn
  console.log('\n[3] 目录一级条目')
  let stale = 0
  for (const s of SLICES.filter((x) => x.type === 'dir' && x.name !== 'models')) {
    const wa = listDir(join(repoRoot, s.name))
    const pa = listDir(join(packaged, s.name))
    const onlyWs = wa.filter((n) => !pa.includes(n))
    const onlyPk = pa.filter((n) => !wa.includes(n))
    if (onlyWs.length) fail(`${s.name}/ 只在工作区：${onlyWs.join(', ')}`)
    if (onlyPk.length) {
      stale += 1
      console.log(`  [!] ${s.name}/ 只在打包（产物旧了，重打包即可）：${onlyPk.join(', ')}`)
    }
    if (!onlyWs.length && !onlyPk.length) ok(`${s.name}/ ${wa.length} 项一致`)
  }

  // models 只比结构文件与权重名，子包单独列
  const wa = listDir(join(repoRoot, 'models'))
  const pa = listDir(join(packaged, 'models'))
  const dW = wa.filter((n) => !pa.includes(n))
  const dP = pa.filter((n) => !wa.includes(n))
  if (dW.length) fail(`models/ 只在工作区：${dW.join(', ')}`)
  if (dP.length) {
    stale += 1
    console.log(`  [!] models/ 只在打包（产物旧了）：${dP.length} 项`)
  }
  if (!dW.length && !dP.length) ok(`models/ ${wa.length} 项一致`)
  if (stale) {
    console.log('')
    console.log('  → 打包产物比工作区旧。最终是发给用户的，所以要重打：')
    console.log('      cd web && pnpm dist:dir')
  }
}

// ---------------------------------------------------------------- 4. ffmpeg

console.log('\n[4] ffmpeg')
const binFfmpeg = join(repoRoot, 'bin', 'ffmpeg.exe')
const toolsFfmpeg = join(repoRoot, 'tools', 'ffmpeg', 'ffmpeg.exe')
if (!existsSync(binFfmpeg)) {
  fail('bin/ffmpeg.exe 不存在（svc_common 的第一候选）')
} else {
  const n = statSync(binFfmpeg).nlink
  if (n >= 2) ok(`bin/ffmpeg.exe 与 tools/ffmpeg/ffmpeg.exe 是同一份数据（nlink=${n}）`)
  else fail(`bin/ffmpeg.exe 是独立副本（nlink=${n}），不是硬链接`)
  if (existsSync(toolsFfmpeg)) ok('tools/ffmpeg/ffmpeg.exe 在')
  else fail('tools/ffmpeg/ffmpeg.exe 不存在')
}

// ---------------------------------------------------------------- 5. 多余的

console.log('\n[5] 顶层有没有意外新增')
const top = readdirSync(repoRoot).filter((n) => !n.startsWith('.') || n === '.git')
const known = new Set([...SLICES.map((s) => s.name), ...DEV_ONLY])
// 2026-11 结构重整后，仓库根同时是 pnpm monorepo 根，
// 会有一批配置文件（package.json / tsconfig / 各种 *.config.ts）。
// 它们按扩展名放行，不再逐个登记。
const isConfig = (n) =>
  /\.(md|toml|txt|json|jsonc|yaml|yml|ts|mjs|cjs|js|gitignore|gitattributes)$/.test(n)
let unexpected = 0
for (const n of top) {
  if (!known.has(n) && !isConfig(n)) {
    fail(`未登记的顶层项：${n}（若是有意的，更新本脚本的 DEV_ONLY）`)
    unexpected += 1
  }
}
if (unexpected === 0) ok(`顶层 ${top.length} 项，无未登记项`)

// ---------------------------------------------------------------- 结果

console.log('')
if (failed) {
  console.log(`结果：${failed} 处不一致。对照表见 STRUCTURE.md`)
  process.exit(1)
}
console.log('结果：布局一致。')
