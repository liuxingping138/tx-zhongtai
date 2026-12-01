import type { ResourceNode } from '@/api/types'
import { CAP_EXPORT, CAP_MANAGE, CAP_READ, levelBits, levelFromBits, type GrantLevel } from './levels'

/** 授权档位的界面名称，与后端 NONE / READ / EXPORT / MANAGE / FULL 一一对应。导出和管理互不包含。 */
export const LEVEL_TEXT: Record<GrantLevel, string> = {
  NONE: '无权限',
  READ: '仅查看',
  EXPORT: '查看和导出',
  MANAGE: '查看和管理',
  FULL: '全部权限',
}

/**
 * 动作的中文说明，按这个顺序展示（先增后改、先导入后清空）。只列「管理」档的写操作，
 * 查看和导出已经由列名说明。
 */
const WRITE_ACTIONS: [code: string, text: string][] = [
  ['execute', '立即执行任务'],
  ['create', '新增'],
  ['update', '编辑'],
  ['delete', '删除'],
  ['ask', '试发提问'],
  ['run', '运行批量任务'],
  ['stop', '停止任务'],
  ['publish', '上线、下线模板'],
  ['import', '导入 Excel'],
  ['upload_tags', '上传标签'],
  ['sync', '立即同步'],
  ['decide', '采纳、合并、驳回新增场景'],
  ['reset_password', '重置密码'],
  ['revoke_sessions', '强制下线、按设备下线'],
  ['grant', '给用户分配角色、配置角色权限'],
  // 后端另有规定：清空只有超级管理员能执行，给普通角色「管理」并不包含它。
  ['purge', '清空全表（仅超级管理员）'],
]
const WRITE_ORDER = new Map(WRITE_ACTIONS.map(([code], index) => [code, index]))
const WRITE_LABEL = new Map(WRITE_ACTIONS)
/** 同一个动作码在个别模块里说法不同。 */
const WRITE_LABEL_BY_RESOURCE: Record<string, Record<string, string>> = {
  'system.users': { delete: '删除账号', update: '编辑、解锁被锁账号' },
  'policy.ai_tagging': { update: '改打标任务设置和每日费用上限、启用或改执行时间', execute: '立即执行打标' },
  'policy.scenario_candidates': { decide: '采纳、合并、驳回新增场景（采纳、合并还要行业场景码表可管理）' },
  'thinktank.knowledge': { create: '上传文件' },
  'thinktank.reports': { create: '上传文件' },
  'thinktank.proposals': { create: '上传文件' },
}

/** 只能授予超级管理员角色的资源：用它能给别人（包括自己）加权限，后端也拒绝授给其他角色。 */
export const SUPERADMIN_ONLY = new Set(['system.permissions'])
export const SUPERADMIN_ROLE_CODE = 'superadmin'

/** 智库各子库独立「下载原文件」权限资源编码，独立于菜单档位中的「导出 Excel」。 */
export const THINKTANK_DOWNLOAD_CODES = new Set([
  'thinktank.knowledge.download',
  'thinktank.reports.download',
  'thinktank.proposals.download',
])

export function isThinktankDownloadCode(code: string): boolean {
  return THINKTANK_DOWNLOAD_CODES.has(code)
}

const CAP_NAMES: [cap: number, name: string][] = [
  [CAP_READ, '查看'],
  [CAP_EXPORT, '导出'],
  [CAP_MANAGE, '管理'],
]

/**
 * 两个档位之间具体加了、去了哪几项能力，例如「全部权限 → 查看和管理」是「−导出」。
 * 导出和管理互不包含后，单看两个档位名不容易看出少了什么。下载原文件只有开关，不写。
 */
export function capabilityChangeText(code: string, from: GrantLevel, to: GrantLevel): string {
  if (isThinktankDownloadCode(code)) return ''
  const before = levelBits(from)
  const after = levelBits(to)
  const parts: string[] = []
  for (const [cap, name] of CAP_NAMES) {
    if (!(before & cap) && after & cap) parts.push(`+${name}`)
    if (before & cap && !(after & cap)) parts.push(`−${name}`)
  }
  return parts.join(' ')
}

