// @vitest-environment happy-dom
import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { h, type Component } from 'vue'

import type { WhitelistUser } from '@/api/ipWhitelist'
import IpWhitelistFormDialog from './IpWhitelistFormDialog.vue'

const mocks = vi.hoisted(() => ({
  searchWhitelistUsers: vi.fn<(keyword: string) => Promise<{ items: WhitelistUser[] }>>(),
  createIpWhitelist: vi.fn(),
  updateIpWhitelist: vi.fn(),
}))

vi.mock('@/api/ipWhitelist', () => mocks)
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
    ariaLabel: String,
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

const user = (id: string, name: string): WhitelistUser => ({ id, username: id, display_name: name })

function mountDialog() {
  return mount(IpWhitelistFormDialog, {
    props: {
      modelValue: true,
      item: null,
      maxDays: 30,
    },
    global: {
      stubs: {
        'el-dialog': ElDialogStub,
        'el-form': { template: '<form><slot /></form>' },
        'el-form-item': { template: '<div><slot /></div>' },
        'el-select': ElSelectStub,
        'el-option': ElOptionStub,
        'el-input': true,
        'el-input-number': true,
        'el-radio-group': true,
        'el-radio-button': true,
        'el-date-picker': true,
        'el-button': true,
        'el-alert': { props: ['title'], template: '<div class="alert-stub">{{ title }}</div>' },
      },
    },
  })
}

beforeEach(() => {
  vi.clearAllMocks()
})

describe('IpWhitelistFormDialog 远程用户搜索竞态防护', () => {
  it('忽略乱序返回的旧请求，且旧请求结束时不提前关闭 loading', async () => {
    const first = deferred<{ items: WhitelistUser[] }>()
    const second = deferred<{ items: WhitelistUser[] }>()
    mocks.searchWhitelistUsers
      .mockReturnValueOnce(first.promise)
      .mockReturnValueOnce(second.promise)

    const wrapper = mountDialog()
    const select = wrapper.findComponent(ElSelectStub)
    const remoteSearch = select.props('remoteMethod') as (keyword: string) => Promise<void>

    const p1 = remoteSearch('张')
    const p2 = remoteSearch('张三')
    await flushPromises()
    expect(select.props('loading')).toBe(true)

    // 旧请求先返回：结果被忽略，loading 保持为 true
    first.resolve({ items: [user('u-old', '旧结果')] })
    await p1
    await flushPromises()
    expect(select.props('loading')).toBe(true)
    expect(wrapper.findAll('.option-stub').map(n => n.attributes('data-value'))).toEqual([])

    // 新请求返回：更新选项并关闭 loading
    second.resolve({ items: [user('u-new', '张三')] })
    await p2
    await flushPromises()
    expect(select.props('loading')).toBe(false)
    expect(wrapper.findAll('.option-stub').map(n => n.attributes('data-value'))).toEqual(['u-new'])
  })

  it('新请求先完成后，迟到的旧请求成功或失败都不会覆盖新结果', async () => {
    const first = deferred<{ items: WhitelistUser[] }>()
    const second = deferred<{ items: WhitelistUser[] }>()
    mocks.searchWhitelistUsers
      .mockReturnValueOnce(first.promise)
      .mockReturnValueOnce(second.promise)

    const wrapper = mountDialog()
    const remoteSearch = wrapper.findComponent(ElSelectStub).props('remoteMethod') as (keyword: string) => Promise<void>

    const p1 = remoteSearch('a')
    const p2 = remoteSearch('ab')

    second.resolve({ items: [user('u-new', '最新')] })
    await p2
    await flushPromises()
    expect(wrapper.findAll('.option-stub').map(n => n.attributes('data-value'))).toEqual(['u-new'])

    first.reject(new Error('stale timeout'))
    await p1
    await flushPromises()
    expect(wrapper.findAll('.option-stub').map(n => n.attributes('data-value'))).toEqual(['u-new'])
    expect(wrapper.find('.alert-stub').exists()).toBe(false)
  })
})
