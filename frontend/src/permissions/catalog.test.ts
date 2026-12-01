import { describe, expect, it } from 'vitest'

import type { ResourceNode } from '@/api/types'
import {
  capabilityChangeText,
  capabilityModules,
  effectiveModuleLevel,
  formatGrantLevel,
  grantChangeLine,
  isChecked,
  isThinktankDownloadCode,
  levelHint,
  lockReason,
  moduleGroups,
  moduleNames,
  toggleColumn,
  writesHint,
} from './catalog'

function node(partial: Partial<ResourceNode> & Pick<ResourceNode, 'code' | 'name'>): ResourceNode {
  return {
    id: partial.code,
    service_code: 's',
    node_type: 'resource',
    published: true,
    sort_order: 0,
    parent_id: null,
    actions: [],
    children: [],
    ...partial,
  }
}

const action = (action_code: string, required_level: string) => ({ action_code, required_level })

const tree: ResourceNode[] = [
  node({
    code: 'policy',
    name: '政策',
    node_type: 'directory',
    children: [
      node({
        code: 'policy.sources',
        name: '信源管理',
        // 故意打乱顺序：后端按编码字母序返回，页面要按「先增后改」展示。
        actions: [action('purge', 'MANAGE'), action('export', 'EXPORT'), action('import', 'MANAGE'), action('list', 'READ'), action('update', 'MANAGE'), action('create', 'MANAGE'), action('read', 'READ')],
      }),
      node({ code: 'policy.crawler_monitoring', name: '爬虫监测', actions: [action('list', 'READ'), action('export', 'EXPORT')] }),
      node({ code: 'system.users', name: '用户管理', actions: [action('list', 'READ'), action('create', 'MANAGE')] }),
    ],
  }),
  node({ code: 'customer', name: '客户', node_type: 'directory', published: false, children: [] }),
  node({
    code: 'tender',
    name: '招投标',
    node_type: 'directory',
    children: [node({ code: 'tender.bids', name: '标讯', published: false })],
  }),
]

// 用例数据固定，这三项一定存在；取不到时让测试直接报错。
const modules = moduleGroups(tree)[0]!.modules
const sources = modules[0]!
const crawler = modules[1]!
const users = modules[2]!

describe('moduleGroups', () => {
  it('只保留已发布模块，未开发的目录整组不出现', () => {
    const groups = moduleGroups(tree)
    expect(groups.map(group => group.name)).toEqual(['政策'])
    expect(groups[0]!.modules.map(module => module.name)).toEqual(['信源管理', '爬虫监测', '用户管理'])
  })

  it('按模块实际动作给档位：没有导出就没有「导出」，没有写操作就没有「管理」，两样都有才有 FULL', () => {
    expect(sources.levels).toEqual(['NONE', 'READ', 'EXPORT', 'MANAGE', 'FULL'])
    expect(crawler.levels).toEqual(['NONE', 'READ', 'EXPORT'])
    expect(users.levels).toEqual(['NONE', 'READ', 'MANAGE'])
  })

  it('旧清单里写操作要 FULL 的也认成「管理」', () => {
    const legacy = moduleGroups([
      node({
        code: 'ai',
        name: 'AI',
        node_type: 'directory',
        children: [node({ code: 'ai.models', name: '模型配置', actions: [action('list', 'READ'), action('update', 'FULL')] })],
      }),
    ])[0]!.modules[0]!
    expect(legacy.levels).toEqual(['NONE', 'READ', 'MANAGE'])
    expect(legacy.writes).toEqual(['编辑'])
  })

  it('目录下的子目录各成一组，名称写成「父目录 · 子目录」', () => {
    const codebook = node({
      code: 'codebook',
      name: '码表管理',
      node_type: 'directory',
      children: [
        node({
          code: 'codebook.dictionary',
          name: '数据字典',
          node_type: 'directory',
          children: [
            node({ code: 'codebook.policy_types', name: '政策类型码表', actions: [action('list', 'READ')] }),
            node({ code: 'codebook.scenarios', name: '行业场景码表', actions: [action('list', 'READ')] }),
            node({ code: 'codebook.area_codes', name: '省市区码表', actions: [action('list', 'READ')] }),
          ],
        }),
        node({
          code: 'codebook.thinktank',
          name: '智库码表',
          node_type: 'directory',
          children: [node({ code: 'codebook.thinktank_industries', name: '行业类别码表', actions: [action('list', 'READ')] })],
        }),
        node({ code: 'codebook.empty', name: '空目录', node_type: 'directory', children: [] }),
      ],
    })
    const groups = moduleGroups([codebook])
    expect(groups.map(group => [group.code, group.name, group.modules.length])).toEqual([
      ['codebook.dictionary', '码表管理 · 数据字典', 3],
      ['codebook.thinktank', '码表管理 · 智库码表', 1],
    ])
    expect(moduleNames(groups)['codebook.area_codes']).toBe('码表管理 · 数据字典 / 省市区码表')
  })
})

