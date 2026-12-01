// @vitest-environment happy-dom
import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import type { ModuleEntry, ModuleGroup } from '@/permissions/catalog'
import { collectDependencyHints } from '@/permissions/dependencies'
import PermissionTable from './PermissionTable.vue'

const entry = (
  code: string,
  name: string,
  levels: ModuleEntry['levels'],
  writes: string[] = [],
  downloadCode?: string,
): ModuleEntry => ({
  code,
  name,
  levels,
  writes,
  ...(downloadCode ? { downloadCode } : {}),
})

const GROUPS: ModuleGroup[] = [
  {
    code: 'policy',
    name: '政策',
    modules: [
      entry('policy.sources', '信源管理', ['NONE', 'READ', 'EXPORT', 'MANAGE', 'FULL'], ['新增', '编辑']),
      entry('policy.crawler', '爬虫监测', ['NONE', 'READ', 'EXPORT']),
    ],
  },
  {
    code: 'thinktank',
    name: '智库',
    modules: [
      entry('thinktank.knowledge', '资料库', ['NONE', 'READ', 'EXPORT', 'MANAGE', 'FULL'], ['上传文件'], 'thinktank.knowledge.download'),
    ],
  },
]

const STUBS = {
  ElIcon: { template: '<span class="el-icon"><slot /></span>' },
  ElTooltip: { template: '<span><slot /></span>' },
  ElInput: {
    props: ['modelValue', 'placeholder'],
    emits: ['update:modelValue'],
    template: '<input :value="modelValue" :placeholder="placeholder" aria-label="搜索菜单" @input="$emit(\'update:modelValue\', $event.target.value)" />',
  },
}

describe('PermissionTable', () => {
  it('supports sticky header crosshair highlight, status filtering, group collapse, and scope jump', async () => {
    const wrapper = mount(PermissionTable, {
      props: {
        groups: GROUPS,
        modelValue: { 'policy.sources': 'MANAGE', 'thinktank.knowledge': 'EXPORT' },
        original: { 'policy.sources': 'READ', 'thinktank.knowledge': 'EXPORT' },
        disabled: false,
        scopeBadges: { 'thinktank.knowledge': '范围：文件 10/16 · 行业 8/12' },
      },
      global: { stubs: STUBS },
    })

    // 吸顶列头带副标题，鼠标悬停单元格时触发十字列高亮
    expect(wrapper.find('.perm-thead').text()).toContain('列表/详情')
    const firstCell = wrapper.find('.perm-table__row .perm-cell')
    await firstCell.trigger('mouseenter')
    expect(wrapper.findAll('.perm-th--col')[0]?.classes()).toContain('is-col-hover')
    await firstCell.trigger('mouseleave')
    expect(wrapper.findAll('.perm-th--col')[0]?.classes()).not.toContain('is-col-hover')

    // 左侧生效档位小标签与「已修改」标识
    expect(wrapper.text()).toContain('可管理')
    expect(wrapper.text()).toContain('已修改')

    // 点击资料库数据范围徽章抛出 openScope 事件
    await wrapper.find('.perm-scope-chip').trigger('click')
    expect(wrapper.emitted('openScope')?.[0]).toEqual(['thinktank.knowledge'])

    // 按状态筛选：仅看已修改只保留信源管理
    const changedBtn = wrapper.findAll('.perm-filter-chip').find(b => b.text().includes('已修改'))!
    await changedBtn.trigger('click')
    expect(wrapper.findAll('.perm-table__row')).toHaveLength(1)
    expect(wrapper.find('.perm-table__row').text()).toContain('信源管理')

    // 切回全部并测试分组折叠与一键收起
    await wrapper.findAll('.perm-filter-chip')[0]!.trigger('click')
    expect(wrapper.findAll('.perm-table__row')).toHaveLength(3)
    await wrapper.find('.perm-collapse-btn').trigger('click')
    expect(wrapper.findAll('.perm-table__row')).toHaveLength(0)
    await wrapper.find('.perm-collapse-btn').trigger('click')
    expect(wrapper.findAll('.perm-table__row')).toHaveLength(3)

    // 勾选单元格发出更新事件；下载列仅对智库展示，爬虫监测保持 2 个复选框
    const crawlerRow = wrapper.findAll('.perm-table__row').find(r => r.text().includes('爬虫监测'))!
    expect(crawlerRow.findAll('input[type="checkbox"]')).toHaveLength(2)
    const crawlerRead = wrapper.find('input[aria-label="爬虫监测 查看"]')
    await crawlerRead.trigger('change')
    const dlCheck = wrapper.find('input[aria-label="资料库 下载"]')
    await dlCheck.trigger('change')
    const updates = wrapper.emitted('update:modelValue')
    expect(updates?.[0]?.[0]).toMatchObject({ 'policy.crawler': 'READ' })
    expect(updates?.[1]?.[0]).toMatchObject({
      'thinktank.knowledge': 'EXPORT',
      'thinktank.knowledge.download': 'READ',
    })
  })

  it('导出、管理两列互不连带：只管理时导出不勾，勾导出只加导出，取消管理只去管理', async () => {
    const wrapper = mount(PermissionTable, {
      props: { groups: GROUPS, modelValue: { 'policy.sources': 'MANAGE' }, original: {}, disabled: false },
      global: { stubs: STUBS },
    })
    const box = (label: string) => wrapper.find(`input[aria-label="${label}"]`)
    expect((box('信源管理 导出').element as HTMLInputElement).checked).toBe(false)
    expect((box('信源管理 管理').element as HTMLInputElement).checked).toBe(true)
    await box('信源管理 导出').trigger('change')
    await box('信源管理 管理').trigger('change')
    const updates = wrapper.emitted('update:modelValue') ?? []
    expect(updates.map(args => (args[0] as Record<string, string>)['policy.sources'])).toEqual(['FULL', 'READ'])
  })

  it('展示非菜单角标、单独授权继承提示与跨模块依赖跳转高亮', async () => {
    const aiGroups: ModuleGroup[] = [
      {
        code: 'ai',
        name: 'AI',
        modules: [
          entry('ai.prompts', '提示词模板', ['NONE', 'READ', 'MANAGE'], ['新增']),
          entry('ai.category.policy', '政策类模板', ['NONE', 'READ', 'MANAGE'], ['编辑']),
          entry('ai.releases', '版本发布', ['NONE', 'READ', 'MANAGE'], ['上线']),
        ],
      },
      ...GROUPS,
    ]
    const grants = { 'ai.prompts': 'READ' as const }
    const wrapper = mount(PermissionTable, {
      props: {
        groups: aiGroups,
        modelValue: grants,
        original: {},
        disabled: false,
        inherited: { 'thinktank.knowledge': 'EXPORT', 'thinktank.knowledge.download': 'READ' },
        dependencyHints: collectDependencyHints(grants),
      },
      global: { stubs: STUBS },
    })

    // 非菜单角标：数据范围 / 功能开关
    expect(wrapper.text()).toContain('数据范围')
    expect(wrapper.text()).toContain('功能开关')

    // 单独授权场景的角色继承提示
    expect(wrapper.text()).toContain('角色已有：可导出 · 可下载')

    // 跨模块依赖提示徽章，点击后高亮目标行
    const depChip = wrapper.find('.perm-dep-chip')
    expect(depChip.exists()).toBe(true)
    expect(depChip.text()).toContain('需选模板类型')
    await depChip.trigger('click')
    expect(wrapper.find('#perm-row-ai\\.category\\.policy').classes()).toContain('is-flash')
  })
})
