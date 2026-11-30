import type { AxiosResponse } from 'axios'

import { http, request } from './http'

export type OverviewPreset = 'today' | '7d' | '30d' | 'month' | 'custom'
export type OverviewModuleKey = 'all' | 'thinktank' | 'policy' | 'tender' | 'ai' | 'codebook' | 'system'

export interface PageVisitPayload {
  visit_key: string
  page_path: string
  page_title: string
  module_key?: string
  duration_seconds: number
}

export interface OverviewQuery {
  preset?: OverviewPreset
  date_from?: string
  date_to?: string
  module_key?: OverviewModuleKey
  hide_admin?: boolean
}

export interface OverviewWindowInfo {
  preset: OverviewPreset
  date_from: string
  date_to: string
  days: number
  granularity: 'hour' | 'day'
}

export interface OverviewKpis {
  online_users: number
  active_sessions: number
  uv: number
  total_accounts: number
  active_rate: number
  uv_delta: number
  pv: number
  pv_delta_pct: number | null
  duration_seconds: number
  avg_daily_duration_seconds: number
  duration_delta_pct: number | null
  action_count: number
  action_delta_pct: number | null
}

export interface OverviewTrendPoint {
  label: string
  uv: number
  pv: number
  duration_seconds: number
  actions: number
}

export interface OverviewPageStat {
  path: string
  title: string
  uv: number
  pv: number
  duration_seconds: number
  avg_duration_seconds: number
}

export interface OverviewModuleStat {
  key: string
  name: string
  uv: number
  pv: number
  duration_seconds: number
  actions: number
  pages: OverviewPageStat[]
}

export interface EmployeeTopPlace {
  module_key: string
  module_name: string
  page_path: string
  page_title: string
  duration_seconds: number
  pv: number
  pct: number
}

export interface OverviewEmployeeRow {
  user_id: string
  username: string
  display_name: string
  roles: string[]
  is_admin: boolean
  online: boolean
  current_module: string | null
  current_module_name: string | null
  current_page_title: string | null
  live_stay_seconds: number
  active_days: number
  max_days: number
  duration_seconds: number
  pv: number
  actions: number
  top_places: EmployeeTopPlace[]
  last_active_at: string | null
}

export interface PlatformOverviewResponse {
  window: OverviewWindowInfo
  kpis: OverviewKpis
  trend: OverviewTrendPoint[]
  modules: OverviewModuleStat[]
  employees: OverviewEmployeeRow[]
}

export interface OnlineUserItem {
  user_id: string
  username: string
  display_name: string
  roles: string[]
  module_key: string
  module_name: string
  page_path: string
  page_title: string
  stay_seconds: number
  last_active_at: string
}

export interface OnlineUsersResponse {
  total: number
  items: OnlineUserItem[]
}

export interface FootprintTimelineItem {
  started_at: string
  ended_at: string
  ongoing: boolean
  duration_seconds: number
  module_key: string
  module_name: string
  page_path: string
  page_title: string
  action_count: number
  description: string
}

export interface EmployeeFootprintResponse {
  window: { preset: OverviewPreset; date_from: string; date_to: string; days: number }
  user: {
    user_id: string
    username: string
    display_name: string
    roles: string[]
    online: boolean
    current_module_name: string | null
    current_page_title: string | null
    live_stay_seconds: number
  }
  summary: {
    duration_seconds: number
    pv: number
    actions: number
    active_days: number
    max_days: number
  }
  page_breakdown: EmployeeTopPlace[]
  timeline: FootprintTimelineItem[]
}

export function reportPageVisit(payload: PageVisitPayload): Promise<{ recorded: boolean }> {
  return request(http.post('/audit/visits', payload))
}

export function getPlatformOverview(query: OverviewQuery = {}): Promise<PlatformOverviewResponse> {
  return request(http.get('/audit/overview', { params: query }))
}

export function getOnlineUsers(
  query: Pick<OverviewQuery, 'module_key' | 'hide_admin'> = {},
): Promise<OnlineUsersResponse> {
  return request(http.get('/audit/overview/online', { params: query }))
}

export function getEmployeeFootprint(
  userId: string,
  query: Omit<OverviewQuery, 'hide_admin'> = {},
): Promise<EmployeeFootprintResponse> {
  return request(http.get(`/audit/overview/users/${encodeURIComponent(userId)}`, { params: query }))
}

export function exportPlatformOverview(query: OverviewQuery = {}): Promise<AxiosResponse<Blob>> {
  return http.get('/audit/overview/export', { params: query, responseType: 'blob' })
}
