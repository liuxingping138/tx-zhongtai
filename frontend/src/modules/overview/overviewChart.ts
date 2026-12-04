/** 平台概览 4 维活跃趋势折线面积图：支持切换访问人数/浏览量/在线时长/操作次数，悬浮显示完整 4 项指标。 */
import { tooltipStyle, type ChartOption, type ChartPalette } from '@/components/charts/echarts'
import type { OverviewTrendPoint } from '@/api/overview'
import { formatDuration, type TrendMetricKey } from './overview'

interface MetricMeta {
  label: string
  unit: string
  color: (palette: ChartPalette) => string
  valueOf: (pt: OverviewTrendPoint) => number
}

const METRIC_META: Record<TrendMetricKey, MetricMeta> = {
  uv: {
    label: '访问人数',
    unit: '人',
    color: p => p.primary,
    valueOf: pt => pt.uv,
  },
  pv: {
    label: '页面浏览量',
    unit: '次',
    color: p => p.primary,
    valueOf: pt => pt.pv,
  },
  duration: {
    label: '有效在线时长',
    unit: '小时',
    color: p => p.primary,
    valueOf: pt => Number((pt.duration_seconds / 3600).toFixed(2)),
  },
  actions: {
    label: '业务操作次数',
    unit: '次',
    color: p => p.primary,
    valueOf: pt => pt.actions,
  },
}

function escapeHtml(text: string): string {
  return text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
}

function buildTooltipHtml(
  point: OverviewTrendPoint,
  meta: MetricMeta,
  color: string,
  palette: ChartPalette,
): string {
  const head = `<div style="display:flex;justify-content:space-between;gap:18px;padding-bottom:6px;margin-bottom:6px;border-bottom:1px solid ${palette.border};">`
    + `<strong style="color:${palette.ink};">${escapeHtml(point.label)}</strong>`
    + `<span style="color:${color};font-weight:600;">${meta.label}</span></div>`
  const rows: [string, string][] = [
    ['访问人数（UV）', `${point.uv} 人`],
    ['页面浏览量（PV）', `${point.pv.toLocaleString('zh-CN')} 次`],
    ['有效在线时长', formatDuration(point.duration_seconds)],
    ['业务操作次数', `${point.actions.toLocaleString('zh-CN')} 次`],
  ]
  const body = rows.map(([k, v]) =>
    `<div style="display:flex;justify-content:space-between;gap:18px;line-height:1.85;font-size:12px;">`
    + `<span style="color:${palette.inkMuted};">${k}</span>`
    + `<strong style="color:${palette.ink};font-variant-numeric:tabular-nums;">${v}</strong></div>`,
  ).join('')
  return `${head}${body}`
}

export function overviewTrendOption(
  points: OverviewTrendPoint[],
  metric: TrendMetricKey,
  palette: ChartPalette,
): ChartOption {
  const meta = METRIC_META[metric]
  const color = meta.color(palette)
  const labels = points.map(p => p.label)
  const values = points.map(p => meta.valueOf(p))
  const avg = values.length ? values.reduce((s, v) => s + v, 0) / values.length : 0
  const avgText = metric === 'duration' ? `${avg.toFixed(1)}h` : `${Math.round(avg)}${meta.unit}`
  const showAvg = avg > 0 && points.length > 1

  return {
    animationDuration: 280,
    grid: { top: 26, right: showAvg ? 92 : 24, bottom: 28, left: 44 },
    tooltip: {
      ...tooltipStyle(palette),
      trigger: 'axis',
      axisPointer: { type: 'line', lineStyle: { color, type: 'dashed', width: 1 } },
      formatter: (raw: unknown) => {
        const list = Array.isArray(raw) ? raw : [raw]
        const idx = Number((list[0] as { dataIndex?: number } | undefined)?.dataIndex ?? -1)
        const point = points[idx]
        return point ? buildTooltipHtml(point, meta, color, palette) : ''
      },
    },
    xAxis: {
      type: 'category',
      boundaryGap: false,
      data: labels,
      axisLine: { lineStyle: { color: palette.border } },
      axisTick: { show: false },
      axisLabel: { color: palette.inkMuted, fontSize: 11.5, showMaxLabel: true },
    },
    yAxis: {
      type: 'value',
      min: 0,
      minInterval: metric === 'duration' ? 0 : 1,
      splitLine: { lineStyle: { color: palette.gridLine, type: 'dashed' } },
      axisLabel: { color: palette.inkMuted, fontSize: 11.5 },
    },
    series: [
      {
        name: meta.label,
        type: 'line',
        smooth: 0.14,
        smoothMonotone: 'x',
        symbol: 'circle',
        symbolSize: 7,
        showSymbol: points.length <= 16,
        itemStyle: { color, borderColor: palette.surface, borderWidth: 2 },
        lineStyle: { color, width: 2.5 },
        areaStyle: {
          color: {
            type: 'linear',
            x: 0,
            y: 0,
            x2: 0,
            y2: 1,
            colorStops: [
              { offset: 0, color: palette.areaTop },
              { offset: 1, color: palette.areaBottom },
            ],
          },
        },
        markLine: showAvg
          ? {
              silent: true,
              symbol: ['none', 'none'],
              lineStyle: { color: palette.inkMuted, type: [4, 4], width: 1, opacity: 0.65 },
              label: {
                show: true,
                position: 'end',
                distance: 8,
                formatter: () => `均值 ${avgText}`,
                color: palette.inkMuted,
                backgroundColor: palette.gridLine,
                borderColor: palette.border,
                borderWidth: 1,
                borderRadius: 10,
                padding: [3, 8],
                fontSize: 11,
              },
              data: [{ yAxis: avg }],
            }
          : undefined,
        data: values,
      },
    ],
  }
}
