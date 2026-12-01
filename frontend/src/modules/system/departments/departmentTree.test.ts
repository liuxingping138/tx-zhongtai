import { describe, expect, it } from 'vitest'

import { buildTree, nextSortOrder, selectOptions, subtreeIds } from './departmentTree'

const rows = [
  { id: 'c', parent_id: null, name: '研究中心', status: 'active' as const, sort_order: 10 },
  { id: 'r', parent_id: 'c', name: '行业研究部', status: 'active' as const, sort_order: 10 },
  { id: 't', parent_id: 'r', name: '一组', status: 'disabled' as const, sort_order: 10 },
  { id: 'f', parent_id: null, name: '财务部', status: 'active' as const, sort_order: 20 },
  { id: 'o', parent_id: 'ghost', name: '孤儿', status: 'active' as const, sort_order: 30 },
]

describe('departmentTree', () => {
  it('nests children and keeps orphans at top level', () => {
    const tree = buildTree(rows)
    expect(tree.map(node => node.id)).toEqual(['c', 'f', 'o'])
    expect(tree[0]?.children?.[0]?.children?.[0]?.name).toBe('一组')
  })

  it('collects a department and all its descendants', () => {
    expect([...subtreeIds(rows, 'c')].sort()).toEqual(['c', 'r', 't'])
    expect([...subtreeIds(rows, 'f')]).toEqual(['f'])
  })

  it('blocks self and descendants', () => {
    const [center] = selectOptions(rows, { blocked: subtreeIds(rows, 'r') })
    expect(center?.disabled).toBe(false)
    expect(center?.children?.[0]?.disabled).toBe(true)
  })

  it('greys out inactive departments when assigning people', () => {
    const team = selectOptions(rows, { disableInactive: true })[0]?.children?.[0]?.children?.[0]
    expect(team?.label).toBe('一组（停用）')
    expect(team?.disabled).toBe(true)
  })

  it('appends new departments after their siblings', () => {
    expect(nextSortOrder(rows, null)).toBe(30)
    expect(nextSortOrder(rows, 'f')).toBe(10)
  })
})
