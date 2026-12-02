// SPDX-License-Identifier: LicenseRef-PolyForm-Strict-1.0.0
/**
 * 产物目录扫描的 vitest 测试：任务文件夹 stepN 结构与旧版平铺结构。
 *
 * scanStems / stemDirs 是 job-runner.ts 的模块级纯函数，
 * 不需要起 Electron 或数据库就能测。
 */

import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { afterEach, describe, expect, it } from 'vitest'
import { scanTaskStems as scanStems, stemDirs } from '../src/main/job-runner.ts'

const tmps: string[] = []

function makeDir(...parts: string[]): string {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'vs-scan-'))
  tmps.push(root)
  const target = path.join(root, ...parts)
  fs.mkdirSync(target, { recursive: true })
  return target
}

function touch(file: string, size = 1024): void {
  fs.mkdirSync(path.dirname(file), { recursive: true })
  fs.writeFileSync(file, Buffer.alloc(size))
}

afterEach(() => {
  for (const t of tmps) fs.rmSync(t, { recursive: true, force: true })
  tmps.length = 0
})

describe('stemDirs', () => {
  it('旧版平铺目录只返回根目录', () => {
    const dir = makeDir('20260101_000000_song_分轨')
    touch(path.join(dir, '01_人声_kimft.wav'))
    fs.mkdirSync(path.join(dir, 'step1_kimft'))
    touch(path.join(dir, 'step1_kimft', 'vocals.wav'))
    expect(stemDirs(dir)).toEqual([dir])
  })

  it('新版结构把 stepN 子目录一并返回', () => {
    const dir = makeDir('20260101_000000_song_去混响')
    fs.mkdirSync(path.join(dir, 'step1'))
    fs.mkdirSync(path.join(dir, 'step2'))
    fs.mkdirSync(path.join(dir, 'mp3_试听'))
    fs.mkdirSync(path.join(dir, 'step_like_but_not'))
    const dirs = stemDirs(dir).map((d) => path.basename(d))
    expect(dirs).toEqual([path.basename(dir), 'step1', 'step2'])
  })
})

describe('scanStems', () => {
  it('旧版平铺:根部 wav + mp3 试听', () => {
    const dir = makeDir('old')
    touch(path.join(dir, '01_人声_kimft.wav'))
    touch(path.join(dir, '_prep_input.wav'))
    touch(path.join(dir, 'mp3_试听', '01_人声_kimft.mp3'))

    const stems = scanStems(dir)
    expect(stems).toHaveLength(1)
    expect(stems[0].name).toBe('01_人声_kimft.wav')
    expect(stems[0].label).toBe('人声')
    expect(stems[0].mp3Url).not.toBeNull()
  })

  it('新版 stepN:两个步骤的产物都能扫到,mp3 仍指向任务根的 mp3_试听', () => {
    const dir = makeDir('cascade')
    touch(path.join(dir, 'step1', '01_人声_kimft.wav'))
    touch(path.join(dir, 'step1', '01_伴奏_kimft.wav'))
    touch(path.join(dir, 'step2', '02_去混响_song.wav'))
    touch(path.join(dir, 'step2', '02_混响成分_song.wav'))
    touch(path.join(dir, 'mp3_试听', 'step1_01_人声_kimft.mp3'))

    const stems = scanStems(dir)
    expect(stems.map((s) => s.name).sort()).toEqual([
      '01_人声_kimft.wav',
      '01_伴奏_kimft.wav',
      '02_去混响_song.wav',
      '02_混响成分_song.wav',
    ])
    const vocal = stems.find((s) => s.name === '01_人声_kimft.wav')
    expect(vocal?.mp3Url).not.toBeNull()
    const dry = stems.find((s) => s.name === '02_去混响_song.wav')
    expect(dry?.kind).toBe('dereverb')
    expect(dry?.mp3Url).toBeNull()
  })

  it('单步去混响:step1 里的 01_ 前缀产物分类正确', () => {
    const dir = makeDir('single')
    touch(path.join(dir, 'step1', '01_去混响_song.wav'))
    touch(path.join(dir, 'step1', '01_混响成分_song.wav'))

    const stems = scanStems(dir)
    expect(stems.map((s) => s.kind).sort()).toEqual(['dereverb', 'reverb'])
  })

  it('stepN 里的内部目录与中间文件不算交付物', () => {
    const dir = makeDir('inner')
    touch(path.join(dir, 'step1', '01_人声_kimft.wav'))
    touch(path.join(dir, 'step1', '_prep_input.wav'))
    fs.mkdirSync(path.join(dir, 'step1', 'step1_kimft'))
    touch(path.join(dir, 'step1', 'step1_kimft', 'vocals.wav'))
    fs.mkdirSync(path.join(dir, 'not_a_step'))
    touch(path.join(dir, 'not_a_step', 'foo.wav'))

    expect(scanStems(dir).map((s) => s.name)).toEqual(['01_人声_kimft.wav'])
  })
})