/** 展示某一资源的档位文案：独立下载权显示「不可下载 / 可下载」，其余模块显示档位文案。 */
export function formatGrantLevel(code: string, level: GrantLevel): string {
  if (isThinktankDownloadCode(code)) return level === 'NONE' ? '不可下载' : '可下载'
  return LEVEL_TEXT[level]
}

/** 保存确认里的一行：「名称：仅查看 → 查看和管理（+管理）」。 */
export function grantChangeLine(name: string, code: string, from: GrantLevel, to: GrantLevel): string {
  const caps = capabilityChangeText(code, from, to)
  return `${name}：${formatGrantLevel(code, from)} → ${formatGrantLevel(code, to)}${caps ? `（${caps}）` : ''}`
}

export interface ModuleEntry {
  code: string
  name: string
  /**
   * 这个模块可选的档位，由它实际有哪些动作决定：没有导出就没有「导出」档，没有写操作就没有「管理」档，
   * 两样都有才有 FULL，免得管理员以为多给了权限。
   */
  levels: GrantLevel[]
  /** 「管理」档包含的写操作。 */
  writes: string[]
  /** 独立「下载原文件」子资源编码（目前智库资料库、报告库、方案库拥有此独立列）。 */
  downloadCode?: string
}

export interface ModuleGroup {
  code: string
  name: string
  modules: ModuleEntry[]
}

/** 写操作所需档位：新清单是 MANAGE，旧清单（迁移前）是 FULL，两种都认。 */
export function isWriteRequirement(requiredLevel: string): boolean {
  return requiredLevel === 'MANAGE' || requiredLevel === 'FULL'
}

/** 按模块有哪些动作得出可选档位：查看总有，导出、管理各看有没有对应动作，两样都有才有 FULL。 */
export function levelsFor(hasExport: boolean, hasWrites: boolean): GrantLevel[] {
  const levels: GrantLevel[] = ['NONE', 'READ']
  if (hasExport) levels.push('EXPORT')
  if (hasWrites) levels.push('MANAGE')
  if (hasExport && hasWrites) levels.push('FULL')
  return levels
}

function toEntry(node: ResourceNode): ModuleEntry {
  const actions = node.actions ?? []
  const hasExport = actions.some(action => action.required_level === 'EXPORT')
  const writes = actions
    .filter(action => isWriteRequirement(action.required_level))
    .sort((a, b) => (WRITE_ORDER.get(a.action_code) ?? 99) - (WRITE_ORDER.get(b.action_code) ?? 99))
    .map(action => WRITE_LABEL_BY_RESOURCE[node.code]?.[action.action_code] ?? WRITE_LABEL.get(action.action_code) ?? action.action_code)
  const levels = levelsFor(hasExport, writes.length > 0)
  const downloadChild = (node.children ?? []).find(
    child => child.node_type === 'resource' && child.published && isThinktankDownloadCode(child.code),
  )
  return {
    code: node.code,
    name: node.name,
    levels,
    writes: [...new Set(writes)],
    ...(downloadChild ? { downloadCode: downloadChild.code } : {}),
  }
}

function grantableModules(node: ResourceNode): ModuleEntry[] {
  return (node.children ?? [])
    .filter(child => child.node_type === 'resource' && child.published && !SUPERADMIN_ONLY.has(child.code))
    .map(toEntry)
}

/** 目录下的子目录各成一组，名称写成「父目录 · 子目录」；没有可授权模块的子目录不出现。 */
function subDirectoryGroups(node: ResourceNode): ModuleGroup[] {
  return (node.children ?? [])
    .filter(sub => sub.node_type === 'directory' && sub.published)
    .map(sub => ({ code: sub.code, name: `${node.name} · ${sub.name}`, modules: grantableModules(sub) }))
    .filter(group => group.modules.length > 0)
}

