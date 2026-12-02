import type { DepartmentOption } from './departments'
import { http, request } from './http'
import type { AuditEventItem, FilterParam, Page } from './types'

export function listAuditEvents(params: {
  page?: number
  page_size?: number
  occurred_from?: string
  occurred_to?: string
  actor_id?: string
  actor_name?: FilterParam
  module_root?: FilterParam
  module_code?: FilterParam
  business_line?: FilterParam
  action_code?: FilterParam
  outcome?: FilterParam
  /** 操作人所在部门 id（选上级连下级），或 none 表示没分配部门的人。 */
  actor_department?: FilterParam
}): Promise<Page<AuditEventItem>> {
  return request(http.get('/audit/events', { params }))
}

/** 按部门筛选的下拉：部门树由审计服务从身份服务现取，看操作日志的人不必有用户管理权限。 */
export function listAuditDepartmentOptions(): Promise<{ items: DepartmentOption[] }> {
  return request(http.get('/audit/events/department-options'))
}

export function getAuditEvent(eventId: string): Promise<AuditEventItem> {
  return request(http.get(`/audit/events/${eventId}`))
}
