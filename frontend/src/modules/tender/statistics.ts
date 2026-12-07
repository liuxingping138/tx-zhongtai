import type { TenderGranularity, TenderPoint } from '@/api/tender'
import { tooltipStyle, type ChartOption, type ChartPalette } from '@/components/charts/echarts'

function beijingDateStr(now = new Date()): string {
  return new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit' }).format(now)
}

export function recentRange(now = new Date(), days = 7): [string, string] {
  const day = beijingDateStr(now)
  const end = new Date(`${day}T00:00:00+08:00`)
  const start = new Date(end.getTime() - (days - 1) * 86_400_000)
  return [beijingDateStr(start), day]
}

export type StatsPresetKey = '7d' | '30d' | 'quarter' | 'year'

export const STATS_PRESETS: { key: StatsPresetKey; label: string }[] = [
  { key: '7d', label: '近 7 天' },
  { key: '30d', label: '近 30 天' },
  { key: 'quarter', label: '本季' },
  { key: 'year', label: '今年' },
]

export function quarterRange(now = new Date()): [string, string] {
  const day = beijingDateStr(now)
  const [year, month] = day.split('-').map(Number)
  const startMonth = Math.floor(((month ?? 1) - 1) / 3) * 3 + 1
  return [`${year}-${String(startMonth).padStart(2, '0')}-01`, day]
}

export function yearRange(now = new Date()): [string, string] {
  const day = beijingDateStr(now)
  return [`${day.slice(0, 4)}-01-01`, day]
}

export function presetRange(key: StatsPresetKey, now = new Date()): [string, string] {
  if (key === '7d') return recentRange(now, 7)
  if (key === '30d') return recentRange(now, 30)
  if (key === 'quarter') return quarterRange(now)
  return yearRange(now)
}

export function compactCount(value: number): string {
  if (value >= 100_000_000) return `${(value / 100_000_000).toFixed(2)}亿`
  if (value >= 10_000) return `${(value / 10_000).toFixed(1)}万`
  return value.toLocaleString('zh-CN')
}

export function shortProvinceName(name: string): string {
  return name.replace(/(?:维吾尔|壮族|回族)?自治区$|特别行政区$|[省市]$/, '')
}

function compactTick(value: number): string {
  if (value >= 10_000) {
    const wan = value / 10_000
    return Number.isInteger(wan) ? `${wan}万` : `${wan.toFixed(1)}万`
  }
  return value.toLocaleString('zh-CN')
}

export function statisticsChart(
  points: TenderPoint[],
  palette: ChartPalette,
  mode: 'intake' | 'work',
  chartType: 'bar' | 'line' = 'bar',
  granularity: TenderGranularity = 'day',
): ChartOption {
  const seriesSpecs = mode === 'intake'
    ? [
        { key: 'purchaser', name: '招标', color: palette.primary },
        { key: 'winbid', name: '中标', color: palette.success },
      ]
    : [
        { key: 'tagged', name: '信息化标签', color: palette.primary },
        { key: 'enriched', name: '基础字段补充', color: palette.warning },
        { key: 'scenario', name: '场景补充', color: palette.muted },
      ]

  const dates = points.map(point => (granularity === 'day' ? (point.date?.slice(5) ?? '') : (point.date ?? '')))
  const avgPrefix = granularity === 'month' ? '月均' : (granularity === 'week' ? '周均' : '日均')
  const avg = mode === 'intake' && points.length
    ? Math.round(points.reduce((sum, item) => sum + item.purchaser + item.winbid, 0) / points.length)
    : 0

  return {
    tooltip: { trigger: 'axis', ...tooltipStyle(palette) },
    legend: {
      top: 0,
      left: 0,
      itemWidth: 10,
      itemHeight: 10,
      textStyle: { color: palette.inkMuted, fontSize: 12 },
    },
    grid: { top: 38, left: 54, right: 16, bottom: 26 },
    xAxis: {
      type: 'category',
      data: dates,
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: { color: palette.inkMuted, fontSize: 12 },
    },
    yAxis: {
      type: 'value',
      minInterval: 1,
      axisLabel: { color: palette.inkMuted, fontSize: 12, formatter: compactTick },
      splitLine: { lineStyle: { color: palette.gridLine, type: 'dashed' } },
    },
    series: seriesSpecs.map((item, index) => {
      const data = points.map(point => Number(point[item.key as keyof TenderPoint] ?? 0))
      if (chartType === 'line' && mode === 'intake') {
        return {
          name: item.name,
          type: 'line',
          smooth: 0.32,
          symbolSize: 6,
          lineStyle: { width: 2.5, color: item.color },
          itemStyle: { color: item.color },
          areaStyle: index === 0
            ? {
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
              }
            : undefined,
          data,
        }
      }
      return {
        name: item.name,
        type: 'bar',
        barMaxWidth: 24,
        itemStyle: { color: item.color, borderRadius: [5, 5, 0, 0] },
        data,
        markLine: mode === 'intake' && index === 0 && avg > 0
          ? {
              silent: true,
              symbol: 'none',
              lineStyle: { color: palette.primaryLight, type: 'dashed', width: 1.5 },
              label: { formatter: `${avgPrefix} ${compactTick(avg)}`, position: 'insideEndTop', color: palette.primary, fontSize: 12 },
              data: [{ yAxis: avg }],
            }
          : undefined,
      }
    }),
  }
}