/**
 * 把资源树整理成页面上的分组。只保留已发布模块：未开发的客户、招投标不出现在授权页，
 * 避免管理员以为勾了就能用。目录下再分子目录的（码表管理 → 数据字典 / 智库码表）每个子目录自成一组，
 * 名称写成「码表管理 · 数据字典」，各自能快捷定位、整组勾选。
 */
export function moduleGroups(tree: ResourceNode[]): ModuleGroup[] {
  const groups: ModuleGroup[] = []
  const loose: ModuleEntry[] = []
  for (const node of tree) {
    if (node.node_type === 'resource') {
      if (node.published && !SUPERADMIN_ONLY.has(node.code)) loose.push(toEntry(node))
      continue
    }
    const modules = grantableModules(node)
    if (modules.length) groups.push({ code: node.code, name: node.name, modules })
    groups.push(...subDirectoryGroups(node))
  }
  if (loose.length) groups.push({ code: '_other', name: '其他', modules: loose })
  return groups
}

/** 不在菜单里的能力。目前只有「分配角色」，单独展示，避免看成一个还能打开的旧页面。 */
export function capabilityModules(tree: ResourceNode[]): ModuleEntry[] {
  const found: ModuleEntry[] = []
  const walk = (nodes: ResourceNode[]) => {
    for (const node of nodes) {
      if (node.node_type === 'resource' && node.published && SUPERADMIN_ONLY.has(node.code)) {
        found.push({ ...toEntry(node), name: '分配角色' })
      }
      if (node.children?.length) walk(node.children)
    }
  }
  walk(tree)
  return found
}

/** 模块是否提供某一列（没有的列显示「—」）。 */
export function supports(entry: ModuleEntry, level: GrantLevel): boolean {
  return entry.levels.includes(level)
}

/** 当前档位下这一列（查看 / 导出 / 管理）是否勾选：按能力位判断，导出和管理互不包含。 */
export function isChecked(current: GrantLevel, column: GrantLevel): boolean {
  const need = levelBits(column)
  return need > 0 && (levelBits(current) & need) === need
}

/**
 * 把能力位收成这个模块能存的档位：去掉模块没有的能力；没有导出动作的模块勾了管理就存 FULL，
 * 和库里原有的 FULL 一致，不会凭空多出一条「FULL → MANAGE」的修改。
 */
export function normalizeForModule(entry: ModuleEntry, bits: number): GrantLevel {
  const out = supportedBits(entry, bits)
  const exportless = entry.levels.includes('MANAGE') && !entry.levels.includes('EXPORT')
  return levelFromBits(exportless && out & CAP_MANAGE ? out | CAP_EXPORT : out)
}

/** 去掉这个模块没有的能力（没有导出动作就没有导出位，没有写操作就没有管理位）。 */
function supportedBits(entry: ModuleEntry, bits: number): number {
  let out = bits
  if (!entry.levels.includes('EXPORT')) out &= ~CAP_EXPORT
  if (!entry.levels.includes('MANAGE')) out &= ~CAP_MANAGE
  return out
}

/**
 * 勾选或取消某一列后的新档位。导出和管理各自独立开关，互不连带：
 * 查看：勾上只给查看，取消清空整行；导出 / 管理：只开关这一项，空着时勾任意一项自动补上查看。
 */
export function toggleColumn(entry: ModuleEntry, current: GrantLevel, column: GrantLevel): GrantLevel {
  const bits = levelBits(current)
  if (column === 'READ') return bits & CAP_READ ? 'NONE' : normalizeForModule(entry, bits | CAP_READ)
  const cap = levelBits(column) & ~CAP_READ
  if (!cap) return current
  return normalizeForModule(entry, bits & cap ? bits & ~cap : bits | cap | CAP_READ)
}

