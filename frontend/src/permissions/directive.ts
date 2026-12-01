import type { App, DirectiveBinding } from 'vue'

import { useAuthStore } from '@/stores/auth'
import { levelSatisfies, type GrantLevel } from './levels'

function apply(el: HTMLElement, binding: DirectiveBinding<string>) {
  const auth = useAuthStore()
  const raw = binding.value || ''
  const [resource, level] = raw.split(':')
  // 写成 `:FULL` 的沿用旧含义「能做写操作」：按管理能力判断，只管理不导出的 MANAGE 也显示。
  const required: GrantLevel = level === 'FULL' ? 'MANAGE' : (level as GrantLevel) || 'READ'
  const allowed = levelSatisfies(auth.resourceLevel(resource ?? ''), required)
  el.style.display = allowed ? '' : 'none'
}

export function registerPermissionDirective(app: App): void {
  app.directive('perm', {
    mounted: apply,
    updated: apply,
  })
}
