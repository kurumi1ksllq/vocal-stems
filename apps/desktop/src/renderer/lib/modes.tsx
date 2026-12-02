// SPDX-License-Identifier: LicenseRef-PolyForm-Strict-1.0.0
import type { Job, ModeKey, SourceKey, StemKey } from '@renderer/lib/api'
import { cn } from '@vs/ui/lib/utils'

export const MODE_META: Record<
  ModeKey,
  { label: string; desc: string; outputs: string; accent: string }
> = {
  stems: {
    label: '分轨',
    desc: '只勾人声就只出人声；勾了乐器轨就走多轨模型',
    outputs: '人声 / 乐器轨',
    accent: 'text-stem-vocal',
  },
  karaoke: {
    label: '去和声',
    desc: '从人声轨里再拆出纯主唱与和声',
    outputs: '主唱 + 和声',
    accent: 'text-stem-backing',
  },
  dereverb: {
    label: '去混响',
    desc: '把混响尾巴从人声里剥出来',
    outputs: '干声 + 混响',
    accent: 'text-stem-inst',
  },
}

/** 每条可选轨的展示信息。顺序由 STEM_ORDER 决定，这里只管样子。 */
export const STEM_META: Record<StemKey, { label: string; hint: string; color: string }> = {
  vocals: {
    label: '人声',
    hint: '含和声。只勾它就走单轨模型，最快最准',
    color: 'var(--stem-vocal)',
  },
  drums: { label: '鼓', hint: '整组鼓，不细拆 kick/snare', color: 'var(--stem-reverb)' },
  bass: { label: '贝斯', hint: '低音声部', color: 'var(--stem-inst)' },
  guitar: { label: '吉他', hint: '木吉他/电吉他合并', color: 'var(--stem-backing)' },
  piano: { label: '钢琴', hint: '含电钢琴、键盘类', color: 'var(--stem-vocal)' },
  other: { label: '其他乐器', hint: '弦乐、合成器、管乐等剩下的', color: 'var(--stem-reverb)' },
}

/** 除人声外的轨。勾中任意一条 → 多轨模型。 */
export const INSTRUMENT_KEYS: StemKey[] = ['drums', 'bass', 'guitar', 'piano', 'other']

/**
 * 这一组选择会跑哪个模型。
 *
 * 与 svc/svc_common.py 的 needs_multi() 是同一条规则：
 * 只要有一轨不是人声，就走多轨模型（一套模型出全部，才拼得回去）。
 */
export function modelFor(stems: StemKey[]): 'single' | 'multi' {
  return stems.some((k) => INSTRUMENT_KEYS.includes(k)) ? 'multi' : 'single'
}

/** 路由说明，直接给用户看。别让用户猜为什么变慢。 */
export function routeHint(stems: StemKey[]): string {
  if (modelFor(stems) === 'single') {
    return '单轨模型 Kim-FT · 只出人声和伴奏，一首约 1 分钟'
  }
  return '多轨模型 BS-RoFormer SW · 一次出全六轨再挑，一首约 3–5 分钟'
}

export const SOURCE_META: Record<SourceKey, { label: string; hint: string }> = {
  mix: { label: '整曲', hint: '含伴奏的完整混音' },
  vocals: { label: '人声轨', hint: '已去掉伴奏的人声' },
  karaoke: { label: '纯主唱', hint: '已去掉和声的主唱' },
}

/** 当前模式下可选的输入类型 + 会触发的前置级联 */
export function sourceOptions(mode: ModeKey): { key: SourceKey; cascade?: string }[] {
  if (mode === 'stems') return [{ key: 'mix' }]
  if (mode === 'karaoke') return [{ key: 'vocals' }, { key: 'mix', cascade: '先自动分轨取人声' }]
  return [
    { key: 'vocals' },
    { key: 'mix', cascade: '先自动分轨取人声' },
    { key: 'karaoke', cascade: '先分轨再去和声' },
  ]
}

const STATUS: Record<Job['status'], { text: string; cls: string; dot: string }> = {
  queued: { text: '排队中', cls: 'text-muted-foreground', dot: 'bg-muted-foreground/50' },
  running: { text: '处理中', cls: 'text-signal', dot: 'bg-signal' },
  done: { text: '已完成', cls: 'text-[#30d158]', dot: 'bg-[#30d158]' },
  failed: { text: '失败', cls: 'text-destructive', dot: 'bg-destructive' },
  cancelled: { text: '已取消', cls: 'text-muted-foreground/70', dot: 'bg-muted-foreground/35' },
  // 上次运行被中途掐断（关窗、崩溃、Ctrl+C）。和历史「已取消」分开：
  // 这不是用户主动取消，而是没跑完。
  interrupted: { text: '已中断', cls: 'text-signal/80', dot: 'bg-signal/60' },
}

/** 状态。iOS 里状态是「一个色点 + 一个词」，不做徽章框。 */
export function StatusBadge({ job }: { job: Job }) {
  const s = STATUS[job.status]
  return (
    <span className={cn('inline-flex items-center gap-1.5 text-caption2', s.cls)}>
      <span className={cn('size-1.5 rounded-full', s.dot)} aria-hidden />
      {s.text}
    </span>
  )
}
