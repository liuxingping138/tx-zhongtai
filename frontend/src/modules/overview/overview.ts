/** 平台概览纯计算：时长/时间格式化、模块色映射、员工筛选与排序。 */
import type { OverviewEmployeeRow, OverviewModuleKey, OverviewPreset } from '@/api/overview'

export type TrendMetricKey = 'uv' | 'pv' | 'duration' | 'actions'
export type RankMetricKey = 'duration' | 'pv'
export type EmpStatusFilter = 'all' | 'online' | 'active' | 'inactive'
export type EmpSortKey = 'active_days' | 'duration_seconds' | 'pv' | 'actions' | 'last_active_at'
export type SortDir = 'asc' | 'desc'

export const PRESET_OPTIONS: { value: Exclude<OverviewPreset, 'custom'>; label: string }[] = [
  { value: 'today', label: '今日' },
  { value: '7d', label: '近 7 天' },
  { value: '30d', label: '近 30 天' },
  { value: 'month', label: '本月' },
]

export const MODULE_OPTIONS: { value: OverviewModuleKey; label: string }[] = [
  { value: 'all', label: '全部模块' },
  { value: 'thinktank', label: '智库' },
  { value: 'policy', label: '政策' },
  { value: 'tender', label: '招中标' },
  { value: 'ai', label: 'AI提问' },
  { value: 'codebook', label: '码表管理' },
  { value: 'system', label: '系统管理' },
]

export const MODULE_COLOR_VAR: Record<string, string> = {
  thinktank: 'var(--zt-blue-600)',
  ai: 'var(--zt-blue-700)',
  policy: 'var(--zt-teal-text)',
  codebook: 'var(--zt-success)',
  tender: 'var(--zt-ink-500)',
  system: 'var(--zt-ink-400)',
  overview: 'var(--zt-blue-800)',
}

const AVATAR_VARS = [
  'var(--zt-avatar-1)',
  'var(--zt-avatar-2)',
  'var(--zt-avatar-3)',
  'var(--zt-avatar-4)',
  'var(--zt-avatar-5)',
  'var(--zt-avatar-6)',
  'var(--zt-avatar-7)',
  'var(--zt-avatar-8)',
]

export function moduleColorVar(key: string | null | undefined): string {
  return (key && MODULE_COLOR_VAR[key]) || 'var(--zt-ink-400)'
}

export function avatarColorVar(seed: string): string {
  let hash = 0
  for (let i = 0; i < seed.length; i++) {
    hash = (hash * 31 + seed.charCodeAt(i)) % 997
  }
  return AVATAR_VARS[Math.abs(hash) % AVATAR_VARS.length] ?? 'var(--zt-avatar-1)'
}

export function formatDuration(seconds: number): string {
  if (!seconds || seconds <= 0) return '0 分钟'
  if (seconds < 60) return '不足 1 分钟'
  const mins = Math.round(seconds / 60)
  if (mins < 60) return `${mins} 分钟`
  const h = Math.floor(mins / 60)
  const m = mins % 60
  return m > 0 ? `${h}小时 ${m}分` : `${h}小时`
}

export function formatHoursShort(seconds: number): string {
  if (!seconds || seconds <= 0) return '0 分'
  if (seconds < 60) return '<1 分'
  const mins = Math.round(seconds / 60)
  if (mins < 60) return `${mins} 分`
  return `${(seconds / 3600).toFixed(1)} 小时`
}

export function formatDeltaPct(delta: number | null): string {
  if (delta === null || Number.isNaN(delta)) return '—'
  const sign = delta > 0 ? '+' : ''
  return `${sign}${delta.toFixed(1)}%`
}

export function formatRelativeTime(iso: string | null, nowMs = Date.now()): string {
  if (!iso) return '从未登录'
  const ts = Date.parse(iso)
  if (Number.isNaN(ts)) return '—'
  const diffMin = Math.max(0, Math.floor((nowMs - ts) / 60_000))
  if (diffMin < 2) return '刚刚'
  if (diffMin < 60) return `${diffMin} 分钟前`
  if (diffMin < 1440) return `${Math.floor(diffMin / 60)} 小时前`
  const days = Math.floor(diffMin / 1440)
  return `${days} 天前`
}

export function formatTimelineRange(startedIso: string, endedIso: string, ongoing: boolean): string {
  const start = new Date(startedIso)
  const end = new Date(endedIso)
  if (Number.isNaN(start.getTime())) return ''
  const pad = (n: number) => String(n).padStart(2, '0')
  const dayStr = `${pad(start.getMonth() + 1)}-${pad(start.getDate())}`
  const startHm = `${pad(start.getHours())}:${pad(start.getMinutes())}`
  if (ongoing) return `${dayStr} ${startHm} - 进行中`
  const endHm = `${pad(end.getHours())}:${pad(end.getMinutes())}`
  return startHm === endHm ? `${dayStr} ${startHm}` : `${dayStr} ${startHm} - ${endHm}`
}

export function countEmployeesByStatus(rows: OverviewEmployeeRow[]): Record<EmpStatusFilter, number> {
  let online = 0
  let active = 0
  let inactive = 0
  for (const row of rows) {
    if (row.online) online += 1
    if (row.pv > 0 || row.actions > 0) active += 1
    else inactive += 1
  }
  return { all: rows.length, online, active, inactive }
}

function compareTimestamp(a: string | null, b: string | null): number {
  const ta = a ? Date.parse(a) : 0
  const tb = b ? Date.parse(b) : 0
  return (Number.isNaN(ta) ? 0 : ta) - (Number.isNaN(tb) ? 0 : tb)
}

export function filterAndSortEmployees(
  rows: OverviewEmployeeRow[],
  status: EmpStatusFilter,
  keyword: string,
  sortKey: EmpSortKey,
  sortDir: SortDir,
): OverviewEmployeeRow[] {
  const q = keyword.trim().toLowerCase()
  const filtered = rows.filter((row) => {
    if (status === 'online' && !row.online) return false
    if (status === 'active' && row.pv === 0 && row.actions === 0) return false
    if (status === 'inactive' && (row.pv > 0 || row.actions > 0)) return false
    if (!q) return true
    const hay = `${row.display_name} ${row.username} ${row.roles.join(' ')}`.toLowerCase()
    return hay.includes(q)
  })

  const factor = sortDir === 'asc' ? 1 : -1
  return [...filtered].sort((a, b) => {
    const diff = sortKey === 'last_active_at'
      ? compareTimestamp(a.last_active_at, b.last_active_at)
      : a[sortKey] - b[sortKey]
    if (diff !== 0) return diff * factor
    return b.duration_seconds - a.duration_seconds || a.display_name.localeCompare(b.display_name, 'zh-CN')
  })
}
