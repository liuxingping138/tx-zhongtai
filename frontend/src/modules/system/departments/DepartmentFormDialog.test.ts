// @vitest-environment happy-dom
import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { h, type Component } from 'vue'

import type { DepartmentLeader } from '@/api/departments'
import DepartmentFormDialog from './DepartmentFormDialog.vue'

const mocks = vi.hoisted(() => ({
  searchDepartmentLeaders: vi.fn<(keyword: string) => Promise<{ items: DepartmentLeader[] }>>(),
  createDepartment: vi.fn(),
  updateDepartment: vi.fn(),
}))

vi.mock('@/api/departments', () => mocks)
vi.mock('vue-router', () => ({ onBeforeRouteLeave: vi.fn() }))
vi.mock('element-plus', () => ({
  ElMessage: { success: vi.fn(), error: vi.fn() },
  ElMessageBox: { confirm: vi.fn(() => Promise.resolve()) },
}))

interface Deferred<T> {
  promise: Promise<T>
  resolve: (value: T) => void
  reject: (reason?: unknown) => void
}

function deferred<T>(): Deferred<T> {
  let resolve!: (value: T) => void
  let reject!: (reason?: unknown) => void
  const promise = new Promise<T>((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

const ElDialogStub: Component = {
  props: { modelValue: Boolean },
  emits: ['update:modelValue'],
  setup(_, { slots }) {
    return () => h('div', [slots.default?.(), slots.footer?.()])
  },
}

const ElSelectStub: Component = {
  props: {
    modelValue: String,
    remoteMethod: Function,
    loading: Boolean,
  },
  setup(props: { loading?: boolean }, { slots }) {
    return () => h('div', { class: 'select-stub', 'data-loading': String(Boolean(props.loading)) }, slots.default?.())
  },
}

const ElOptionStub: Component = {
  props: { label: String, value: String },
  setup(props: { label?: string; value?: string }) {
    return () => h('span', { class: 'option-stub', 'data-value': props.value ?? '' }, props.label ?? '')
  },
}

const leader = (id: string, name: string): DepartmentLeader => ({
  id,
  username: id,
  display_name: name,
  status: 'active',
})

function mountDialog() {
  return mount(DepartmentFormDialog, {
    props: {
      modelValue: true,
      item: null,
      departments: [],
    },
    global: {
      stubs: {
        'el-dialog': ElDialogStub,
        'el-form': { template: '<form><slot /></form>' },
        'el-form-item': { template: '<div><slot /></div>' },
        'el-select': ElSelectStub,
        'el-option': ElOptionStub,
        'el-tree-select': true,
        'el-input': true,
        'el-input-number': true,
        'el-radio-group': true,
        'el-radio-button': true,
        'el-button': true,
        'el-alert': { props: ['title'], template: '<div class="alert-stub">{{ title }}</div>' },
      },
    },
  })
}

beforeEach(() => {
  vi.clearAllMocks()
})

describe('DepartmentFormDialog 远程负责人搜索竞态防护', () => {
  it('忽略乱序返回的旧请求，且旧请求结束时不提前关闭 loading', async () => {
    const first = deferred<{ items: DepartmentLeader[] }>()
    const second = deferred<{ items: DepartmentLeader[] }>()
    mocks.searchDepartmentLeaders
      .mockReturnValueOnce(first.promise)
      .mockReturnValueOnce(second.promise)

    const wrapper = mountDialog()
    const select = wrapper.findComponent(ElSelectStub)
    const remoteSearch = select.props('remoteMethod') as (keyword: string) => Promise<void>

    const p1 = remoteSearch('李')
    const p2 = remoteSearch('李四')
    await flushPromises()
    expect(select.props('loading')).toBe(true)

    first.resolve({ items: [leader('u-old', '旧负责人')] })
    await p1
    await flushPromises()
    expect(select.props('loading')).toBe(true)
    expect(wrapper.findAll('.option-stub').map(n => n.attributes('data-value'))).toEqual([])

    second.resolve({ items: [leader('u-new', '李四')] })
    await p2
    await flushPromises()
    expect(select.props('loading')).toBe(false)
    expect(wrapper.findAll('.option-stub').map(n => n.attributes('data-value'))).toEqual(['u-new'])
  })

  it('新请求先完成后，迟到的旧请求失败不会覆盖新结果或弹出错误', async () => {
    const first = deferred<{ items: DepartmentLeader[] }>()
    const second = deferred<{ items: DepartmentLeader[] }>()
    mocks.searchDepartmentLeaders
      .mockReturnValueOnce(first.promise)
      .mockReturnValueOnce(second.promise)

    const wrapper = mountDialog()
    const remoteSearch = wrapper.findComponent(ElSelectStub).props('remoteMethod') as (keyword: string) => Promise<void>

    const p1 = remoteSearch('x')
    const p2 = remoteSearch('xy')

    second.resolve({ items: [leader('u-new', '最新负责人')] })
    await p2
    await flushPromises()
    expect(wrapper.findAll('.option-stub').map(n => n.attributes('data-value'))).toEqual(['u-new'])

    first.reject(new Error('stale failure'))
    await p1
    await flushPromises()
    expect(wrapper.findAll('.option-stub').map(n => n.attributes('data-value'))).toEqual(['u-new'])
    expect(wrapper.find('.alert-stub').exists()).toBe(false)
  })
})