/** 行上的状态徽章：按模块实际有的能力显示（没有导出的模块存 FULL 也只显示「可管理」）。 */
export function effectiveModuleLevel(entry: ModuleEntry, level: GrantLevel): GrantLevel {
  return levelFromBits(supportedBits(entry, levelBits(level)))
}

/**
 * 不单设权限、跟着某个模块走的菜单：给了这个模块的权限，这几个菜单也一起看得到。
 * 写在权限说明里，免得管理员以为新菜单没人管。和后端 catalog.MENU_SPECS 的 resource_code 一致。
 */
const EXTRA_MENUS: Record<string, string[]> = {
  'system.users': ['在线用户'],
  'system.audit': ['登录日志'],
}

export interface ResourceKindTag {
  label: string
  kind: 'scope' | 'toggle'
  title: string
}

const NON_MENU_TAGS: Record<string, ResourceKindTag> = {
  'ai.category.policy': {
    label: '数据范围',
    kind: 'scope',
    title: '不是左侧菜单；控制能查看或编辑「政策类」提示词模板与批量任务',
  },
  'ai.category.customer': {
    label: '数据范围',
    kind: 'scope',
    title: '不是左侧菜单；控制能查看或编辑「客户类」提示词模板与批量任务',
  },
  'ai.category.tender': {
    label: '数据范围',
    kind: 'scope',
    title: '不是左侧菜单；控制能查看或编辑「招投标类」提示词模板与批量任务',
  },
  'ai.releases': {
    label: '功能开关',
    kind: 'toggle',
    title: '不是左侧菜单；控制提示词模板页的「上线 / 下线」按钮',
  },
  'policy.ai_tagging': {
    label: '功能开关',
    kind: 'toggle',
    title: '不是左侧菜单；控制政策 AI 打标配置、立即执行与「重新打标」按钮',
  },
}

/** 标识非菜单资源（数据范围 / 功能开关），避免管理员误以为勾选后会多出左侧菜单。 */
export function resourceKindTag(code: string): ResourceKindTag | null {
  return NON_MENU_TAGS[code] ?? null
}

/** 这一行右侧的说明：「管理」具体包含什么，以及连带看得到哪些菜单。 */
export function writesHint(entry: ModuleEntry): string {
  const base = entry.writes.length ? `管理包含：${entry.writes.join('、')}` : '只读模块，没有新增或修改操作'
  const extra = EXTRA_MENUS[entry.code]
  return extra ? `${base}。同时可见「${extra.join('」「')}」菜单` : base
}

/** 一句话说明某个档位能做什么，用于用户的实际权限等只读展示。 */
export function levelHint(entry: ModuleEntry, level: GrantLevel): string {
  const bits = levelBits(level)
  if (!(bits & CAP_READ)) return '看不到这个模块'
  const exportable = Boolean(bits & CAP_EXPORT) && entry.levels.includes('EXPORT')
  const base = exportable ? '可查看、导出 Excel' : '可查看'
  return bits & CAP_MANAGE && entry.writes.length ? `${base}，还可${entry.writes.join('、')}` : base
}

/** 该模块对这个角色是否锁定（不能授予），返回锁定原因。 */
export function lockReason(code: string, roleCode: string | undefined): string {
  if (SUPERADMIN_ONLY.has(code) && roleCode !== SUPERADMIN_ROLE_CODE) {
    return '只能属于超级管理员：拥有它就能给任何人（包括自己）加权限'
  }
  return ''
}

/** 模块编码到中文名，用于保存确认等需要展示名称的地方。 */
export function moduleNames(groups: ModuleGroup[]): Record<string, string> {
  const out: Record<string, string> = {}
  for (const group of groups) {
    for (const module of group.modules) {
      out[module.code] = `${group.name} / ${module.name}`
      if (module.downloadCode) {
        out[module.downloadCode] = `${group.name} / ${module.name}（下载原文件）`
      }
    }
  }
  return out
}
