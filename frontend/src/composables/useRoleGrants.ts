import { computed, ref, type Ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'

import { errorMessage, isStaleConflict, markShown } from '@/api/errors'
import { getRole, listResourceTree, listRoleGrants, replaceRoleGrants } from '@/api/system'
import type { ResourceNode, RoleItem } from '@/api/types'
import {
  capabilityModules,
  grantChangeLine,
  isThinktankDownloadCode,
  moduleGroups,
  moduleNames,
} from '@/permissions/catalog'
import { findBlockingDependencyHints } from '@/permissions/dependencies'
import { grantDiff, grantsFromTree, type GrantLevel } from '@/permissions/levels'
import {
  collapseScopeDiffs,
  findIncompleteThinktankLibraries,
  isThinktankScopeCode,
  syncThinktankScopesWithMenu,
  thinktankLibraries,
  thinktankScopeNames,
} from '@/permissions/thinktankScopes'

type Grants = Record<string, GrantLevel>

interface RoleGrantsOptions {
  roleId: () => string
  /** 能看授权才去取资源树和授权；否则只加载角色本身（成员页签仍可用）。 */
  canSeeGrants: () => boolean
  /** 当前不允许改（没有权限分配、超级管理员角色、加载或保存中）。 */
  readonly: () => boolean
  /** 刚新建或复制的角色，保存后的提示会引导去「成员」页签。 */
  justCreated: () => string
  /** 保存成功后通知左侧角色列表刷新。 */
  saved: () => void
  /** 资料库等智库子库数据范围为空时，引导管理员跳转至数据权限页签。 */
  openScope?: (libCode: string) => void
  /** 跨模块强依赖未配置时，引导管理员跳转并高亮关联模块行。 */
  jumpModule?: (groupCode: string, moduleCode: string) => void
}

/** 已发布的资源节点在授权表里的当前档位；没有记录按无权限。 */
export function collectGrants(nodes: ResourceNode[], grants: Grants, out: Grants = {}): Grants {
  for (const node of nodes) {
    if (node.node_type === 'resource' && node.published) out[node.code] = grants[node.code] ?? 'NONE'
    if (node.children?.length) collectGrants(node.children, grants, out)
  }
  return out
}

/**
 * 角色的授权草稿：加载、与已保存值比较、保存前逐项确认、版本冲突时重新加载。
 * 页面只管渲染和路由拦截。
 */
export function useRoleGrants(options: RoleGrantsOptions) {
  const role = ref<RoleItem | null>(null) as Ref<RoleItem | null>
  const tree = ref<ResourceNode[]>([])
  const selected = ref<Grants>({})
  const original = ref<Grants>({})
  const loading = ref(false)
  const saving = ref(false)
  const loadError = ref('')

  const groups = computed(() => moduleGroups(tree.value))
  const capabilities = computed(() => capabilityModules(tree.value))
  const thinktankLibs = computed(() => thinktankLibraries(tree.value))
  const names = computed(() => ({
    ...moduleNames(groups.value),
    ...thinktankScopeNames(thinktankLibs.value),
    ...Object.fromEntries(capabilities.value.map(module => [module.code, `分配角色 / ${module.name}`])),
  }))
  const changes = computed(() =>
    collapseScopeDiffs(
      thinktankLibs.value,
      grantDiff(grantsFromTree(tree.value, original.value), grantsFromTree(tree.value, selected.value)),
    ),
  )
  const openedCount = computed(() => {
    if (!options.canSeeGrants()) {
      const counts = role.value?.grant_counts
      // 后端按档位分开数：管理档（MANAGE）原来没加进来，只开了管理的模块不算数
      return counts ? counts.read + counts.export + (counts.manage ?? 0) + counts.full : 0
    }
    return Object.entries(selected.value).filter(
      ([code, level]) => level !== 'NONE' && !isThinktankScopeCode(code) && !isThinktankDownloadCode(code),
    ).length
  })

  function updateSelected(next: Grants): void {
    selected.value = syncThinktankScopesWithMenu(thinktankLibs.value, selected.value, next)
  }

  function replaceSelected(next: Grants): void {
    selected.value = next
  }

  // 快速切换角色时先发的请求可能后回来：只认最后一次，不然左边高亮的是 B，右边显示、保存的却是 A。
  let sequence = 0

  /** 角色、资源树（已取过就不再取）、已有授权；看不了授权时只取角色。 */
  function fetchRole(id: string) {
    const see = options.canSeeGrants()
    return Promise.all([
      getRole(id),
      see ? (tree.value.length ? { tree: tree.value } : listResourceTree()) : { tree: [] as ResourceNode[] },
      see ? listRoleGrants(id) : null,
    ])
  }

  async function load(): Promise<void> {
    const current = ++sequence
    loading.value = true
    loadError.value = ''
    try {
      const [detail, resources, grants] = await fetchRole(options.roleId())
      if (current !== sequence) return
      tree.value = resources.tree
      role.value = detail
      const saved: Grants = {}
      for (const grant of grants?.grants ?? []) saved[grant.resource_code] = grant.level
      const next = collectGrants(tree.value, saved)
      selected.value = next
      original.value = { ...next }
    } catch (error) {
      if (current === sequence) loadError.value = errorMessage(error, '暂时无法加载这个角色，请稍后重试。')
    } finally {
      if (current === sequence) loading.value = false
    }
  }

  /** 只刷新成员数、版本号这类统计，失败不打扰。 */
  async function refreshRole(): Promise<void> {
    const id = options.roleId()
    try {
      const detail = await getRole(id)
      if (id === options.roleId()) role.value = detail
    } catch {
      /* 仅刷新统计数字 */
    }
  }

  async function confirmDiscard(message: string): Promise<boolean> {
    if (!changes.value.length) return true
    return ElMessageBox.confirm(message, '放弃未保存的权限修改？', {
      type: 'warning',
      confirmButtonText: '放弃修改',
      cancelButtonText: '继续编辑',
    }).then(() => true, () => false)
  }

  function reset(): void {
    selected.value = { ...original.value }
  }

  async function guardIncompleteScopes(): Promise<boolean> {
    const incomplete = findIncompleteThinktankLibraries(thinktankLibs.value, selected.value)
    if (!incomplete.length) return true
    const first = incomplete[0]!
    const namesText = incomplete.map(lib => `「${lib.name}」`).join('、')
    try {
      await ElMessageBox.confirm(
        `已开通${namesText}，但文件类型或行业类型尚未勾选任何项。保存后用户进入该库将看不到任何文件，建议先配置数据范围。`,
        '尚未选定智库数据范围',
        {
          type: 'warning',
          confirmButtonText: '去配置范围',
          cancelButtonText: '仍然保存',
          distinguishCancelAndClose: true,
        },
      )
      options.openScope?.(first.code)
      return false
    } catch (action) {
      return action === 'cancel'
    }
  }

  async function guardMissingDependencies(): Promise<boolean> {
    const missing = findBlockingDependencyHints(selected.value)
    if (!missing.length) return true
    const first = missing[0]!
    try {
      await ElMessageBox.confirm(
        '已开通 AI「提示词模板」或「批量任务」，但尚未勾选任何模板类型（政策 / 客户 / 招投标）。保存后用户进入页面将看不到任何模板与任务，建议先勾选至少一种模板类型。',
        '尚未选定 AI 模板类型',
        {
          type: 'warning',
          confirmButtonText: '去勾选模板类型',
          cancelButtonText: '仍然保存',
          distinguishCancelAndClose: true,
        },
      )
      options.jumpModule?.(first.targetGroupCode, first.targetCode)
      return false
    } catch (action) {
      return action === 'cancel'
    }
  }

  function impactNoticeLine(current: RoleItem): string {
    const count = current.member_count ?? 0
    if (current.status !== 'active') {
      return `提示：角色当前已停用，本次保存暂不生效；重新启用后将影响 ${count} 位成员。`
    }
    if (count > 0) return `提示：保存后将立即影响 ${count} 位成员的线上权限。`
    return '提示：当前角色还没有分配给任何成员。'
  }

  function buildSaveSummary(current: RoleItem): string {
    const lines = changes.value.map(
      item => grantChangeLine(item.label ?? names.value[item.code] ?? item.code, item.code, item.from, item.to),
    )
    return [impactNoticeLine(current), '', ...lines].join('\n')
  }

  async function confirmSave(current: RoleItem): Promise<boolean> {
    return ElMessageBox.confirm(
      buildSaveSummary(current),
      `保存「${current.name}」的 ${changes.value.length} 项权限修改？`,
      {
        type: 'warning',
        confirmButtonText: '保存',
        cancelButtonText: '再看看',
        customClass: 'confirm-lines',
      },
    ).then(() => true, () => false)
  }

  async function handleSaveError(error: unknown): Promise<void> {
    if (isStaleConflict(error)) {
      markShown(error)
      await ElMessageBox.alert('这个角色的权限刚被其他人修改过，将为你加载最新内容，请重新调整后再保存。', '权限已被修改')
      await load()
    } else {
      ElMessage.error(errorMessage(error, '保存失败'))
    }
  }

  async function save(): Promise<void> {
    const current = role.value
    if (saving.value || !current || !changes.value.length || options.readonly()) return
    if (!await guardIncompleteScopes() || !await guardMissingDependencies()) return
    saving.value = true
    if (!await confirmSave(current)) {
      saving.value = false
      return
    }
    try {
      const result = await replaceRoleGrants(current.id, {
        version: current.version,
        grants: grantsFromTree(tree.value, selected.value),
      })
      role.value = { ...current, ...result.role }
      original.value = { ...selected.value }
      options.saved()
      ElMessage.success(
        options.justCreated() ? '权限已保存。下一步：到「成员」把角色分给同事' : '权限已保存，成员下次操作时即生效',
      )
      void refreshRole()
    } catch (error) {
      await handleSaveError(error)
    } finally {
      saving.value = false
    }
  }

  return {
    role, tree, selected, original, loading, saving, loadError,
    groups, capabilities, thinktankLibs, names, changes, openedCount,
    updateSelected, replaceSelected, load, refreshRole, confirmDiscard, reset, save,
  }
}
