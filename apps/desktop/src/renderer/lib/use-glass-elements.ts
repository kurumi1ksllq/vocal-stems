// SPDX-License-Identifier: LicenseRef-PolyForm-Strict-1.0.0
import { attachLiquidGlass, type GlassHandle } from '@kurumi1ksllq/ui-kit'
import { useEffect } from 'react'

/**
 * 给所有 .glass / .glass-thick 元素挂上真折射。
 *
 * 为什么要这么绕：项目里 20 处用 className="glass"，
 * 逐处改成 <LiquidGlass> 组件会动到 8 个文件。
 * 改 CSS 类 + 全局挂钩只动 1 个 CSS 和 1 处调用，className 全不用改。
 *
 * 三道护栏：
 *  1. 只处理可见元素（IntersectionObserver）—— 离屏的不烘焙贴图
 *  2. 面积太小的跳过 —— 小标签用模糊就够，折射看不见还费性能
 *  3. 同屏上限 —— 超过就退回 CSS 模糊，避免一次烘焙几十张位移图
 *
 * 注：同尺寸的玻璃会命中 refraction 内部的 filter 缓存，
 * 所以 20 个同尺寸卡片实际只烘焙 1 张图。
 */
const MAX_LIVE = 10
const MIN_AREA = 6000 // px²

interface Tracked {
  handle: GlassHandle
  observer?: IntersectionObserver
}

export function useGlassElements(selector = '.glass, .glass-thick', enabled = true): void {
  useEffect(() => {
    if (!enabled) return

    const tracked = new Map<HTMLElement, Tracked>()
    let liveCount = 0

    function attach(el: HTMLElement): void {
      if (tracked.has(el)) return

      const rect = el.getBoundingClientRect()
      if (rect.width * rect.height < MIN_AREA) return
      if (liveCount >= MAX_LIVE) return

      liveCount += 1
      tracked.set(el, { handle: attachLiquidGlass(el) })
    }

    function scan(root: ParentNode): void {
      root.querySelectorAll?.(selector).forEach((node) => {
        const el = node as HTMLElement
        if (tracked.has(el)) return

        // 可见性：进入视口才挂，离开不卸载（避免滚动来回抖动）
        const io = new IntersectionObserver(
          (entries) => {
            for (const e of entries) {
              if (e.isIntersecting) {
                attach(el)
                io.disconnect()
                const rec = tracked.get(el)
                if (rec) rec.observer = undefined
              }
            }
          },
          { rootMargin: '120px' },
        )
        io.observe(el)
        tracked.set(el, { handle: { destroy: () => {} }, observer: io })
      })
    }

    scan(document)

    // toast、列表项这类动态插入的也要覆盖
    const mo = new MutationObserver((muts) => {
      for (const m of muts) {
        m.addedNodes.forEach((n) => {
          if (n.nodeType !== 1) return
          const el = n as HTMLElement
          if (el.matches?.(selector)) {
            const io = new IntersectionObserver((entries) => {
              for (const e of entries) {
                if (e.isIntersecting) {
                  attach(el)
                  io.disconnect()
                }
              }
            })
            io.observe(el)
            tracked.set(el, { handle: { destroy: () => {} }, observer: io })
          }
          scan(el)
        })
      }
    })
    mo.observe(document.body, { childList: true, subtree: true })

    return () => {
      mo.disconnect()
      for (const rec of tracked.values()) {
        rec.observer?.disconnect()
        rec.handle.destroy()
      }
      tracked.clear()
      liveCount = 0
    }
  }, [selector, enabled])
}
