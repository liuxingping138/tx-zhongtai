import { ref } from 'vue'

import { listDepartmentOptions, type DepartmentOption } from '@/api/departments'

/**
 * 用户管理里选部门、按部门筛选共用的部门清单。挂在用户管理权限下，只有用户管理权限的人也能拿到。
 * 失败时清单为空：页面照常可用，只是选不了部门。
 */
export function useDepartmentOptions() {
  const departments = ref<DepartmentOption[]>([])
  const loaded = ref(false)

  async function loadDepartments(): Promise<void> {
    try {
      departments.value = (await listDepartmentOptions()).items
    } catch {
      departments.value = []
    } finally {
      loaded.value = true
    }
  }

  return { departments, loaded, loadDepartments }
}
