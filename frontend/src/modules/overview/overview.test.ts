import { describe, expect, it } from 'vitest'

import type { OverviewEmployeeRow, OverviewTrendPoint } from '@/api/overview'
import { resolveTrackedPage } from '@/composables/useActivityTracker'
import {
  avatarColorVar,
  countEmployeesByStatus,
  filterAndSortEmployees,
  formatDeltaPct,
  formatDuration,
  formatHoursShort,
  formatRelativeTime,
  formatTimelineRange,
  moduleColorVar,
} from './overview'
import { overviewTrendOption } from './overviewChart'

const SAMPLE_EMPLOYEES: OverviewEmployeeRow[] = [
  {
    user_id: 'u1',
    username: 'mali',
    display_name: '马丽',
    roles: ['智库编辑'],
    is_admin: false,
    online: true,
    current_module: 'thinktank',
    current_module_name: '智库',
    current_page_title: '资料库',
    live_stay_seconds: 900,
    active_days: 6,
    max_days: 7,
    duration_seconds: 7200,
    pv: 120,
    actions: 42,
    top_places: [{ module_key: 'thinktank', module_name: '智库', page_path: '/thinktank/knowledge', page_title: '资料库', duration_seconds: 5000, pv: 80, pct: 69 }],
    last_active_at: '2026-11-30T03:00:00Z',
  },
  {
    user_id: 'u2',
    username: 'gaoxuemei',
    display_name: '高雪梅',
    roles: ['政企客户经理'],
    is_admin: false,
    online: false,
    current_module: null,
    current_module_name: null,
    current_page_title: null,
    live_stay_seconds: 0,
    active_days: 0,
    max_days: 7,
    duration_seconds: 0,
    pv: 0,
    actions: 0,
    top_places: [],
    last_active_at: null,
  },
]

