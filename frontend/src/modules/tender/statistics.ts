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

type PeriodPoint = Pick<TenderPoint, 'date' | 'end' | 'days' | 'period_days'>

/** 区间首尾那一段不满一整周、一整月（老接口没给天数的当作完整）。 */
export function isPartialPeriod(point: PeriodPoint): boolean {
  return (point.days ?? 1) < (point.period_days ?? 1)
}

/** 坐标轴的短标签：日「MM-DD」，周写这一段在区间里的第一天「MM-DD起」，月「YYYY-MM」。 */
export function periodAxisLabel(point: PeriodPoint, granularity: TenderGranularity): string {
  const start = point.date ?? ''
  if (granularity === 'day') return start.slice(5)
  if (granularity === 'week') return `${start.slice(5)}起`
  return start.slice(0, 7)
}

/** 表格、提示框的完整标签：写出这一段的起止，不满一整段的注明实际天数，免得被看成数据骤降。 */
export function periodLabel(point: PeriodPoint, granularity: TenderGranularity): string {
  const start = point.date ?? ''
  const end = point.end ?? start
  if (granularity === 'day') return start
  if (granularity === 'week') {
    const text = `${start} ~ ${end.slice(5)}`
    return isPartialPeriod(point) ? `${text}（${point.days} 天，不满一周）` : text
  }
  const text = `${start.slice(0, 4)}年${Number(start.slice(5, 7))}月`
  return isPartialPeriod(point) ? `${text}（${Number(start.slice(8))}–${Number(end.slice(8))}日，不满一月）` : text
}

/**
 * 日均 / 周均 / 月均：周、月只拿完整的段算；一段完整的都没有时按日均折算成一整段。
 * `pick` 取每段要平均的数，默认招标 + 中标合计。
 */
export function periodAverage(
  points: TenderPoint[],
  granularity: TenderGranularity,
  pick: (point: TenderPoint) => number = point => point.purchaser + point.winbid,
): number {
  if (!points.length) return 0
  const intake = (rows: TenderPoint[]) => rows.reduce((sum, item) => sum + pick(item), 0)
  if (granularity === 'day') return Math.round(intake(points) / points.length)
  const full = points.filter(point => !isPartialPeriod(point))
  if (full.length) return Math.round(intake(full) / full.length)
  const days = points.reduce((sum, point) => sum + (point.days ?? 1), 0)
  const span = points.reduce((sum, point) => sum + (point.period_days ?? 1), 0) / points.length
  return Math.round((intake(points) / (days || 1)) * span)
}

function averageLine(avg: number, color: string) {
  if (avg <= 0) return undefined
  return {
    silent: true,
    symbol: 'none',
    // 均线画在柱子后面、网格线前面，不切断柱体；数值放到图例里，彻底避免压柱子和两条均线文字相撞
    z: 1,
    lineStyle: { color, type: [4, 4], width: 1.2, opacity: 0.65 },
    label: { show: false },
    data: [{ yAxis: avg }],
  }
}

interface AxisTooltipItem { dataIndex: number; marker?: string; seriesName?: string; value?: unknown }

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

  const dates = points.map(point => periodAxisLabel(point, granularity))
  const avgPrefix = granularity === 'month' ? '月均' : (granularity === 'week' ? '周均' : '日均')
  const avgByName = new Map<string, number>()
  if (mode === 'intake' && chartType === 'bar') {
    for (const item of seriesSpecs) {
      const avg = periodAverage(points, granularity, point => Number(point[item.key as keyof TenderPoint] ?? 0))
      if (avg > 0) avgByName.set(item.name, avg)
    }
  }
  // 提示框标题写完整起止和不满一段的天数；标签只由日期拼成，没有用户输入
  const tooltipFormatter = (params: unknown) => {
    const items = (Array.isArray(params) ? params : [params]) as AxisTooltipItem[]
    const point = points[items[0]?.dataIndex ?? -1]
    const lines = items.map(item => `${item.marker ?? ''}${item.seriesName ?? ''}　${Number(item.value ?? 0).toLocaleString('zh-CN')}`)
    return [point ? periodLabel(point, granularity) : '', ...lines].join('<br/>')
  }

  return {
    tooltip: { trigger: 'axis', ...tooltipStyle(palette), formatter: tooltipFormatter },
    legend: {
      top: 0,
      left: 0,
      itemWidth: 10,
      itemHeight: 10,
      itemGap: 18,
      formatter: (name: string) => {
        const avg = avgByName.get(name)
        return avg ? `${name}（${avgPrefix} ${compactTick(avg)}）` : name
      },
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
      const pick = (point: TenderPoint) => Number(point[item.key as keyof TenderPoint] ?? 0)
      const values = points.map(pick)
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
          data: values,
        }
      }
      // 不满一整段的柱子调淡，一眼看出它只有几天，不是数据掉下去了
      const data = values.map((value, at) => (isPartialPeriod(points[at] ?? {}) ? { value, itemStyle: { opacity: 0.45 } } : value))
      return {
        name: item.name,
        type: 'bar',
        barMaxWidth: 24,
        itemStyle: { color: item.color, borderRadius: [5, 5, 0, 0] },
        data,
        // 柱子是招标、中标并排的，均线也各画各的：合计的均值比任何一根柱子都高，会落到画布外面，也没法和单根柱子比
        markLine: mode === 'intake' ? averageLine(avgByName.get(item.name) ?? 0, item.color) : undefined,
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
