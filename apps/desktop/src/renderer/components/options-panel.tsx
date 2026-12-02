// SPDX-License-Identifier: LicenseRef-PolyForm-Strict-1.0.0
import type { JobOptions } from '@renderer/lib/api'
import { Label } from '@vs/ui/components/label'
import { Switch } from '@vs/ui/components/switch'
import { cn } from '@vs/ui/lib/utils'
import { ChevronDown } from 'lucide-react'
import { useState } from 'react'

interface OptionsPanelProps {
  opts: JobOptions
  onChange: (next: JobOptions) => void
  disabled?: boolean
}

/**
 * 高级参数。默认折叠——90% 的情况用默认值就够了。
 *
 * 现在只有两项：bigshifts（推理时的循环平移平均）和不导出 mp3。
 * 并行与融合已经整个拿掉了——每个任务只跑一个模型，没有可并行的东西，
 * 也没有可融合的东西。留着那两个开关只会让人以为还能调。
 */
export function OptionsPanel({ opts, onChange, disabled }: OptionsPanelProps) {
  const [open, setOpen] = useState(false)
  const isDefault = opts.bigshifts === 1 && !opts.noMp3

  return (
    <div>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className="flex w-full items-center gap-2 py-3 text-caption transition-colors"
      >
        <span className={open ? 'text-foreground' : 'text-muted-foreground'}>更多参数</span>
        {isDefault ? (
          <span className="text-muted-foreground/60 text-caption2">按默认跑</span>
        ) : (
          <span className="text-signal text-caption2">已改动</span>
        )}
        <ChevronDown
          className={cn(
            'text-muted-foreground/60 ml-auto size-3.5 transition-transform duration-200',
            open && 'rotate-180',
          )}
        />
      </button>

      {open && (
        <div className="sheet-up space-y-4 pb-4">
          <div className="space-y-1.5">
            <Label className="text-caption2">bigshifts</Label>
            <div className="well flex gap-0.5 rounded-[10px] p-0.5">
              {[1, 2, 3, 4].map((n) => (
                <button
                  key={n}
                  type="button"
                  disabled={disabled}
                  onClick={() => onChange({ ...opts, bigshifts: n })}
                  aria-pressed={opts.bigshifts === n}
                  className={cn(
                    'pressable readout h-7 flex-1 rounded-[8px] transition-colors disabled:opacity-35',
                    opts.bigshifts === n
                      ? 'bg-white/20 text-foreground shadow-[inset_0_1px_0_rgba(255,255,255,0.14)]'
                      : 'text-muted-foreground hover:text-foreground',
                  )}
                >
                  {n}
                </button>
              ))}
            </div>
            <p className="text-muted-foreground/65 text-caption2 leading-snug">
              循环平移平均次数。1 最快；2 更稳但耗时翻倍。模型本来就是 fp32 推理，不用再担心显存。
            </p>
          </div>

          <Toggle
            id="no-mp3"
            label="不导出 mp3"
            hint="跳过试听文件，省磁盘"
            checked={opts.noMp3}
            disabled={disabled}
            onChange={(v) => onChange({ ...opts, noMp3: v })}
          />
        </div>
      )}
    </div>
  )
}

function Toggle({
  id,
  label,
  hint,
  checked,
  disabled,
  onChange,
}: {
  id: string
  label: string
  hint: string
  checked: boolean
  disabled?: boolean
  onChange: (v: boolean) => void
}) {
  return (
    <div className="flex items-center justify-between gap-3">
      <div className="space-y-0.5">
        <Label htmlFor={id} className="text-footnote">
          {label}
        </Label>
        <p className="text-muted-foreground/65 text-caption2">{hint}</p>
      </div>
      <Switch id={id} checked={checked} disabled={disabled} onCheckedChange={onChange} />
    </div>
  )
}
