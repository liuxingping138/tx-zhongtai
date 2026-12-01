// @vitest-environment happy-dom
import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import type { GrantLevel } from '@/permissions/levels'
import type { ThinktankLibraryScope } from '@/permissions/thinktankScopes'
import ThinktankDataScopePanel from './ThinktankDataScopePanel.vue'

const LIBRARIES: ThinktankLibraryScope[] = [
  {
    code: 'thinktank.knowledge',
    name: '资料库',
    downloadCode: 'thinktank.knowledge.download',
    dimensions: [
      {
        code: 'thinktank.knowledge.file_type',
        name: '文件类型范围',
        modules: [
          { code: 'thinktank.file_type.product', name: '产品', levels: ['NONE', 'READ', 'EXPORT', 'MANAGE', 'FULL'], writes: ['编辑'] },
          { code: 'thinktank.file_type.notice', name: '通知', levels: ['NONE', 'READ', 'EXPORT', 'MANAGE', 'FULL'], writes: ['编辑'] },
        ],
      },
    ],
  },
]

const STUBS = {
  ElIcon: { template: '<span class="el-icon"><slot /></span>' },
  ElTooltip: { template: '<span><slot /></span>' },
  ElButton: {
    props: ['disabled'],
    template: '<button type="button" :disabled="disabled" @click="$emit(\'click\')"><slot /></button>',
  },
  ElInput: {
    props: ['modelValue', 'placeholder'],
    emits: ['update:modelValue'],
    template: '<input :value="modelValue" :placeholder="placeholder" @input="$emit(\'update:modelValue\', $event.target.value)" />',
  },
}

