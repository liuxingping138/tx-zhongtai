import { describe, expect, it } from 'vitest'

import type { ResourceNode } from '@/api/types'
import {
  buildHolderResourceGroups,
  defaultHolderOption,
  formatHolderFilename,
  holderLevelTagType,
} from './holderOptions'

function makeAction(action_code: string, required_level: 'READ' | 'EXPORT' | 'MANAGE' | 'FULL') {
  return { id: action_code, action_code, name: action_code, required_level }
}

const SAMPLE_TREE: ResourceNode[] = [
  {
    id: 'd-tt',
    code: 'thinktank',
    name: '智库',
    service_code: 'thinktank',
    node_type: 'directory',
    published: true,
    sort_order: 1,
    parent_id: null,
    actions: [],
    children: [
      {
        id: 'r-kn',
        code: 'thinktank.knowledge',
        name: '资料库',
        service_code: 'thinktank',
        node_type: 'resource',
        published: true,
        sort_order: 1,
        parent_id: 'd-tt',
        actions: [
          makeAction('read', 'READ'),
          makeAction('export', 'EXPORT'),
          makeAction('create', 'MANAGE'),
        ],
        children: [
          {
            id: 'r-kn-dl',
            code: 'thinktank.knowledge.download',
            name: '下载原文件',
            service_code: 'thinktank',
            node_type: 'resource',
            published: true,
            sort_order: 1,
            parent_id: 'r-kn',
            actions: [makeAction('download', 'READ')],
            children: [],
          },
          {
            id: 'd-kn-ft',
            code: 'thinktank.knowledge.file_type',
            name: '文件类型范围',
            service_code: 'thinktank',
            node_type: 'directory',
            published: true,
            sort_order: 2,
            parent_id: 'r-kn',
            actions: [],
            children: [
              {
                id: 'r-kn-ft-report',
                code: 'thinktank.knowledge.file_type.report',
                name: '研究报告',
                service_code: 'thinktank',
                node_type: 'resource',
                published: true,
                sort_order: 1,
                parent_id: 'd-kn-ft',
                actions: [makeAction('read', 'READ'), makeAction('export', 'EXPORT'), makeAction('create', 'MANAGE')],
                children: [],
              },
            ],
          },
        ],
      },
    ],
  },
  {
    id: 'd-sys',
    code: 'system',
    name: '系统管理',
    service_code: 'iam',
    node_type: 'directory',
    published: true,
    sort_order: 2,
    parent_id: null,
    actions: [],
    children: [
      {
        id: 'r-perms',
        code: 'system.permissions',
        name: '权限分配',
        service_code: 'iam',
        node_type: 'resource',
        published: true,
        sort_order: 1,
        parent_id: 'd-sys',
        actions: [makeAction('read', 'READ'), makeAction('grant', 'MANAGE')],
        children: [],
      },
    ],
  },
]

describe('holderOptions', () => {
  it('builds grouped options covering menus, download child, special capabilities, and thinktank scopes', () => {
    const groups = buildHolderResourceGroups(SAMPLE_TREE)
    expect(groups.map(g => g.label)).toEqual([
      '智库',
      '特殊能力',
      '智库数据范围 · 资料库 · 文件类型范围',
    ])

    const kn = groups[0]!.options[0]!
    expect(kn.code).toBe('thinktank.knowledge')
    expect(kn.filterLevels.map(l => l.value)).toEqual(['READ', 'EXPORT', 'MANAGE', 'FULL'])

    const dl = groups[0]!.options[1]!
    expect(dl.code).toBe('thinktank.knowledge.download')
    expect(dl.label).toBe('资料库 · 下载原文件')
    expect(dl.filterLevels.map(l => l.value)).toEqual(['READ'])

    const cap = groups[1]!.options[0]!
    expect(cap.code).toBe('system.permissions')
    expect(cap.filterLevels.map(l => l.value)).toEqual(['READ', 'MANAGE'])

    const scope = groups[2]!.options[0]!
    expect(scope.code).toBe('thinktank.knowledge.file_type.report')
    expect(scope.label).toBe('资料库 · 研究报告')
  })

  it('picks thinktank.knowledge by default and falls back cleanly', () => {
    const groups = buildHolderResourceGroups(SAMPLE_TREE)
    expect(defaultHolderOption(groups)?.code).toBe('thinktank.knowledge')
    expect(defaultHolderOption([])).toBeNull()
  })

  it('formats excel filename and level tag types cleanly', () => {
    expect(formatHolderFilename('资料库 / 下载原文件')).toBe('权限人员清单_资料库_下载原文件.xlsx')
    expect(holderLevelTagType('thinktank.knowledge.download', 'READ')).toBe('success')
    expect(holderLevelTagType('policy.sources', 'MANAGE')).toBe('warning')
    expect(holderLevelTagType('policy.sources', 'EXPORT')).toBe('success')
    expect(holderLevelTagType('policy.sources', 'FULL')).toBe('primary')
  })
})
