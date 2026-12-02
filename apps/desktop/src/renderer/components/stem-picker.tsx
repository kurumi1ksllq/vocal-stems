// SPDX-License-Identifier: LicenseRef-PolyForm-Strict-1.0.0
import { STEM_ORDER, type StemKey } from '@renderer/lib/api'
import { INSTRUMENT_KEYS, routeHint, STEM_META } from '@renderer/lib/modes'
import { cn } from '@vs/ui/lib/utils'
import { Check } from 'lucide-react'

interface StemPickerProps {
  selected: StemKey[]
  onChange: (next: StemKey[]) => void
  disabled?: boolean
}

/**
 * 分轨勾选。
 *
 * 这一屏要回答的问题只有一个：「这次要拿到哪几条轨」。
 * 所以不摆模型名、不摆参数，只摆轨；模型路由在下面一行小字里交代清楚 ——
 * 「勾了乐器轨就会变慢」是用户必须知道的事实，但那是后果，不是选项。
 *
 * 人声单独放在上面，因为它默认勾上、而且只勾它时走的是另一个模型。
 */
export function StemPicker({ selected, onChange, disabled }: StemPickerProps) {
  const set = new Set(selected)

  const toggle = (key: StemKey) => {
    const next = new Set(set)
    if (next.has(key)) next.delete(key)
    else next.add(key)
    onChange(STEM_ORDER.filter((k) => next.has(k)))
  }

  const onlyVocals = selected.length > 0 && selected.every((k) => k === 'vocals')
  const none = selected.length === 0

  return (
    <div className="space-y-2.5">
      <div className="flex items-baseline gap-2 px-1">
        <span className="text-muted-foreground text-caption2">要哪些轨</span>
        <button
          type="button"
          disabled={disabled}
          onClick={() => onChange(['vocals'])}
          className="text-tint ml-auto font-normal text-caption2 disabled:opacity-35"
        >
          只要人声
        </button>
      </div>

      <div className="well divide-y divide-white/7 overflow-hidden rounded-[12px]">
        {STEM_ORDER.map((key) => {
          const meta = STEM_META[key]
          const active = set.has(key)
          const isInstrument = INSTRUMENT_KEYS.includes(key)
          return (
            <button
              key={key}
              type="button"
              aria-pressed={active}
              disabled={disabled}
              onClick={() => toggle(key)}
              className={cn(
                'flex w-full items-center gap-2.5 px-3 py-2 text-left transition-colors disabled:opacity-35',
                active ? 'bg-white/6' : 'hover:bg-white/4',
              )}
            >
              <span
                className={cn(
                  'flex size-4 shrink-0 items-center justify-center rounded-[5px] border transition-colors',
                  active ? 'border-tint bg-tint' : 'border-white/25',
                )}
                aria-hidden
              >
                {active && <Check className="size-2.5 text-white" strokeWidth={3} />}
              </span>
              <span
                className="size-1.5 shrink-0 rounded-full"
                style={{ background: meta.color, opacity: active ? 1 : 0.45 }}
                aria-hidden
              />
              <span
                className={cn(
                  'shrink-0 text-caption',
                  active ? 'text-foreground' : 'text-muted-foreground',
                )}
              >
                {meta.label}
              </span>
              <span className="text-muted-foreground/55 ml-auto truncate text-caption2">
                {isInstrument ? meta.hint : '含和声'}
              </span>
            </button>
          )
        })}
      </div>

      <p
        className={cn(
          'px-1 text-caption2 leading-snug',
          none || !onlyVocals ? 'text-signal/90' : 'text-muted-foreground/70',
        )}
      >
        {none ? '一轨都没勾，会按「只要人声」跑。' : routeHint(selected)}
      </p>
    </div>
  )
}
