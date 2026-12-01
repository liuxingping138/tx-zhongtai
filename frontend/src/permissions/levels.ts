/**
 * 授权档位。按能力位算，和后端 domain/authorization.LEVEL_BITS 一致：查看 1、导出 2、管理 4。
 * 导出和管理互不包含：EXPORT = 查看 + 导出，MANAGE = 查看 + 管理，FULL = 查看 + 导出 + 管理。
 */
export type GrantLevel = 'NONE' | 'READ' | 'EXPORT' | 'MANAGE' | 'FULL'

export const CAP_READ = 1
export const CAP_EXPORT = 2
export const CAP_MANAGE = 4
const ALL_CAPS = CAP_READ | CAP_EXPORT | CAP_MANAGE

const BITS: Record<GrantLevel, number> = {
  NONE: 0,
  READ: CAP_READ,
  EXPORT: CAP_READ | CAP_EXPORT,
  MANAGE: CAP_READ | CAP_MANAGE,
  FULL: ALL_CAPS,
}
const BY_BITS: Record<number, GrantLevel> = { 1: 'READ', 3: 'EXPORT', 5: 'MANAGE', 7: 'FULL' }

export function levelBits(level: string | null | undefined): number {
  return BITS[(level as GrantLevel) || 'NONE'] ?? 0
}

/** 能力位换回档位；单有导出或管理位的也补上查看（任何档位都含查看）。 */
export function levelFromBits(bits: number): GrantLevel {
  if (!(bits & ALL_CAPS)) return 'NONE'
  return BY_BITS[(bits | CAP_READ) & ALL_CAPS] ?? 'NONE'
}

/** 有效档位是否具备所需档位的全部能力。 */
export function levelSatisfies(effective: string | null | undefined, required: GrantLevel): boolean {
  const need = BITS[required]
  return (levelBits(effective) & need) === need
}

/** level 的能力是否都在 cap 之内（例如数据范围不能超出子库菜单档位）。 */
export function levelWithin(level: GrantLevel, cap: GrantLevel): boolean {
  return (levelBits(level) & ~levelBits(cap)) === 0
}

/** 按 cap 封顶：能力取交集。cap 为 MANAGE、level 为 EXPORT 时只剩 READ。 */
export function capLevel(level: GrantLevel, cap: GrantLevel): GrantLevel {
  return levelFromBits(levelBits(level) & levelBits(cap))
}

/** 多个来源合并：能力取并集，EXPORT + MANAGE = FULL。 */
export function mergeLevels(...levels: (string | null | undefined)[]): GrantLevel {
  return levelFromBits(levels.reduce((bits, level) => bits | levelBits(level), 0))
}

export function canRead(level: string | null | undefined): boolean {
  return levelSatisfies(level, 'READ')
}

export function canExport(level: string | null | undefined): boolean {
  return levelSatisfies(level, 'EXPORT')
}

/** 能做写操作（新增、编辑、导入等）：具备管理能力，即 MANAGE 或 FULL。 */
export function canWrite(level: string | null | undefined): boolean {
  return levelSatisfies(level, 'MANAGE')
}

export interface GrantSnapshot {
  resource_code: string
  level: GrantLevel
}

export function grantsFromTree(
  nodes: { code: string; published: boolean; node_type: string; children?: unknown[] }[],
  selected: Record<string, GrantLevel>,
): GrantSnapshot[] {
  const result: GrantSnapshot[] = []
  const walk = (items: typeof nodes) => {
    for (const node of items) {
      if (node.node_type === 'resource' && node.published) {
        const level = selected[node.code] ?? 'NONE'
        result.push({ resource_code: node.code, level })
      }
      const children = (node.children ?? []) as typeof nodes
      if (children.length) {
        walk(children)
      }
    }
  }
  walk(nodes)
  return result
}

export function applyParentLevel(
  node: { published: boolean; node_type: string; code: string; children?: unknown[] },
  level: GrantLevel,
  selected: Record<string, GrantLevel>,
): Record<string, GrantLevel> {
  const next = { ...selected }
  const walk = (current: typeof node) => {
    if (current.node_type === 'resource' && current.published) {
      next[current.code] = level
    }
    for (const child of (current.children ?? []) as typeof node[]) {
      walk(child)
    }
  }
  walk(node)
  return next
}

export function grantDiff(before: GrantSnapshot[], after: GrantSnapshot[]): { code: string; from: GrantLevel; to: GrantLevel }[] {
  const prev = new Map(before.map((item) => [item.resource_code, item.level]))
  const changes: { code: string; from: GrantLevel; to: GrantLevel }[] = []
  for (const item of after) {
    const from = prev.get(item.resource_code) ?? 'NONE'
    if (from !== item.level) {
      changes.push({ code: item.resource_code, from, to: item.level })
    }
  }
  return changes
}

/**
 * 一句话概括角色能用多少模块。全部可管理时直接说「均可管理」，
 * 不再写「12 个模块，其中 12 个可管理」这种要读两遍的句子。「可管理」含只管理不导出的 MANAGE。
 */
export function roleModuleSummary(counts?: { read: number; export: number; manage?: number; full: number }): string {
  const { read = 0, export: exportable = 0, manage = 0, full = 0 } = counts ?? {}
  const manageable = manage + full
  const opened = read + exportable + manageable
  if (!opened) return ''
  if (manageable === opened) return `${opened} 个模块 · 均可管理`
  if (!manageable) return `${opened} 个模块 · 仅查看或导出`
  return `${opened} 个模块 · 其中 ${manageable} 个可管理`
}
