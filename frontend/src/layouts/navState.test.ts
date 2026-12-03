// @vitest-environment happy-dom
import { describe, expect, it, beforeEach } from 'vitest'
import { Menu } from '@element-plus/icons-vue'

import type { WorkspaceGroup } from './workspace'
import {
  canOpenQuickJump,
  expandSectionFor,
  filterQuickEntries,
  flattenWorkspaceEntries,
  isComposing,
  readStorageBool,
  readStorageRecord,
  resolveDomainTarget,
  writeStorageBool,
  writeStorageRecord,
} from './navState'

const GROUPS: WorkspaceGroup[] = [
  {
    key: 'policy',
    title: '政策',
    icon: Menu,
    entries: [
      { title: '信源管理', path: '/policy/sources', description: '维护采集网站与信源信息', icon: Menu },
      { title: '新增场景审核', path: '/policy/scenario-candidates', description: 'AI 解读出的新场景审核', icon: Menu },
    ],
  },
  {
    key: 'codebook',
    title: '码表管理',
    icon: Menu,
    entries: [
      { title: '政策类型码表', path: '/codebook/policy-types', description: '统一政策分类口径', icon: Menu },
      { title: '省份码表', path: '/codebook/thinktank/provinces', description: '维护智库专属省份码表', icon: Menu },
    ],
    sections: [
      {
        id: 'sec-dict',
        title: '数据字典',
        entries: [{ title: '政策类型码表', path: '/codebook/policy-types', description: '统一政策分类口径', icon: Menu }],
      },
      {
        id: 'sec-tt',
        title: '智库码表',
        entries: [{ title: '省份码表', path: '/codebook/thinktank/provinces', description: '维护智库专属省份码表', icon: Menu }],
      },
    ],
  },
]

describe('navState', () => {
  beforeEach(() => {
    window.localStorage.clear()
  })

  it('flattens sections and flat groups into quick entries', () => {
    const items = flattenWorkspaceEntries(GROUPS)
    expect(items).toHaveLength(4)
    expect(items[0]?.sectionTitle).toBe('')
    expect(items[2]?.sectionTitle).toBe('数据字典')
    expect(items[3]?.sectionTitle).toBe('智库码表')
  })

  it('filters entries by multi-term keyword across title, description, section, and path', () => {
    expect(filterQuickEntries(GROUPS, '')).toHaveLength(4)
    expect(filterQuickEntries(GROUPS, '场景')).toHaveLength(1)
    expect(filterQuickEntries(GROUPS, '智库 省份')).toHaveLength(1)
    expect(filterQuickEntries(GROUPS, 'sources')[0]?.entry.path).toBe('/policy/sources')
    expect(filterQuickEntries(GROUPS, '不存在的模块')).toHaveLength(0)
  })

  it('remembers last visited subpage across domain switches and resets on active domain click', () => {
    const policy = GROUPS[0]!
    expect(resolveDomainTarget(policy, 'codebook', { policy: '/policy/scenario-candidates' })).toBe('/policy/scenario-candidates')
    expect(resolveDomainTarget(policy, 'policy', { policy: '/policy/scenario-candidates' })).toBe('/policy/sources')
    expect(resolveDomainTarget(policy, 'codebook', { policy: '/policy/removed' })).toBe('/policy/sources')
    expect(resolveDomainTarget(policy, 'codebook', {})).toBe('/policy/sources')
  })

  it('persists and reads boolean and record state safely in localStorage', () => {
    expect(readStorageBool('zt:test:bool', false)).toBe(false)
    writeStorageBool('zt:test:bool', true)
    expect(readStorageBool('zt:test:bool', false)).toBe(true)
    writeStorageBool('zt:test:bool', false)
    expect(readStorageBool('zt:test:bool', true)).toBe(false)

    expect(readStorageRecord<boolean>('zt:test:rec')).toEqual({})
    writeStorageRecord('zt:test:rec', { sec1: true })
    expect(readStorageRecord<boolean>('zt:test:rec')).toEqual({ sec1: true })
  })

  it('treats Enter while an IME is composing as part of typing, not as a jump', () => {
    expect(isComposing({ isComposing: true, keyCode: 13 })).toBe(true)
    // Safari：上屏那次回车 isComposing 已是 false，keyCode 仍是 229
    expect(isComposing({ isComposing: false, keyCode: 229 })).toBe(true)
    expect(isComposing({ isComposing: false, keyCode: 13 })).toBe(false)
  })

  it('lists entries that sit directly under a sectioned group before its sections', () => {
    const direct = { title: '码表总览', path: '/codebook/overview', description: '码表总览', icon: Menu }
    const groups = GROUPS.map(group => (group.key === 'codebook'
      ? { ...group, entries: [direct, ...group.entries], directEntries: [direct] }
      : group))
    const codebook = flattenWorkspaceEntries(groups).filter(item => item.groupKey === 'codebook')
    expect(codebook.map(item => item.entry.path)).toEqual([
      '/codebook/overview',
      '/codebook/policy-types',
      '/codebook/thinktank/provinces',
    ])
    expect(codebook[0]?.sectionTitle).toBe('')
    expect(filterQuickEntries(groups, '总览').map(item => item.entry.path)).toEqual(['/codebook/overview'])
  })

  it('expands only the collapsed section that holds the current page', () => {
    const codebook = GROUPS[1]
    expect(expandSectionFor({ 'sec-dict': true, 'sec-tt': true }, codebook, '/codebook/policy-types'))
      .toEqual({ 'sec-dict': false, 'sec-tt': true })
    expect(expandSectionFor({ 'sec-tt': true }, codebook, '/codebook/policy-types')).toBeNull()
    expect(expandSectionFor({ 'sec-dict': true }, GROUPS[0], '/policy/sources')).toBeNull()
    expect(expandSectionFor({ 'sec-dict': true }, undefined, '/codebook/policy-types')).toBeNull()
  })

  it('does not open quick jump over an open dialog or inside multi-line editors', () => {
    const root = document.createElement('div')
    document.body.appendChild(root)
    const input = document.createElement('input')
    const textarea = document.createElement('textarea')
    const editor = document.createElement('div')
    editor.setAttribute('contenteditable', 'true')
    const inEditor = document.createElement('span')
    editor.appendChild(inEditor)
    root.append(input, textarea, editor)

    expect(canOpenQuickJump(document.body, root)).toBe(true)
    expect(canOpenQuickJump(input, root)).toBe(true)
    expect(canOpenQuickJump(null, root)).toBe(true)
    expect(canOpenQuickJump(textarea, root)).toBe(false)
    expect(canOpenQuickJump(inEditor, root)).toBe(false)

    const overlay = document.createElement('div')
    overlay.className = 'el-overlay'
    overlay.style.display = 'none'
    root.appendChild(overlay)
    expect(canOpenQuickJump(input, root)).toBe(true)
    overlay.style.display = ''
    expect(canOpenQuickJump(input, root)).toBe(false)
    root.remove()
  })
})