export interface ProvinceRow {
  rank: number
  name: string
  shortName: string
  purchaser: number
  winbid: number
  total: number
  passPurchaser: number
  passWinbid: number
  passed: number
  unpassed: number
  purchaserPct: number
  winbidPct: number
  passedPct: number
  unpassedPct: number
  share: string
  passRate: string
}

export function buildProvinceRows(
  provinces: TenderPoint[],
  selected: string[],
  sortBy: 'total' | 'delivery' | 'passed' = 'total',
): ProvinceRow[] {
  const totalSum = provinces.reduce((sum, row) => sum + row.purchaser + row.winbid, 0)
  const maxTotal = Math.max(1, ...provinces.map(row => row.purchaser + row.winbid))
  const needles = selected.map(item => shortProvinceName(item))
  const matched = needles.length
    ? provinces.filter((row) => {
        const raw = row.province || '未填写省份'
        const short = shortProvinceName(raw)
        return selected.includes(raw) || needles.includes(short)
      })
    : provinces
  const getPassed = (row: TenderPoint) =>
    row.purchaser_passed !== undefined && row.winbid_passed !== undefined
      ? (row.purchaser_passed || 0) + (row.winbid_passed || 0)
      : row.tagged
  const ordered = (sortBy === 'delivery' || sortBy === 'passed')
    ? [...matched].sort((a, b) => getPassed(b) - getPassed(a) || (b.purchaser + b.winbid) - (a.purchaser + a.winbid))
    : matched
  return ordered.map((row, index) => {
    const total = row.purchaser + row.winbid
    const passPurchaser = row.purchaser_passed ?? 0
    const passWinbid = row.winbid_passed ?? 0
    const passed = row.purchaser_passed !== undefined && row.winbid_passed !== undefined
      ? passPurchaser + passWinbid
      : row.tagged
    const unpassed = Math.max(0, total - passed)
    const name = row.province || '未填写省份'
    return {
      rank: index + 1,
      name,
      shortName: shortProvinceName(name),
      purchaser: row.purchaser,
      winbid: row.winbid,
      total,
      passPurchaser,
      passWinbid,
      passed,
      unpassed,
      purchaserPct: (row.purchaser / maxTotal) * 100,
      winbidPct: (row.winbid / maxTotal) * 100,
      passedPct: (passed / maxTotal) * 100,
      unpassedPct: (unpassed / maxTotal) * 100,
      share: totalSum ? `${((total * 100) / totalSum).toFixed(1)}%` : '0.0%',
      passRate: total ? `${((passed * 100) / total).toFixed(1)}%` : '0.0%',
    }
  })
}

export function structureDonutOption(
  purchaser: number,
  winbid: number,
  purchaserPassed: number,
  winbidPassed: number,
  palette: ChartPalette,
): ChartOption {
  const pUnpass = Math.max(0, purchaser - purchaserPassed)
  const wUnpass = Math.max(0, winbid - winbidPassed)

  return {
    tooltip: {
      trigger: 'item',
      ...tooltipStyle(palette),
      formatter: '{b}：{c} 条（{d}%）',
    },
    series: [
      {
        type: 'pie',
        radius: ['62%', '84%'],
        center: ['50%', '50%'],
        avoidLabelOverlap: false,
        minAngle: 6,
        padAngle: 1,
        itemStyle: { borderRadius: 4, borderColor: palette.surface, borderWidth: 1 },
        label: { show: false },
        data: [
          { name: '招标 - 审核通过', value: purchaserPassed, itemStyle: { color: palette.purchaserPass } },
          { name: '招标 - 待审未通过', value: pUnpass, itemStyle: { color: palette.purchaserUnpass } },
          { name: '中标 - 审核通过', value: winbidPassed, itemStyle: { color: palette.winbidPass } },
          { name: '中标 - 待审未通过', value: wUnpass, itemStyle: { color: palette.winbidUnpass } },
        ],
      },
    ],
  }
}
