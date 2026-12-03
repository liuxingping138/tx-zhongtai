import type { WorkspaceEntry, WorkspaceGroup } from './workspace'

export interface QuickEntry {
  groupKey: string
  groupTitle: string
  sectionTitle: string
  entry: WorkspaceEntry
}

function groupEntries(group: WorkspaceGroup): QuickEntry[] {
  if (group.sections?.length) {
    return group.sections.flatMap(sec =>
      sec.entries.map(entry => ({
        groupKey: group.key,
        groupTitle: group.title,
        sectionTitle: sec.title,
        entry,
      })),
    )
  }
  return group.entries.map(entry => ({
    groupKey: group.key,
    groupTitle: group.title,
    sectionTitle: '',
    entry,
  }))
}

export function flattenWorkspaceEntries(groups: readonly WorkspaceGroup[]): QuickEntry[] {
  return groups.flatMap(groupEntries)
}

export function filterQuickEntries(groups: readonly WorkspaceGroup[], keyword: string): QuickEntry[] {
  const all = flattenWorkspaceEntries(groups)
  const terms = keyword.trim().toLowerCase().split(/\s+/).filter(Boolean)
  if (!terms.length) return all
  return all.filter((item) => {
    const haystack = [
      item.entry.title,
      item.entry.description,
      item.groupTitle,
      item.sectionTitle,
      item.entry.path,
    ].join(' ').toLowerCase()
    return terms.every(term => haystack.includes(term))
  })
}

/**
 * 顶部一级模块点击目标：
 * - 跨模块切换时，优先回到该模块上次停留的子页（若仍在权限菜单中）；
 * - 再次点击当前已激活的一级模块时，回到该模块第一个子菜单。
 */
export function resolveDomainTarget(
  group: WorkspaceGroup,
  activeGroupKey: string | undefined,
  lastPaths: Record<string, string>,
): string {
  const first = group.entries[0]?.path || '/no-modules'
  if (group.key === activeGroupKey) return first
  const remembered = lastPaths[group.key]
  if (remembered && group.entries.some(entry => entry.path === remembered)) {
    return remembered
  }
  return first
}

export function readStorageBool(key: string, fallback = false): boolean {
  try {
    const raw = window.localStorage.getItem(key)
    if (raw === '1' || raw === 'true') return true
    if (raw === '0' || raw === 'false') return false
    return fallback
  } catch {
    return fallback
  }
}

export function writeStorageBool(key: string, value: boolean): void {
  try {
    window.localStorage.setItem(key, value ? '1' : '0')
  } catch {
    // 隐私模式或存储受限时忽略持久化
  }
}

export function readStorageRecord<T extends boolean | string>(key: string): Record<string, T> {
  try {
    const raw = window.localStorage.getItem(key)
    if (!raw) return {}
    const parsed: unknown = JSON.parse(raw)
    if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
      return parsed as Record<string, T>
    }
    return {}
  } catch {
    return {}
  }
}

export function writeStorageRecord(key: string, value: Record<string, unknown>): void {
  try {
    window.localStorage.setItem(key, JSON.stringify(value))
  } catch {
    // 隐私模式或存储受限时忽略持久化
  }
}
