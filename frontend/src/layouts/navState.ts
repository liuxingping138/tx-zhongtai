import type { WorkspaceEntry, WorkspaceGroup } from './workspace'

export interface QuickEntry {
  groupKey: string
  groupTitle: string
  sectionTitle: string
  entry: WorkspaceEntry
}

function groupEntries(group: WorkspaceGroup): QuickEntry[] {
  if (group.sections?.length) {
    const direct = (group.directEntries ?? []).map(entry => ({
      groupKey: group.key,
      groupTitle: group.title,
      sectionTitle: '',
      entry,
    }))
    return direct.concat(group.sections.flatMap(sec =>
      sec.entries.map(entry => ({
        groupKey: group.key,
        groupTitle: group.title,
        sectionTitle: sec.title,
        entry,
      })),
    ))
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

/** 输入法还在组字（拼音选字、回车上屏）。Safari 上屏的那次 keydown 里 isComposing 已是 false，只能看 keyCode 229。 */
export function isComposing(event: Pick<KeyboardEvent, 'isComposing' | 'keyCode'>): boolean {
  return event.isComposing || event.keyCode === 229
}

/**
 * 全局 ⌘K / Ctrl+K 能不能打开「查找模块」：
 * - 弹窗、抽屉、确认框开着时不打开：正在编辑的东西还在，跳走只会再弹一次「放弃修改」；
 * - 光标在多行文本、富文本里时不打开：编辑器自己可能要用这个快捷键（比如插入链接）。
 * 单行输入框（筛选、搜索）里照样能打开，大多数后台的习惯如此。
 */
export function canOpenQuickJump(target: EventTarget | null, root: ParentNode = document): boolean {
  return !isMultilineEditable(target) && !hasOpenOverlay(root)
}

function isMultilineEditable(target: EventTarget | null): boolean {
  if (!target || typeof (target as Element).closest !== 'function') return false
  const el = target as HTMLElement
  return el.tagName === 'TEXTAREA' || el.isContentEditable || el.closest('[contenteditable="true"], [contenteditable=""]') !== null
}

/** Element Plus 的对话框、抽屉、确认框都挂在 .el-overlay 上，关掉后要么移除、要么 display: none。 */
function hasOpenOverlay(root: ParentNode): boolean {
  return Array.from(root.querySelectorAll<HTMLElement>('.el-overlay')).some(
    el => el.style.display !== 'none' && window.getComputedStyle(el).display !== 'none',
  )
}

/**
 * 当前页在某个折叠起来的分组里：返回展开它之后的折叠状态，否则返回 null（不用改）。
 * 折叠状态会记在本地，下次从「查找模块」或别处直接进到折叠分组里的页面，侧栏上要能看到当前页。
 */
export function expandSectionFor(
  collapsed: Record<string, boolean>,
  group: WorkspaceGroup | undefined,
  path: string,
): Record<string, boolean> | null {
  const section = group?.sections?.find(sec => sec.entries.some(entry => entry.path === path))
  if (!section || !collapsed[section.id]) return null
  return { ...collapsed, [section.id]: false }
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
