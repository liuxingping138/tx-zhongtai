// @vitest-environment happy-dom
import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { ComponentPublicInstance } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'

import type { InterpretationItem } from '@/api/policy'
import InterpretationList from './InterpretationList.vue'

const mockList = vi.fn<(params: Record<string, unknown>) => Promise<{ items: InterpretationItem[]; total: number }>>()
const mockGet = vi.fn<(id: string) => Promise<InterpretationItem>>()
const mockSetStatus = vi.fn<(ids: string[], status: string) => Promise<{ updated: number; unchanged: number }>>()
const mockOptions = vi.fn<(path: string) => Promise<{ options: object; ai_fields: string[] }>>()
const grants = new Set<string>()

vi.mock('@/api/policy', () => ({
  listInterpretations: (params: Record<string, unknown>) => mockList(params),
  getInterpretation: (id: string) => mockGet(id),
  setInterpretationsDataStatus: (ids: string[], status: string) => mockSetStatus(ids, status),
  importInterpretations: vi.fn(),
}))
vi.mock('@/api/filterOptions', () => ({
  fetchFilterOptions: (path: string) => mockOptions(path),
  searchFilterOptions: () => Promise.resolve({ items: [] }),
}))
vi.mock('@/stores/auth', () => ({
  useAuthStore: () => ({
    canFull: (res: string) => grants.has(res),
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
  setup: () => ({ clearSelection }),
  template: '<div />',
}
const BatchChoiceDialogStub = {
  props: { modelValue: Boolean, count: Number, submit: { type: Function, required: true } },
  emits: ['done', 'update:modelValue'],
  template: '<div class="status-stub" :data-open="modelValue" :data-count="count" />',
}
const RetagDialogStub = {
  props: { modelValue: Boolean, ids: { type: Array, default: () => [] }, defaultStep: String },
  emits: ['done', 'update:modelValue'],
  template: '<div class="retag-stub" :data-step="defaultStep" />',
}
const ElButtonStub = {
  emits: ['click'],
  template: '<button class="el-button" @click="$emit(\'click\')"><slot /></button>',
}

function row(id: string): InterpretationItem {
  return { id, policy_title: `政策${id}`, version: 1 } as unknown as InterpretationItem
}

async function mountPage() {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/policy/interpretations', component: { template: '<div />' } },
      { path: '/policy/interpretations/:id', name: 'policy-interpretation-review', component: { template: '<div />' } },
    ],
  })
  await router.push('/policy/interpretations')
  await router.isReady()
  const wrapper = mount(InterpretationList, {
    global: {
      plugins: [router],
      stubs: {
        ListPage: ListPageStub,
        BusinessTable: BusinessTableStub,
        BatchChoiceDialog: BatchChoiceDialogStub,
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

type Page = Awaited<ReturnType<typeof mountPage>>
const button = (wrapper: Page, text: string) => wrapper.findAll('.actions .el-button').find(b => b.text().includes(text))

async function check(wrapper: Page, ids: string[]) {
  emitFrom(wrapper.findComponent(BusinessTableStub), 'selection-change', ids.map(row))
  await flushPromises()
}

/** 从替身组件发事件：findComponent 找普通对象替身拿到的 vm 没有类型。 */
function emitFrom(target: { vm: unknown }, event: string, ...args: unknown[]): void {
  (target.vm as ComponentPublicInstance).$emit(event, ...args)
}

describe('InterpretationList.vue', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    grants.clear()
    grants.add('policy.interpretations').add('policy.base_tags').add('policy.ai_tagging')
    mockList.mockResolvedValue({ items: ['a', 'b', 'c'].map(row), total: 3 })
    mockGet.mockImplementation(id => Promise.resolve(row(id)))
    mockOptions.mockResolvedValue({ options: {}, ai_fields: [] })
  })

  it('批量改数据状态：按勾选的行提交，说清改了几条、几条原本就是', async () => {
    const wrapper = await mountPage()
    expect(button(wrapper, '批量改数据状态')).toBeUndefined()
    await check(wrapper, ['a', 'c'])
    await button(wrapper, '批量改数据状态')!.trigger('click')
    const dialog = wrapper.findComponent(BatchChoiceDialogStub)
    expect([dialog.attributes('data-open'), dialog.attributes('data-count')]).toEqual(['true', '2'])

    mockSetStatus.mockResolvedValue({ updated: 1, unchanged: 1 })
    const submit = dialog.props('submit') as (status: string) => Promise<{ message: string }>
    await expect(submit('人工验证')).resolves.toEqual({ message: '已改 1 条，1 条原本就是「人工验证」' })
    expect(mockSetStatus).toHaveBeenCalledWith(['a', 'c'], '人工验证')

    // 改完清掉勾选，列表和筛选候选值一起刷新（数据状态的候选值可能变了）
    mockList.mockClear()
    mockOptions.mockClear()
    emitFrom(dialog, 'done')
    await flushPromises()
    expect(clearSelection).toHaveBeenCalledOnce()
    expect(mockList).toHaveBeenCalledOnce()
    expect(mockOptions).toHaveBeenCalledWith('/policy/interpretations')
    expect(button(wrapper, '批量改数据状态')).toBeUndefined()
  })

  it('没有解读的管理档：不给批量改状态', async () => {
    grants.delete('policy.interpretations')
    const wrapper = await mountPage()
    await check(wrapper, ['a'])
    expect(button(wrapper, '批量改数据状态')).toBeUndefined()
    // 重新打标看的是基础标签和 AI 打标的管理档，不看解读的
    expect(button(wrapper, '重新打标')?.text()).toBe('重新打标（1）')
  })

  it('重新打标默认重新解读，触发后按勾的解读行轮询进度', async () => {
    vi.useFakeTimers()
    try {
      const wrapper = await mountPage()
      expect(wrapper.find('.retag-stub').attributes('data-step')).toBe('interpret')
      await check(wrapper, ['b'])
      emitFrom(wrapper.findComponent(RetagDialogStub), 'done', { queued: 1, triggered: true })
      await flushPromises()
      expect(mockGet).toHaveBeenCalledWith('b')
      expect(button(wrapper, '重新打标')?.text()).toBe('正在重新打标（0/1）…')
      wrapper.unmount()
    } finally {
      vi.useRealTimers()
    }
  })

  it('没有「政策AI打标」管理档就不给重新打标', async () => {
    grants.delete('policy.ai_tagging')
    const wrapper = await mountPage()
    await check(wrapper, ['a'])
    expect(button(wrapper, '重新打标')).toBeUndefined()
  })
})