describe('勾选规则', () => {
  it('空着时勾导出或管理自动补上查看', () => {
    expect(toggleColumn(sources, 'NONE', 'MANAGE')).toBe('MANAGE')
    expect(toggleColumn(sources, 'NONE', 'EXPORT')).toBe('EXPORT')
    expect(isChecked('MANAGE', 'READ')).toBe(true)
    expect(isChecked('MANAGE', 'EXPORT')).toBe(false)
    expect(isChecked('FULL', 'EXPORT')).toBe(true)
    expect(isChecked('FULL', 'MANAGE')).toBe(true)
    expect(isChecked('EXPORT', 'MANAGE')).toBe(false)
  })

  it('导出和管理各自开关，互不连带', () => {
    expect(toggleColumn(sources, 'EXPORT', 'MANAGE')).toBe('FULL')
    expect(toggleColumn(sources, 'MANAGE', 'EXPORT')).toBe('FULL')
    expect(toggleColumn(sources, 'FULL', 'EXPORT')).toBe('MANAGE')
    expect(toggleColumn(sources, 'FULL', 'MANAGE')).toBe('EXPORT')
    expect(toggleColumn(sources, 'MANAGE', 'MANAGE')).toBe('READ')
  })

  it('取消查看清空整行', () => {
    expect(toggleColumn(sources, 'FULL', 'READ')).toBe('NONE')
    expect(toggleColumn(sources, 'EXPORT', 'READ')).toBe('NONE')
    expect(toggleColumn(sources, 'NONE', 'READ')).toBe('READ')
  })

  it('没有导出动作的模块勾「管理」存 FULL，和存量授权一致，不出现假修改', () => {
    expect(toggleColumn(users, 'READ', 'MANAGE')).toBe('FULL')
    expect(toggleColumn(users, 'NONE', 'MANAGE')).toBe('FULL')
    expect(toggleColumn(users, 'FULL', 'MANAGE')).toBe('READ')
    expect(toggleColumn(users, 'MANAGE', 'MANAGE')).toBe('READ')
    expect(effectiveModuleLevel(users, 'FULL')).toBe('MANAGE')
    expect(effectiveModuleLevel(crawler, 'FULL')).toBe('EXPORT')
    expect(effectiveModuleLevel(sources, 'NONE')).toBe('NONE')
  })

  it('保存确认写明加了、去了哪项能力', () => {
    expect(capabilityChangeText('policy.sources', 'FULL', 'MANAGE')).toBe('−导出')
    expect(capabilityChangeText('policy.sources', 'EXPORT', 'MANAGE')).toBe('−导出 +管理')
    expect(capabilityChangeText('policy.sources', 'NONE', 'READ')).toBe('+查看')
    expect(capabilityChangeText('thinktank.reports.download', 'NONE', 'READ')).toBe('')
    expect(grantChangeLine('信源管理', 'policy.sources', 'FULL', 'MANAGE')).toBe('信源管理：全部权限 → 查看和管理（−导出）')
  })
})

