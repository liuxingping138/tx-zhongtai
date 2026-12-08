import { describe, expect, it } from 'vitest'
import { chartPalette } from '@/components/charts/echarts'
import { isolatedHtml } from './content'
import { buildDetailSections, SYSTEM_SECTION } from '@/components/detailSections'
import { applyDefaultDateRange, initialQuery, recentDaysRange, tenderColumns, tenderDetailGroups, validateTenderSearch } from './fields'
import { buildProvinceRows, compactCount, periodAverage, periodLabel, presetRange, quarterRange, recentRange, shortProvinceName, statisticsChart, structureDonutOption, yearRange } from './statistics'

interface BarSeries { data: unknown[]; markLine: { z: number; label: { show: boolean }; data: Array<{ yAxis: number }> } }
function legendFormatter(option: ReturnType<typeof statisticsChart>): (name: string) => string {
  return (option.legend as { formatter: (name: string) => string }).formatter
}
const firstBars = (option: ReturnType<typeof statisticsChart>, at = 0) => (option.series as BarSeries[])[at] as BarSeries

describe('招中标页面规则', () => {
  it('两种列表包含各自 Excel 字段且不带大正文', () => {
    expect(tenderColumns('winbid').map(column => column.prop)).toContain('accepted_amount')
    expect(tenderColumns('purchaser').map(column => column.prop)).toContain('open_date')
    expect(tenderColumns('purchaser').map(column => column.prop)).not.toContain('content')
    expect(initialQuery().project_status).toBe('1')
  })
  it('默认日期按北京时间跨日计算，并支持本季与今年预设', () => {
    const crossMidnight = new Date('2026-11-11T18:00:00Z') // 北京时间 2026-11-12
    expect(recentRange(crossMidnight)).toEqual(['2026-11-06', '2026-11-12'])
    expect(quarterRange(crossMidnight)).toEqual(['2026-10-01', '2026-11-12'])
    expect(quarterRange(new Date('2026-02-15T04:00:00Z'))).toEqual(['2026-01-01', '2026-02-15'])
    expect(yearRange(crossMidnight)).toEqual(['2026-01-01', '2026-11-12'])
    expect(presetRange('7d', crossMidnight)).toEqual(['2026-11-06', '2026-11-12'])
    expect(presetRange('30d', crossMidnight)).toEqual(['2026-10-14', '2026-11-12'])
    expect(presetRange('quarter', crossMidnight)).toEqual(['2026-10-01', '2026-11-12'])
    expect(presetRange('year', crossMidnight)).toEqual(['2026-01-01', '2026-11-12'])
  })
  it('原文保留排版、剥离危险标签并动态读取主题令牌', () => {
    const tokens: Record<string, string> = {
      '--zt-panel': '#1e1f23',
      '--zt-ink-900': '#e8eaed',
      '--zt-blue-600': '#8ab4f8',
      '--zt-border-strong': '#5f6368',
      '--zt-table-head': '#23252a',
    }
    const style = { getPropertyValue: (name: string) => tokens[name] ?? '' }
    const html = isolatedHtml(
      '<meta http-equiv="refresh" content="0"><base href="https://evil.test"><script>alert(1)</script><table><tr><td>正文</td></tr></table>',
      true,
      style,
    )
    expect(html).toContain('<table>')
    expect(html).toContain("default-src 'none'")
    expect(html).toContain("form-action 'none'")
    expect(html).not.toContain('alert(1)')
    expect(html).not.toContain('<script')
    expect(html).not.toContain('<base')
    expect(html).not.toContain('http-equiv="refresh"')
    expect(html).toContain('#1e1f23')
    expect(html).toContain('#8ab4f8')
    expect(html.indexOf('Content-Security-Policy')).toBeLessThan(html.indexOf('<table>'))
  })
  it('相同工作量用并列柱展示避免折线重叠', () => {
    const option = statisticsChart([{ date: '2026-11-12', purchaser: 10, winbid: 5, tagged: 3, enriched: 3, scenario: 0 }], chartPalette(), 'work')
    expect(option.series).toHaveLength(3)
    expect(option.series).toEqual([
      expect.objectContaining({ data: [3] }), expect.objectContaining({ data: [3] }), expect.objectContaining({ data: [0] }),
    ])
  })
  it('大数压缩、省份简称与结构环形图生成正确', () => {
    expect(compactCount(999)).toBe('999')
    expect(compactCount(47_352_244)).toBe('4735.2万')
    expect(compactCount(123_456_789)).toBe('1.23亿')
    expect(shortProvinceName('新疆维吾尔自治区')).toBe('新疆')
    expect(shortProvinceName('广东省')).toBe('广东')
    expect(recentRange(new Date('2026-11-11T18:00:00Z'), 14)).toEqual(['2026-10-30', '2026-11-12'])
    const donut = structureDonutOption(200, 100, 20, 10, chartPalette())
    expect(donut.series).toHaveLength(1)
    const donutSeries = (donut.series as Array<{ data: unknown[]; minAngle?: number; padAngle?: number }>)[0]
    expect(donutSeries?.data).toHaveLength(4)
    expect(donutSeries?.minAngle).toBeGreaterThanOrEqual(6)
    expect(donutSeries?.padAngle).toBeLessThanOrEqual(1)
  })
  it('接入趋势支持折线面积模式、空数据及 Y 轴万级缩写', () => {
    const palette = chartPalette()
    const lineOpt = statisticsChart(
      [{ date: '2026-11-12', purchaser: 12000, winbid: 8000, tagged: 0, enriched: 0, scenario: 0 }],
      palette,
      'intake',
      'line',
    )
    expect(lineOpt.series).toHaveLength(2)
    const emptyOpt = statisticsChart([], palette, 'intake', 'bar')
    expect(emptyOpt.series).toHaveLength(2)
    const formatter = (lineOpt.yAxis as { axisLabel: { formatter: (v: number) => string } }).axisLabel.formatter
    expect(formatter(20_000)).toBe('2万')
    expect(formatter(15_000)).toBe('1.5万')
    expect(formatter(500)).toBe('500')

  })
  it('长区间按周、按月画图：残段调淡、均值只算完整段、提示框写起止', () => {
    const palette = chartPalette()
    const point = (date: string, end: string, days: number, periodDays: number, purchaser: number) =>
      ({ date, end, days, period_days: periodDays, purchaser, winbid: 0, tagged: 0, enriched: 0, scenario: 0 })
    // 10-01 是周四：第一周只有 4 天；12-07 是周一：最后一周只有 1 天
    const weeks = [
      point('2026-10-01', '2026-10-04', 4, 7, 400),
      point('2026-10-05', '2026-10-11', 7, 7, 700),
      point('2026-10-12', '2026-10-18', 7, 7, 900),
      point('2026-12-07', '2026-12-07', 1, 7, 100),
    ]
    const weekOpt = statisticsChart(weeks, palette, 'intake', 'bar', 'week')
    expect((weekOpt.xAxis as { data: string[] }).data).toEqual(['10-01起', '10-05起', '10-12起', '12-07起'])
    const weekBars = firstBars(weekOpt)
    expect(weekBars.data[0]).toEqual({ value: 400, itemStyle: { opacity: 0.45 } })
    expect(weekBars.data[1]).toBe(700)
    // 周均只算完整的两周，不被首尾残周拉低
    expect(weekBars.markLine.data[0]).toEqual({ yAxis: 800 })
    expect(legendFormatter(weekOpt)('招标')).toBe('招标（周均 800）')
    const tooltip = (weekOpt.tooltip as { formatter: (params: unknown) => string }).formatter
    expect(tooltip([{ dataIndex: 3, seriesName: '招标', value: 100 }])).toContain('2026-12-07 ~ 12-07（1 天，不满一周）')

    const months = [point('2026-10-01', '2026-10-31', 31, 31, 31_000), point('2026-12-01', '2026-12-07', 7, 31, 7_000)]
    const monthOpt = statisticsChart(months, palette, 'intake', 'bar', 'month')
    expect((monthOpt.xAxis as { data: string[] }).data).toEqual(['2026-10', '2026-12'])
    expect(legendFormatter(monthOpt)('招标')).toBe('招标（月均 3.1万）')
  })
  it('招标、中标并排的柱子各画各的均线，数值放图例、虚线放柱后避免压柱重叠', () => {
    const day = (date: string, purchaser: number, winbid: number) => ({ date, purchaser, winbid, tagged: 0, enriched: 0, scenario: 0 })
    const option = statisticsChart([day('2026-12-01', 600, 400), day('2026-12-02', 400, 200)], chartPalette(), 'intake', 'bar')
    const purchaser = firstBars(option, 0).markLine
    const winbid = firstBars(option, 1).markLine
    expect(purchaser.data[0]).toEqual({ yAxis: 500 })
    expect(winbid.data[0]).toEqual({ yAxis: 300 })
    expect(purchaser.label.show).toBe(false)
    expect(winbid.label.show).toBe(false)
    expect(purchaser.z).toBe(1)
    expect(legendFormatter(option)('招标')).toBe('招标（日均 500）')
    expect(legendFormatter(option)('中标')).toBe('中标（日均 300）')
    // 平滑趋势图与处理量图不画均线，图例只显示名称
    const lineOpt = statisticsChart([day('2026-12-01', 600, 400)], chartPalette(), 'intake', 'line')
    expect(legendFormatter(lineOpt)('招标')).toBe('招标')
    expect(firstBars(statisticsChart([day('2026-12-01', 1, 1)], chartPalette(), 'work', 'bar')).markLine).toBeUndefined()
  })
  it('按项目名称查询必须先选完整且不超过 366 天的日期范围', () => {
    expect(validateTenderSearch(initialQuery())).toBeNull()
    const emptyDates = { ...initialQuery(), public_date_from: '', public_date_to: '' }
    expect(validateTenderSearch({ ...emptyDates, project_name: '智慧城市' })).toContain('日期范围')
    expect(validateTenderSearch({ ...emptyDates, project_name: '智慧城市', collect_date_from: '2026-11-01' })).toContain('日期范围')
    expect(validateTenderSearch({
      ...emptyDates,
      project_name: '智慧城市',
      collect_date_from: '2025-01-01',
      collect_date_to: '2026-11-12',
    })).toContain('366')
    expect(validateTenderSearch({
      ...emptyDates,
      project_name: '智慧城市',
      collect_date_from: '2026-11-01',
      collect_date_to: '2026-11-12',
    })).toBeNull()
    expect(validateTenderSearch({
      ...emptyDates,
      project_name: '智慧城市',
      public_date_from: '2026-11-01',
      public_date_to: '2026-11-12',
    })).toBeNull()
  })
  it('分省统计按全量及通过量排序并计算通过率与拆解量', () => {
    const sample = [
      { province: '广东省', purchaser: 60, winbid: 40, tagged: 20, enriched: 20, scenario: 0, purchaser_passed: 12, winbid_passed: 8 },
      { province: '浙江省', purchaser: 30, winbid: 20, tagged: 40, enriched: 40, scenario: 0, purchaser_passed: 25, winbid_passed: 15 },
      { province: '', purchaser: 10, winbid: 0, tagged: 0, enriched: 0, scenario: 0, purchaser_passed: 0, winbid_passed: 0 },
    ]
    const totalRows = buildProvinceRows(sample, [], 'total')
    const topTotal = totalRows[0]!
    const lastTotal = totalRows[2]!
    expect(topTotal.name).toBe('广东省')
    expect(topTotal.passRate).toBe('20.0%')
    expect(topTotal.unpassed).toBe(80)
    expect(topTotal.passPurchaser).toBe(12)
    expect(topTotal.passWinbid).toBe(8)
    expect(lastTotal.name).toBe('未填写省份')

    const deliveryRows = buildProvinceRows(sample, [], 'delivery')
    const topDelivery = deliveryRows[0]!
    expect(topDelivery.name).toBe('浙江省')
    expect(topDelivery.passed).toBe(40)
    expect(topDelivery.passPurchaser).toBe(25)
    expect(topDelivery.passWinbid).toBe(15)
    expect(topDelivery.passRate).toBe('80.0%')
  })
  it('分省统计支持码表省份名称过滤', () => {
    const sample = [
      { province: '广东省', purchaser: 60, winbid: 40, tagged: 20, enriched: 20, scenario: 0 },
      { province: '浙江省', purchaser: 30, winbid: 20, tagged: 40, enriched: 40, scenario: 0 },
    ]
    const filtered = buildProvinceRows(sample, ['浙江'], 'delivery')
    expect(filtered).toHaveLength(1)
    expect(filtered[0]?.name).toBe('浙江省')
  })
  it('详情页按业务主题分组且列表字段核心信息前置', () => {
    const purchaserCols = tenderColumns('purchaser').map(col => col.prop)
    expect(purchaserCols.slice(0, 3)).toEqual(['project_name', 'project_status', 'public_date'])
    const sections = buildDetailSections(tenderColumns('winbid'), tenderDetailGroups('winbid'))
    expect(sections.map(s => s.title)).toEqual(['项目核心信息', '招中标主体与地区', '行业与场景标签', SYSTEM_SECTION])
  })
  it('方案A默认注入近7天发布时间，支持清空兜底且不覆盖已有日期', () => {
    const testDate = new Date(2026, 10, 13) // 2026-11-13
    expect(recentDaysRange(7, testDate)).toEqual(['2026-11-07', '2026-11-13'])
    // 跨零点（UTC 18:00 = 北京次日 02:00）也按北京日期计算
    expect(recentDaysRange(7, new Date('2026-11-11T18:00:00Z'))).toEqual(['2026-11-06', '2026-11-12'])

    // initialQuery 默认带入近 7 天发布时间
    const defaultQuery = initialQuery()
    expect(defaultQuery.public_date_from).toBeTruthy()
    expect(defaultQuery.public_date_to).toBeTruthy()

    // 若日期被清空：applyDefaultDateRange 自动补齐近 7 天
    const emptyDateQuery = { ...initialQuery(), public_date_from: '', public_date_to: '' }
    expect(applyDefaultDateRange(emptyDateQuery)).toBe(true)
    expect(emptyDateQuery.public_date_from).toBeTruthy()
    expect(emptyDateQuery.public_date_to).toBeTruthy()

    // 已有其他日期时：不覆盖
    const queryWithOtherDate = { ...initialQuery(), public_date_from: '', public_date_to: '', collect_date_from: '2026-11-01' }
    expect(applyDefaultDateRange(queryWithOtherDate)).toBe(false)
    expect(queryWithOtherDate.public_date_from).toBe('')

    // URL 基线用 initialQuery(false) 留空日期：改用采集时间后，不回填近 7 天发布时间
    const urlBase = initialQuery(false)
    expect(urlBase.public_date_from).toBe('')
    expect(urlBase.public_date_to).toBe('')
    const byCollect = { ...urlBase, collect_date_from: '2026-10-01', collect_date_to: '2026-10-31' }
    expect(applyDefaultDateRange(byCollect)).toBe(false)
    expect(byCollect.public_date_from).toBe('')
  })
  it('按周、按月的标签写出起止，不满一整段的注明天数', () => {
    const base = { purchaser: 0, winbid: 0, tagged: 0, enriched: 0, scenario: 0 }
    expect(periodLabel({ date: '2026-11-19' }, 'day')).toBe('2026-11-19')
    expect(periodLabel({ date: '2026-10-05', end: '2026-10-11', days: 7, period_days: 7 }, 'week')).toBe('2026-10-05 ~ 10-11')
    expect(periodLabel({ date: '2026-12-01', end: '2026-12-07', days: 7, period_days: 31 }, 'month')).toBe('2026年12月（1–7日，不满一月）')
    expect(periodLabel({ date: '2026-11-01', end: '2026-11-30', days: 30, period_days: 30 }, 'month')).toBe('2026年11月')
    // 一段完整的都没有：按日均折算成一整周
    const partial = [
      { ...base, date: '2026-10-01', end: '2026-10-04', days: 4, period_days: 7, purchaser: 400 },
      { ...base, date: '2026-10-05', end: '2026-10-06', days: 2, period_days: 7, purchaser: 200 },
    ]
    expect(periodAverage(partial, 'week')).toBe(700)
    expect(periodAverage([], 'week')).toBe(0)
    // 老接口没给天数：当作完整
    expect(periodAverage([{ ...base, date: '2026-10', purchaser: 50 }], 'month')).toBe(50)
  })
})
