/** 部门树的前端拼装：接口平铺返回，按 parent_id 拼成 el-table / el-tree-select 要的嵌套结构。 */

export interface FlatDepartment {
  id: string
  parent_id: string | null
  name: string
  status: 'active' | 'disabled'
}

export type TreeNode<T extends FlatDepartment> = T & { children?: TreeNode<T>[] }

/** 保持接口给的顺序（已按排序号排好）；上级不存在的当顶层，免得脏数据整枝消失。 */
export function buildTree<T extends FlatDepartment>(items: T[]): TreeNode<T>[] {
  const nodes = new Map<string, TreeNode<T>>()
  for (const item of items) nodes.set(item.id, { ...item })
  const roots: TreeNode<T>[] = []
  for (const item of items) {
    const node = nodes.get(item.id)!
    const parent = item.parent_id ? nodes.get(item.parent_id) : undefined
    if (parent) (parent.children ??= []).push(node)
    else roots.push(node)
  }
  return roots
}

/** 这个部门自己以及全部下级的 id：编辑时它们不能当新上级（会成环）。 */
export function subtreeIds(items: FlatDepartment[], rootId: string): Set<string> {
  const children = new Map<string, string[]>()
  for (const item of items) {
    if (!item.parent_id) continue
    const list = children.get(item.parent_id) ?? []
    list.push(item.id)
    children.set(item.parent_id, list)
  }
  const out = new Set<string>()
  const stack = [rootId]
  while (stack.length) {
    const id = stack.pop()!
    if (out.has(id)) continue
    out.add(id)
    stack.push(...(children.get(id) ?? []))
  }
  return out
}

export interface SelectNode {
  value: string
  label: string
  disabled?: boolean
  children?: SelectNode[]
}

/**
 * el-tree-select 的选项。blocked 里的部门不可选（编辑时自己和下级）；
 * disableInactive 为 true 时停用部门也不可选（给人分配部门时）。
 */
export function selectOptions(
  items: FlatDepartment[],
  { blocked = new Set<string>(), disableInactive = false }: { blocked?: Set<string>; disableInactive?: boolean } = {},
): SelectNode[] {
  const convert = (node: TreeNode<FlatDepartment>): SelectNode => ({
    value: node.id,
    label: node.status === 'active' ? node.name : `${node.name}（停用）`,
    disabled: blocked.has(node.id) || (disableInactive && node.status !== 'active'),
    children: node.children?.map(convert),
  })
  return buildTree(items).map(convert)
}

/** 新部门默认排在同级最后：同级最大排序号 + 10。 */
export function nextSortOrder(items: { parent_id: string | null; sort_order: number }[], parentId: string | null): number {
  const siblings = items.filter(item => item.parent_id === parentId).map(item => item.sort_order)
  return siblings.length ? Math.max(...siblings) + 10 : 10
}
