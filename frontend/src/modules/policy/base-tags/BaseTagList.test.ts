// @vitest-environment happy-dom
import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { ComponentPublicInstance } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'

import type { BaseTagItem } from '@/api/policy'
import BaseTagList from './BaseTagList.vue'

const mockList = vi.fn<(params: Record<string, unknown>) => Promise<{ items: BaseTagItem[]; total: number }>>()
const mockGet = vi.fn<(id: string) => Promise<BaseTagItem>>()
const grants = new Set<string>()

vi.mock('@/api/policy', () => ({
  listBaseTags: (params: Record<string, unknown>) => mockList(params),
  getBaseTag: (id: string) => mockGet(id),
  importBaseTags: vi.fn(),
}))
vi.mock('@/api/codebook', () => ({ importAfterAreaResolve: vi.fn() }))
vi.mock('@/api/filterOptions', () => ({
  fetchFilterOptions: () => Promise.resolve({ options: {}, ai_fields: [] }),
  searchFilterOptions: () => Promise.resolve({ items: [] }),
}))
vi.mock('@/stores/auth', () => ({
  useAuthStore: () => ({
    canFull: (res: string) => grants.has(`${res}:manage`),
    canRead: () => true,
    canExport: () => false,
  }),
}))
vi.mock('element-plus', () => ({
  ElMessage: { success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() },
}))

const clearSelection = vi.fn()

const ListPageStub = {
  template: '<div><div class="actions"><slot name="actions" /></div><slot name="filters" /><slot /></div>',
}
const BusinessTableStub = {
  props: { items: { type: Array, default: () => [] }, detailRoute: { type: Function, required: true } },
  emits: ['selection-change'],
  setup() {
    return { clearSelection }
  },
  template: '<div class="table-stub" />',
}
const RetagDialogStub = {
  props: { modelValue: Boolean, ids: { type: Array, default: () => [] } },
  emits: ['done', 'update:modelValue'],
  template: '<div class="retag-stub" :data-open="modelValue" :data-ids="ids.join(\',\')" />',
}
const ElButtonStub = {
  props: { loading: Boolean },
  emits: ['click'],
  template: '<button class="el-button" @click="$emit(\'click\')"><slot /></button>',
}

function row(id: string): BaseTagItem {
  return { id, policy_name: `政策${id}`, version: 1 } as unknown as BaseTagItem
}

async function mountPage(path = '/policy/base-tags') {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/policy/base-tags', name: 'policy-base-tags', component: { template: '<div />' } },
      { path: '/policy/base-tags/:id', name: 'policy-base-tag-review', component: { template: '<div />' } },
    ],
  })
  await router.push(path)
  await router.isReady()
  const wrapper = mount(BaseTagList, {
    global: {
      plugins: [router],
      stubs: {
        ListPage: ListPageStub,
        BusinessTable: BusinessTableStub,
        RetagDialog: RetagDialogStub,
        FilterBar: true,
        ColumnPicker: true,
        ImportButton: true,
        ExportButton: true,
        AuditLogButton: true,
        'el-button': ElButtonStub,
      },
    },
  })
  await flushPromises()
  return wrapper
}

const retagButton = (wrapper: Awaited<ReturnType<typeof mountPage>>) =>
  wrapper.findAll('.actions .el-button').find(button => button.text().includes('重新打标'))

/** 从替身组件发事件：findComponent 找普通对象替身拿到的 vm 没有类型。 */
function emitFrom(target: { vm: unknown }, event: string, ...args: unknown[]): void {
  (target.vm as ComponentPublicInstance).$emit(event, ...args)
}

describe('BaseTagList.vue', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    grants.clear()
    grants.add('policy.base_tags:manage').add('policy.ai_tagging:manage')
    mockList.mockResolvedValue({ items: [row('a'), row('b'), row('c')], total: 3 })
    mockGet.mockImplementation(id => Promise.resolve(row(id)))
  })

  it('勾选了才出现「重新打标」，按钮上写勾了几条', async () => {
    const wrapper = await mountPage()
    expect(retagButton(wrapper)).toBeUndefined()
    emitFrom(wrapper.findComponent(BusinessTableStub), 'selection-change', [row('a'), row('b')])
    await flushPromises()
    expect(retagButton(wrapper)?.text()).toBe('重新打标（2）')
    await retagButton(wrapper)!.trigger('click')
    const dialog = wrapper.find('.retag-stub')
    expect([dialog.attributes('data-open'), dialog.attributes('data-ids')]).toEqual(['true', 'a,b'])
  })

  it('重打要花钱：没有「政策AI打标」管理档就不给按钮', async () => {
    grants.delete('policy.ai_tagging:manage')
    const wrapper = await mountPage()
    emitFrom(wrapper.findComponent(BusinessTableStub), 'selection-change', [row('a')])
    await flushPromises()
    expect(retagButton(wrapper)).toBeUndefined()
  })

  it('已触发执行的：清掉勾选，按勾的那几条轮询进度', async () => {
    vi.useFakeTimers()
    try {
      const wrapper = await mountPage()
      emitFrom(wrapper.findComponent(BusinessTableStub), 'selection-change', [row('a'), row('c')])
      await flushPromises()
      mockList.mockClear()
      emitFrom(wrapper.findComponent(RetagDialogStub), 'done', { queued: 2, triggered: true })
      await flushPromises()
      expect(clearSelection).toHaveBeenCalledOnce()
      expect(mockGet.mock.calls.map(([id]) => id).sort()).toEqual(['a', 'c'])
      expect(mockList).toHaveBeenCalledOnce()
      expect(retagButton(wrapper)?.text()).toBe('正在重新打标（0/2）…')
      wrapper.unmount()
    } finally {
      vi.useRealTimers()
    }
  })

  it('只放进待办、没触发执行的：刷新列表，不轮询', async () => {
    const wrapper = await mountPage()
    emitFrom(wrapper.findComponent(BusinessTableStub), 'selection-change', [row('a')])
    mockList.mockClear()
    emitFrom(wrapper.findComponent(RetagDialogStub), 'done', { queued: 1, triggered: false })
    await flushPromises()
    expect(mockList).toHaveBeenCalledOnce()
    expect(mockGet).not.toHaveBeenCalled()
    expect(retagButton(wrapper)).toBeUndefined()
  })

  it('进核对页带上已生效的筛选和这条在结果里的位置，那边才能翻上一条、下一条', async () => {
    const wrapper = await mountPage('/policy/base-tags?page=2&page_size=50&province_name=北京市')
    expect(mockList).toHaveBeenCalledWith(expect.objectContaining({ page: 2, page_size: 50, province_name: ['北京市'] }))
    const detailRoute = wrapper.findComponent(BusinessTableStub).props('detailRoute') as (r: BaseTagItem, i: number) => unknown
    expect(detailRoute(row('b'), 3)).toEqual({
      name: 'policy-base-tag-review',
      params: { id: 'b' },
      query: { province_name: ['北京市'], pos: '53', ps: '50' },
    })
  })
})