describe('平台概览计算与埋点解析', () => {
  it('格式化时长、环比、相对时间与时间段', () => {
    expect(formatDuration(0)).toBe('0 分钟')
    expect(formatDuration(35)).toBe('不足 1 分钟')
    expect(formatDuration(1800)).toBe('30 分钟')
    expect(formatDuration(5400)).toBe('1小时 30分')
    expect(formatDuration(7200)).toBe('2小时')
    expect(formatHoursShort(0)).toBe('0 分')
    expect(formatHoursShort(30)).toBe('<1 分')
    expect(formatHoursShort(5400)).toBe('1.5 小时')
    expect(formatDeltaPct(12.34)).toBe('+12.3%')
    expect(formatDeltaPct(-5)).toBe('-5.0%')
    expect(formatDeltaPct(null)).toBe('—')
    const now = Date.parse('2026-11-30T03:30:00Z')
    expect(formatRelativeTime('2026-11-30T03:29:30Z', now)).toBe('刚刚')
    expect(formatRelativeTime('2026-11-30T03:00:00Z', now)).toBe('30 分钟前')
    expect(formatRelativeTime('2026-11-30T01:00:00Z', now)).toBe('2 小时前')
    expect(formatRelativeTime('2026-11-29T03:30:00Z', now)).toBe('1 天前')
    expect(formatRelativeTime('not-a-date', now)).toBe('—')
    expect(formatRelativeTime(null, now)).toBe('从未登录')
    expect(formatTimelineRange('2026-11-30T02:00:00Z', '2026-11-30T02:30:00Z', true)).toContain('进行中')
    expect(formatTimelineRange('2026-11-30T02:00:00Z', '2026-11-30T02:30:00Z', false)).toContain('-')
    expect(formatTimelineRange('2026-11-30T02:00:00Z', '2026-11-30T02:00:00Z', false)).not.toContain(' - ')
    expect(formatTimelineRange('bad', 'bad', false)).toBe('')
    expect(moduleColorVar('thinktank')).toBe('var(--zt-blue-600)')
    expect(moduleColorVar('unknown')).toBe('var(--zt-ink-400)')
    expect(avatarColorVar('mali')).toContain('var(--zt-avatar-')
  })

  it('员工状态计数、筛选与排序', () => {
    expect(countEmployeesByStatus(SAMPLE_EMPLOYEES)).toEqual({ all: 2, online: 1, active: 1, inactive: 1 })
    expect(filterAndSortEmployees(SAMPLE_EMPLOYEES, 'online', '', 'duration_seconds', 'desc').map(e => e.user_id)).toEqual(['u1'])
    expect(filterAndSortEmployees(SAMPLE_EMPLOYEES, 'active', '', 'duration_seconds', 'desc').map(e => e.user_id)).toEqual(['u1'])
    expect(filterAndSortEmployees(SAMPLE_EMPLOYEES, 'inactive', '', 'duration_seconds', 'desc').map(e => e.user_id)).toEqual(['u2'])
    expect(filterAndSortEmployees(SAMPLE_EMPLOYEES, 'all', '政企', 'pv', 'desc').map(e => e.user_id)).toEqual(['u2'])
    expect(filterAndSortEmployees(SAMPLE_EMPLOYEES, 'all', '', 'duration_seconds', 'asc').map(e => e.user_id)).toEqual(['u2', 'u1'])
    expect(filterAndSortEmployees(SAMPLE_EMPLOYEES, 'all', '', 'last_active_at', 'desc').map(e => e.user_id)).toEqual(['u1', 'u2'])
  })

  it('生成 4 维趋势图配置并支持悬浮四项指标', () => {
    const pts: OverviewTrendPoint[] = [
      { label: '11-29', uv: 8, pv: 120, duration_seconds: 10800, actions: 30 },
      { label: '11-30', uv: 12, pv: 180, duration_seconds: 18000, actions: 48 },
    ]
    const palette = {
      primary: '#3355dd',
      primaryLight: '#9aacee',
      ink: '#0f172a',
      inkMuted: '#64748b',
      border: '#e2e8f0',
      gridLine: '#f1f5f9',
      surface: '#ffffff',
      success: '#22a06b',
      warning: '#d9822b',
      danger: '#dc4c3e',
      muted: '#94a3b8',
      areaTop: 'rgba(51,85,221,0.16)',
      areaBottom: 'rgba(51,85,221,0)',
      weekendBand: 'rgba(0,0,0,0.03)',
      weekendBar: 'rgba(0,0,0,0.2)',
      tooltipShadow: 'none',
      purchaserPass: '#3355dd',
      purchaserUnpass: '#94a3b8',
      winbidPass: '#22a06b',
      winbidUnpass: '#d9822b',
    }
    const optDur = overviewTrendOption(pts, 'duration', palette) as Record<string, unknown>
    expect((optDur.series as Array<{ data: number[] }>)[0]?.data).toEqual([3, 5])
    const optUv = overviewTrendOption(pts, 'uv', palette) as Record<string, unknown>
    expect((optUv.series as Array<{ data: number[] }>)[0]?.data).toEqual([8, 12])
    const optPv = overviewTrendOption(pts, 'pv', palette) as Record<string, unknown>
    expect((optPv.series as Array<{ data: number[] }>)[0]?.data).toEqual([120, 180])
    const optAct = overviewTrendOption(pts, 'actions', palette) as Record<string, unknown>
    expect((optAct.series as Array<{ data: number[] }>)[0]?.data).toEqual([30, 48])

    const tooltip = optDur.tooltip as { formatter: (params: unknown) => string }
    const html = tooltip.formatter([{ dataIndex: 1 }])
    expect(html).toContain('11-30')
    expect(html).toContain('180 次')
    expect(html).toContain('5小时')
    expect(tooltip.formatter([{ dataIndex: 99 }])).toBe('')
    const markLine = (optDur.series as Array<{ markLine?: { label: { formatter: () => string } } }>)[0]?.markLine
    expect(markLine?.label.formatter()).toContain('均值')
  })

  it('埋点路径规范化：详情页归并到父菜单页面并忽略登录和错误页', () => {
    expect(resolveTrackedPage({ path: '/login', meta: {} })).toBeNull()
    expect(resolveTrackedPage({ path: '/thinktank/knowledge/uuid-123', meta: { menuPath: '/thinktank/knowledge', title: '资料库文件预览' } })).toEqual({
      pagePath: '/thinktank/knowledge',
      pageTitle: '资料库',
      moduleKey: 'thinktank',
    })
    expect(resolveTrackedPage({ path: '/overview', meta: { title: '平台概览' } })).toEqual({
      pagePath: '/overview',
      pageTitle: '平台概览',
      moduleKey: 'overview',
    })
  })
})
