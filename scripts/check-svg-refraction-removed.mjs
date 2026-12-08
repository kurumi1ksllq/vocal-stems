// SPDX-License-Identifier: LicenseRef-PolyForm-Strict-1.0.0
/**
 * 仓库自检（零依赖）：确认渲染层不再依赖已废弃的 SVG 折射方案。
 *
 *   node scripts/check-svg-refraction-removed.mjs
 *
 * 背景：apps/desktop 曾经依赖 @kurumi1ksllq/ui-kit 的 attachLiquidGlass，
 * 给 .glass 挂 backdrop-filter: url(#…) 做 SVG feDisplacementMap 折射。
 * 该方案在 Chromium 下实测不出任何效果（画面无弯折），已整体删除。
 * 这个脚本保证它不会悄悄回来。详见 issue #6。
 *
 * 检查范围只看真正的代码：apps/ 与 packages/ 下的 ts/tsx/css/json。
 * 文档、流程记录、脚本自身都会提到这些名字（讲的就是"为什么删掉它"），不能扫。
 */
import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';

const root = join(import.meta.dirname, '..');
const failures = [];

const SCAN_ROOTS = ['apps', 'packages'];
const SKIP_DIRS = new Set(['node_modules', 'dist', 'release', 'out', '.git', 'coverage', '.vite']);
const TEXT_EXT = new Set(['.ts', '.tsx', '.js', '.jsx', '.mjs', '.cjs', '.css']);

function* walk(dir) {
  for (const name of readdirSync(dir)) {
    if (SKIP_DIRS.has(name)) continue;
    const full = join(dir, name);
    const st = statSync(full);
    if (st.isDirectory()) yield* walk(full);
    else if (TEXT_EXT.has(name.slice(name.lastIndexOf('.')))) yield full;
  }
}

// 1. 被删掉的 hook 不能又长回来
if (existsSync(join(root, 'apps/desktop/src/renderer/lib/use-glass-elements.ts'))) {
  failures.push('apps/desktop/src/renderer/lib/use-glass-elements.ts: 已删除的文件又出现了');
}

// 2. 代码里不能再 import 这个包、调它的 API，或挂 url(#…) 滤镜
const FORBIDDEN = [
  [/@kurumi1ksllq\/ui-kit/, '@kurumi1ksllq/ui-kit 依赖'],
  [/\battachLiquidGlass\b/, 'attachLiquidGlass'],
  [/\buseGlassElements\b/, 'useGlassElements'],
  [/\burl\(\s*#[\w-]+\s*\)/, 'url(#…) SVG filter 引用'],
];

for (const scanRoot of SCAN_ROOTS) {
  const base = join(root, scanRoot);
  if (!existsSync(base)) continue;
  for (const file of walk(base)) {
    const rel = relative(root, file).replace(/\\/g, '/');
    const text = readFileSync(file, 'utf8');
    for (const [re, label] of FORBIDDEN) {
      if (re.test(text)) failures.push(`${rel}: 出现了已废弃的 ${label}`);
    }
  }
}

// 3. package.json 里也不能再挂着这个依赖
const pkgPath = join(root, 'apps/desktop/package.json');
if (existsSync(pkgPath)) {
  const pkg = JSON.parse(readFileSync(pkgPath, 'utf8'));
  for (const field of ['dependencies', 'devDependencies', 'peerDependencies', 'optionalDependencies']) {
    if (pkg[field]?.['@kurumi1ksllq/ui-kit']) {
      failures.push(`apps/desktop/package.json: ${field} 里仍有 @kurumi1ksllq/ui-kit`);
    }
  }
}

if (failures.length) {
  console.error(`[check-svg-refraction-removed] ${failures.length} 处问题`);
  for (const f of failures) console.error('  - ' + f);
  process.exit(1);
}

console.log('[check-svg-refraction-removed] OK — 渲染层不再依赖 SVG 折射');