import * as echarts from 'echarts/core'
import { BarChart, LineChart, ScatterChart } from 'echarts/charts'
import {
  AriaComponent,
  GridComponent,
  LegendComponent,
  MarkLineComponent,
  TooltipComponent,
} from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import { useEffect, useRef, useState } from 'react'
import { whenIdle } from '../lib/idle'
import { usePrefersReducedMotion } from '../lib/motion'
import { aetherguardTheme, THEME_NAME } from './theme'

echarts.use([
  BarChart,
  LineChart,
  ScatterChart,
  AriaComponent,
  GridComponent,
  LegendComponent,
  MarkLineComponent,
  TooltipComponent,
  CanvasRenderer,
])
echarts.registerTheme(THEME_NAME, aetherguardTheme)

export type ChartOption = echarts.EChartsCoreOption

/** A busy page may put a chart off for this long. */
const BUILD_WITHIN_MS = 250

interface EChartProps {
  option: ChartOption
  /** Pixel height; the chart fills the width of its container. */
  height: number
  /** Text alternative: a canvas chart is invisible to assistive technology. */
  label: string
}

/** An ECharts canvas in the AetherGuard theme that follows its container's width and honours reduced motion. */
export default function EChart({ option, height, label }: EChartProps) {
  const host = useRef<HTMLDivElement>(null)
  const [chart, setChart] = useState<echarts.ECharts | null>(null)
  const reduced = usePrefersReducedMotion()

  // Its height is held from the start; the chart itself is built between frames, so several opening together never stall
  // the view or panel they arrive in.
  useEffect(() => {
    const el = host.current
    if (!el) return
    let instance: echarts.ECharts | undefined
    const observer = new ResizeObserver(() => instance?.resize())
    const cancel = whenIdle(() => {
      instance = echarts.init(el, THEME_NAME, { renderer: 'canvas' })
      observer.observe(el)
      setChart(instance)
    }, BUILD_WITHIN_MS)
    return () => {
      cancel()
      observer.disconnect()
      instance?.dispose()
      setChart(null)
    }
  }, [])

  useEffect(() => {
    chart?.setOption({ ...option, animation: !reduced }, { notMerge: true })
  }, [chart, option, reduced])

  return <div ref={host} role="img" aria-label={label} style={{ width: '100%', height }} />
}
