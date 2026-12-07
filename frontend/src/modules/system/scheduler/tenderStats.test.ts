import { describe, expect, it } from 'vitest'

import { tenderStatsProgress, tenderStatsResultText, tenderStatsRunText } from './tenderStats'

const result = {
  date_from: '2021-03-01', date_to: '2026-12-06', days_synced: 80, recent: 60, signal: 3, backfill: 0, rotation: 17,
}

describe('招中标统计同步', () => {
  it('写出这次重算了多少、按什么原因，以及统计表算到哪天', () => {
    expect(tenderStatsResultText(result)).toBe(
      '重算 80 个（招标 / 中标 × 采集日）：最近 60 个，已通过表有变动 3 个，轮换重算历史 17 个 · 统计表覆盖 2021-03-01 至 2026-12-06',
    )
    expect(tenderStatsProgress({ result } as never)).toBe('统计到 2026-12-06')
  })

  it('源库为空、失败、没跑过都有交代', () => {
    expect(tenderStatsResultText({ ...result, date_from: undefined, date_to: undefined, days_synced: 0 })).toBe('源库还没有数据，没有可统计的采集日')
    expect(tenderStatsRunText({ result: null, error_message: '部分采集日统计失败：2 个' })).toBe('部分采集日统计失败：2 个')
    expect(tenderStatsProgress(null)).toBe('—')
  })
})