describe('ThinktankDataScopePanel', () => {
  it('quick-opens library when closed and syncs scope dimensions', async () => {
    const wrapper = mount(ThinktankDataScopePanel, {
      props: {
        libraries: LIBRARIES,
        modelValue: { 'thinktank.knowledge': 'NONE' },
        original: { 'thinktank.knowledge': 'NONE' },
        disabled: false,
      },
      global: { stubs: STUBS },
    })

    expect(wrapper.text()).toContain('尚未开通「资料库」菜单访问权限')
    // 不在数据权限页签重复放置下载原文件开关；点击一键开通默认以空范围进入正向勾选
    expect(wrapper.find('.tt-open-dl-check').exists()).toBe(false)
    const exportBtn = wrapper.findAll('button').find(b => b.text().includes('查看和导出'))!
    await exportBtn.trigger('click')
    expect(wrapper.emitted('update:modelValue')?.[0]?.[0]).toMatchObject({
      'thinktank.knowledge': 'EXPORT',
      'thinktank.file_type.product': 'NONE',
      'thinktank.file_type.notice': 'NONE',
    })
  })

  it('switches to custom card grid, respects menu cap, filters, and supports batch actions', async () => {
    const wrapper = mount(ThinktankDataScopePanel, {
      props: {
        libraries: LIBRARIES,
        modelValue: {
          'thinktank.knowledge': 'EXPORT',
          'thinktank.file_type.product': 'EXPORT',
          'thinktank.file_type.notice': 'READ',
        },
        original: {
          'thinktank.knowledge': 'EXPORT',
          'thinktank.file_type.product': 'EXPORT',
          'thinktank.file_type.notice': 'EXPORT',
        },
        disabled: false,
      },
      global: { stubs: STUBS },
    })

    // 自定义状态下直接呈现分级卡片网格，且不展示重复的下载开关；菜单档位（EXPORT）没有管理，「管」按钮被禁用
    expect(wrapper.find('.tt-dl-toggle').exists()).toBe(false)
    expect(wrapper.findAll('.tt-item-card')).toHaveLength(2)
    const manageBtn = wrapper.find('button[aria-label="产品 管理"]')
    expect((manageBtn.element as HTMLButtonElement).disabled).toBe(true)
    expect(wrapper.find('button[aria-label="产品 导出"]').attributes('aria-pressed')).toBe('true')

    // 单项取消导出 + 点击卡片左侧名称一键开关 + 顶栏「一键全部放行」
    await wrapper.find('button[aria-label="产品 导出"]').trigger('click')
    expect(wrapper.emitted('update:modelValue')?.[0]?.[0]).toMatchObject({
      'thinktank.file_type.product': 'READ',
    })
    await wrapper.findAll('.tt-item-card__name')[0]!.trigger('click')
    expect(wrapper.emitted('update:modelValue')?.[1]?.[0]).toMatchObject({
      'thinktank.file_type.product': 'NONE',
    })
    await wrapper.find('.tt-overview-action').trigger('click')
    expect(wrapper.emitted('update:modelValue')?.[2]?.[0]).toMatchObject({
      'thinktank.file_type.product': 'EXPORT',
      'thinktank.file_type.notice': 'EXPORT',
    })

    // 维度专属搜索与「仅看已修改」筛选
    await wrapper.find('.tt-dim-search').setValue('通知')
    expect(wrapper.findAll('.tt-item-card')).toHaveLength(1)
    await wrapper.find('.tt-dim-search').setValue('')
    await wrapper.find('.tt-dirty-toggle').trigger('click')
    expect(wrapper.findAll('.tt-item-card')).toHaveLength(1)
    expect(wrapper.find('.tt-item-card').text()).toContain('通知')

    // 批量清空按钮
    const clearAllBtn = wrapper.findAll('.tt-batch-btn').find(b => b.text() === '清空')!
    await clearAllBtn.trigger('click')
    const lastPayload = wrapper.emitted('update:modelValue')?.at(-1)?.[0]
    expect(lastPayload).toMatchObject({
      'thinktank.file_type.product': 'NONE',
      'thinktank.file_type.notice': 'NONE',
    })
  })

  const mountWith = (menu: GrantLevel, product: GrantLevel) =>
    mount(ThinktankDataScopePanel, {
      props: {
        libraries: LIBRARIES,
        modelValue: { 'thinktank.knowledge': menu, 'thinktank.file_type.product': product, 'thinktank.file_type.notice': 'READ' },
        original: { 'thinktank.knowledge': menu },
        disabled: false,
      },
      global: { stubs: STUBS },
    })
  const emittedProduct = (wrapper: ReturnType<typeof mountWith>) =>
    (wrapper.emitted('update:modelValue') ?? []).map(args => (args[0] as Record<string, string>)['thinktank.file_type.product'])
  const isDisabled = (wrapper: ReturnType<typeof mountWith>, selector: string) =>
    (wrapper.find(selector).element as HTMLButtonElement).disabled

  it('查、导、管是独立开关：点导出和点管理互不取消，取消查看清空', async () => {
    const full = mountWith('FULL', 'EXPORT')
    await full.find('button[aria-label="产品 管理"]').trigger('click')
    expect(emittedProduct(full)).toEqual(['FULL'])

    const both = mountWith('FULL', 'FULL')
    await both.find('button[aria-label="产品 导出"]').trigger('click')
    await both.find('button[aria-label="产品 查看"]').trigger('click')
    expect(emittedProduct(both)).toEqual(['MANAGE', 'NONE'])
  })

  it('菜单只有管理时「导」和带导出的批量按钮置灰，空着时点「管」自动补上查看', async () => {
    const manageOnly = mountWith('MANAGE', 'NONE')
    expect(isDisabled(manageOnly, 'button[aria-label="产品 导出"]')).toBe(true)
    await manageOnly.find('button[aria-label="产品 管理"]').trigger('click')
    expect(emittedProduct(manageOnly)).toEqual(['MANAGE'])
    const batch = (label: string) => manageOnly.findAll('.tt-batch-btn').find(b => b.text() === label)!
    expect((batch('查看和导出').element as HTMLButtonElement).disabled).toBe(true)
    expect((batch('全部权限').element as HTMLButtonElement).disabled).toBe(true)
    await batch('查看和管理').trigger('click')
    expect(manageOnly.emitted('update:modelValue')?.at(-1)?.[0]).toMatchObject({
      'thinktank.file_type.product': 'MANAGE',
      'thinktank.file_type.notice': 'MANAGE',
    })
  })

  it('未开通时可一键开通「查看和管理」', async () => {
    const wrapper = mount(ThinktankDataScopePanel, {
      props: { libraries: LIBRARIES, modelValue: {}, original: {}, disabled: false },
      global: { stubs: STUBS },
    })
    await wrapper.findAll('button').find(b => b.text().includes('查看和管理'))!.trigger('click')
    expect(wrapper.emitted('update:modelValue')?.[0]?.[0]).toMatchObject({ 'thinktank.knowledge': 'MANAGE' })
  })
})
