import { http, request } from './http'

/** 部门（系统管理 → 部门管理）：公司组织架构。只表示人在哪，不参与权限判定。 */
export interface DepartmentItem {
  id: string
  parent_id: string | null
  name: string
  /** 「研究中心 / 行业研究部」这样的完整路径 */
  path: string
  sort_order: number
  status: 'active' | 'disabled'
  /** 部门负责人；没设是 null（账号删除时自动清空）。 */
  leader: DepartmentLeader | null
  /** 直属的人数（不含下级部门） */
  user_count: number
  version: number
  created_at: string
  updated_at: string
}

/** 用户管理里选部门、按部门筛选用的精简项。停用的也给，页面置灰。 */
export interface DepartmentOption {
  id: string
  parent_id: string | null
  name: string
  path: string
  status: 'active' | 'disabled'
}

export interface DepartmentLeader {
  id: string
  username: string
  display_name: string
  status: 'active' | 'disabled'
}

export interface DepartmentPayload {
  name: string
  parent_id: string | null
  sort_order: number
  status: 'active' | 'disabled'
  /** 不填为没有负责人 */
  leader_id: string | null
}

/** 部门筛选里的特殊值：没有分配部门的账号。 */
export const NO_DEPARTMENT = 'none'

export function listDepartments(): Promise<{ items: DepartmentItem[] }> {
  return request(http.get('/system/departments'))
}

export function createDepartment(payload: DepartmentPayload): Promise<DepartmentItem> {
  return request(http.post('/system/departments', payload))
}

export function updateDepartment(id: string, payload: DepartmentPayload & { version: number }): Promise<DepartmentItem> {
  return request(http.put(`/system/departments/${id}`, payload))
}

export function deleteDepartment(id: string): Promise<{ id: string }> {
  return request(http.delete(`/system/departments/${id}`))
}

/** 选负责人：按姓名或账号搜启用的账号。 */
export function searchDepartmentLeaders(keyword: string): Promise<{ items: DepartmentLeader[] }> {
  return request(http.get('/system/departments/leader-options', { params: { keyword } }))
}

/** 挂在用户管理权限下：只有用户管理权限的人也能选部门。 */
export function listDepartmentOptions(): Promise<{ items: DepartmentOption[] }> {
  return request(http.get('/system/users/department-options'))
}
