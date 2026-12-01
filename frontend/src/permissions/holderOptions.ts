import type { ResourceNode } from '@/api/types'
import {
  capabilityModules,
  isThinktankDownloadCode,
  moduleGroups,
  type ModuleEntry,
} from './catalog'
import type { GrantLevel } from './levels'
import { thinktankLibraries } from './thinktankScopes'

export type ActiveGrantLevel = Exclude<GrantLevel, 'NONE'>

export interface HolderLevelFilterOption {
  value: ActiveGrantLevel
  label: string
}

export interface HolderResourceOption {
  code: string
  label: string
  group: string
  filterLevels: HolderLevelFilterOption[]
}

export interface HolderResourceGroup {
  label: string
  options: HolderResourceOption[]
}

const DEFAULT_PREFERRED_CODE = 'thinktank.knowledge'

function filterLevelsForModule(module: ModuleEntry): HolderLevelFilterOption[] {
  const out: HolderLevelFilterOption[] = [{ value: 'READ', label: '任意可用' }]
  if (module.levels.includes('EXPORT')) out.push({ value: 'EXPORT', label: '可导出' })
  if (module.levels.includes('MANAGE')) out.push({ value: 'MANAGE', label: '可管理' })
  if (module.levels.includes('FULL')) out.push({ value: 'FULL', label: '导出+管理' })
  return out
}

/** 从资源树生成「按权限查人」下拉分组：菜单模块 + 智库下载原文件 + 特殊能力 + 智库数据范围。 */
export function buildHolderResourceGroups(tree: ResourceNode[]): HolderResourceGroup[] {
  const groups: HolderResourceGroup[] = []

  for (const group of moduleGroups(tree)) {
    const options: HolderResourceOption[] = []
    for (const mod of group.modules) {
      options.push({
        code: mod.code,
        label: mod.name,
        group: group.name,
        filterLevels: filterLevelsForModule(mod),
      })
      if (mod.downloadCode) {
        options.push({
          code: mod.downloadCode,
          label: `${mod.name} · 下载原文件`,
          group: group.name,
          filterLevels: [{ value: 'READ', label: '可下载原文件' }],
        })
      }
    }
    if (options.length) groups.push({ label: group.name, options })
  }

  const caps = capabilityModules(tree)
  if (caps.length) {
    groups.push({
      label: '特殊能力',
      options: caps.map(cap => ({
        code: cap.code,
        label: cap.name,
        group: '特殊能力',
        filterLevels: filterLevelsForModule(cap),
      })),
    })
  }

  for (const lib of thinktankLibraries(tree)) {
    for (const dim of lib.dimensions) {
      if (!dim.modules.length) continue
      const groupLabel = `智库数据范围 · ${lib.name} · ${dim.name}`
      groups.push({
        label: groupLabel,
        options: dim.modules.map(item => ({
          code: item.code,
          label: `${lib.name} · ${item.name}`,
          group: groupLabel,
          filterLevels: filterLevelsForModule(item),
        })),
      })
    }
  }

  return groups
}

/** 首次打开默认选中的资源（优先智库资料库，其次首项）。 */
export function defaultHolderOption(groups: HolderResourceGroup[]): HolderResourceOption | null {
  let first: HolderResourceOption | null = null
  for (const group of groups) {
    for (const opt of group.options) {
      if (!first) first = opt
      if (opt.code === DEFAULT_PREFERRED_CODE) return opt
    }
  }
  return first
}

export function holderLevelTagType(code: string, level: GrantLevel): 'info' | 'success' | 'warning' | 'primary' {
  if (level === 'NONE') return 'info'
  if (isThinktankDownloadCode(code)) return 'success'
  if (level === 'EXPORT') return 'success'
  if (level === 'MANAGE') return 'warning'
  return 'primary'
}

export function formatHolderFilename(resourceName: string): string {
  const safe = resourceName.replace(/[\\/:*?"<>|\s]+/g, '_').replace(/^_+|_+$/g, '') || '权限'
  return `权限人员清单_${safe}.xlsx`
}