describe('说明文字', () => {
  it('「管理」按先增后改列出具体操作，清空标明仅超级管理员', () => {
    expect(writesHint(sources)).toBe('管理包含：新增、编辑、导入 Excel、清空全表（仅超级管理员）')
    expect(writesHint(crawler)).toBe('只读模块，没有新增或修改操作')
  })

  it('不单设权限的菜单写进它跟着的模块，管理员知道给了这个模块也就看得到那几个菜单', () => {
    const audit = { code: 'system.audit', name: '操作日志', levels: ['READ' as const], writes: [] }
    expect(writesHint(audit)).toBe('只读模块，没有新增或修改操作。同时可见「登录日志」菜单')
    expect(writesHint({ ...users, writes: ['新增'] })).toBe('管理包含：新增。同时可见「在线用户」菜单')
  })

  it('每一档的一句话说明', () => {
    expect(levelHint(sources, 'NONE')).toBe('看不到这个模块')
    expect(levelHint(sources, 'READ')).toBe('可查看')
    expect(levelHint(sources, 'EXPORT')).toBe('可查看、导出 Excel')
    expect(levelHint(users, 'FULL')).toBe('可查看，还可新增')
    expect(levelHint(sources, 'MANAGE')).toBe('可查看，还可新增、编辑、导入 Excel、清空全表（仅超级管理员）')
    expect(levelHint(sources, 'FULL')).toContain('可查看、导出 Excel，还可新增')
  })
})

describe('lockReason', () => {
  it('「权限分配」只能属于超级管理员', () => {
    expect(lockReason('system.permissions', 'role-abc')).toContain('只能属于超级管理员')
    expect(lockReason('system.permissions', 'superadmin')).toBe('')
    expect(lockReason('policy.sources', 'role-abc')).toBe('')
  })
})

describe('capabilityModules', () => {
  it('「分配角色」不混进菜单分组', () => {
    const withGrant = [
      node({
        code: 'system',
        name: '系统管理',
        node_type: 'directory',
        children: [
          node({ code: 'system.users', name: '用户管理', actions: [action('list', 'READ')] }),
          node({ code: 'system.permissions', name: '权限分配', actions: [action('read', 'READ'), action('grant', 'FULL')] }),
        ],
      }),
    ]
    expect(moduleGroups(withGrant)[0]!.modules.map(module => module.name)).toEqual(['用户管理'])
    expect(capabilityModules(withGrant).map(module => module.name)).toEqual(['分配角色'])
  })
})

describe('moduleNames', () => {
  it('确认弹窗用「分组 / 模块」的中文名，不显示资源编码', () => {
    expect(moduleNames(moduleGroups(tree))['policy.sources']).toBe('政策 / 信源管理')
  })

  it('智库资料库、报告库与方案库的写操作统一展示上传文件与上传标签', () => {
    const ttTree = [
      node({
        code: 'thinktank',
        name: '智库',
        node_type: 'directory',
        children: [
          node({
            code: 'thinktank.reports',
            name: '报告库',
            actions: [action('list', 'READ'), action('export', 'EXPORT'), action('create', 'MANAGE'), action('upload_tags', 'MANAGE')],
            children: [
              node({
                code: 'thinktank.reports.download',
                name: '报告库下载',
                actions: [action('download', 'READ')],
              }),
            ],
          }),
          node({
            code: 'thinktank.proposals',
            name: '方案库',
            actions: [action('list', 'READ'), action('create', 'FULL'), action('upload_tags', 'FULL')],
            children: [
              node({
                code: 'thinktank.proposals.download',
                name: '方案库下载',
                actions: [action('download', 'READ')],
              }),
            ],
          }),
        ],
      }),
    ]
    const ttGroups = moduleGroups(ttTree)
    const ttMods = ttGroups[0]!.modules
    expect(writesHint(ttMods[0]!)).toBe('管理包含：上传文件、上传标签')
    expect(writesHint(ttMods[1]!)).toBe('管理包含：上传文件、上传标签')
    expect(ttMods[0]!.downloadCode).toBe('thinktank.reports.download')
    expect(ttMods[1]!.downloadCode).toBe('thinktank.proposals.download')
    expect(isThinktankDownloadCode('thinktank.reports.download')).toBe(true)
    expect(isThinktankDownloadCode('thinktank.reports')).toBe(false)
    expect(formatGrantLevel('thinktank.reports.download', 'READ')).toBe('可下载')
    expect(formatGrantLevel('thinktank.reports.download', 'NONE')).toBe('不可下载')
    expect(moduleNames(ttGroups)['thinktank.reports.download']).toBe('智库 / 报告库（下载原文件）')
    expect(moduleNames(ttGroups)['thinktank.proposals.download']).toBe('智库 / 方案库（下载原文件）')
  })
})
