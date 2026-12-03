// @vitest-environment happy-dom
import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { ComponentPublicInstance } from 'vue'
import { createMemoryHistory, createRouter, type Router } from 'vue-router'

import type { UserItem } from '@/api/types'
import UserList from './UserList.vue'

type Params = Record<string, unknown>
const mockListUsers = vi.fn<(params: Params) => Promise<{ items: UserItem[]; total: number }>>()
const mockUpdateUser = vi.fn<(id: string, body: Params) => Promise<unknown>>()
const mockConfirm = vi.fn<() => Promise<unknown>>()
const grants = new Set<string>()
const messages = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() }))

vi.mock('@/api/system', async (importOriginal) => ({
  ...await importOriginal<typeof import('@/api/system')>(),
  listUsers: (params: Params) => mockListUsers(params),
  listAllRoles: () => Promise.resolve([]),
  updateUser: (id: string, body: Params) => mockUpdateUser(id, body),
}))
vi.mock('@/api/departments', async (importOriginal) => ({
  ...await importOriginal<typeof import('@/api/departments')>(),
  listDepartmentOptions: () => Promise.resolve({ items: [] }),
}))
vi.mock('@/stores/auth', () => ({
  useAuthStore: () => ({
    canFull: (res: string) => grants.has(`${res}:manage`),
    canRead: (res: string) => grants.has(`${res}:read`) || grants.has(`${res}:manage`),
    canExport: () => false,
  }),
}))
vi.mock('element-plus', () => ({
  ElMessage: messages,
  ElMessageBox: { confirm: () => mockConfirm() },
}))

const ListPageStub = {
  template: '<div><div class="summary"><slot name="summary" /></div><div class="actions"><slot name="actions" /></div><slot name="filters" /><slot /></div>',
}
const FilterBarStub = {
  emits: ['search', 'reset'],
  template: '<div><slot /><slot name="advanced" /><button class="search" @click="$emit(\'search\')" /></div>',
}
const UserTableStub = {
  props: { users: { type: Array, default: () => [] } },
  emits: ['toggle', 'open'],
  template: '<div class="user-table" />',
}
const PasswordOnceStub = {
  props: { modelValue: Boolean, password: String, username: String },
  template: '<div class="once" :data-open="modelValue" :data-password="password" />',
}
const CreateDrawerStub = { props: { modelValue: Boolean }, emits: ['created'], template: '<div />' }
const ElButtonStub = { emits: ['click'], template: '<button class="el-button" @click="$emit(\'click\')"><slot /></button>' }
const ElInputStub = {
  props: { modelValue: { type: String, default: '' } },
  emits: ['update:modelValue'],
  template: '<input class="keyword" :value="modelValue" @input="$emit(\'update:modelValue\', $event.target.value)" />',
}

function user(overrides: Partial<UserItem> = {}): UserItem {
  return { id: 'u1', username: 'zhang', display_name: '张三', status: 'active', version: 2, ...overrides } as UserItem
}

let router: Router

async function mountPage() {
  router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/system/users', component: { template: '<div />' } },
      { path: '/system/users/:id', component: { template: '<div />' } },
    ],
  })
  await router.push('/system/users')
  await router.isReady()
  const wrapper = mount(UserList, {
    global: {
      plugins: [router],
      stubs: {
        ListPage: ListPageStub,
        FilterBar: FilterBarStub,
        UserTable: UserTableStub,
        UserCreateDrawer: CreateDrawerStub,
        PasswordOnceDialog: PasswordOnceStub,
        ImportButton: true,
        ExportButton: true,
        'el-button': ElButtonStub,
        'el-input': ElInputStub,
        'el-form-item': { template: '<div><slot /></div>' },
        'el-select': true,
        'el-tree-select': true,
        'el-option': true,
      },
    },
  })
  await flushPromises()
  return wrapper
}

type Page = Awaited<ReturnType<typeof mountPage>>
const listCalls = () => mockListUsers.mock.calls.map(([params]) => params).filter(params => params.page_size !== 1)
const button = (wrapper: Page, text: string) => wrapper.findAll('.el-button').find(b => b.text().includes(text))

/** 从替身组件发事件：findComponent 找普通对象替身拿到的 vm 没有类型。 */
function emitFrom(target: { vm: unknown }, event: string, ...args: unknown[]): void {
  (target.vm as ComponentPublicInstance).$emit(event, ...args)
}

describe('UserList.vue', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    grants.clear()
    grants.add('system.users:manage').add('system.permissions:manage').add('system.roles:read')
    // page_size = 1 的是「还没分配角色的有几个」
    mockListUsers.mockImplementation(params =>
      Promise.resolve(params.page_size === 1 ? { items: [], total: 4 } : { items: [user()], total: 1 }))
    mockConfirm.mockResolvedValue(undefined)
  })

  it('能分配角色的人看到「还没分配角色」的提示，点一下只看这些人', async () => {
    const wrapper = await mountPage()
    expect(wrapper.find('.summary').text()).toContain('有 4 个账号还没分配角色')
    mockListUsers.mockClear()
    await button(wrapper, '只看这些')!.trigger('click')
    await flushPromises()
    expect(listCalls()).toEqual([expect.objectContaining({ role_id: ['none'], page: 1 })])
  })

  it('不能分配角色的人不查待分配人数，也没有提示；没有用户管理档就没有「新增用户」', async () => {
    grants.clear()
    grants.add('system.users:read')
    const wrapper = await mountPage()
    expect(mockListUsers.mock.calls.some(([params]) => params.page_size === 1)).toBe(false)
    expect(wrapper.find('.summary').text()).toBe('')
    expect(button(wrapper, '新增用户')).toBeUndefined()
  })

  it('关键词可能是电话、邮箱：按它查询，但不写进地址栏', async () => {
    const wrapper = await mountPage()
    await wrapper.find('input.keyword').setValue(' 13800000000 ')
    mockListUsers.mockClear()
    await wrapper.find('button.search').trigger('click')
    await flushPromises()
    expect(listCalls()).toEqual([expect.objectContaining({ keyword: '13800000000' })])
    expect(JSON.stringify(router.currentRoute.value.query)).not.toContain('13800000000')
  })

  it('停用要先确认，带上版本号；失败只提示、不刷新', async () => {
    const wrapper = await mountPage()
    mockListUsers.mockClear()
    mockUpdateUser.mockResolvedValue({})
    emitFrom(wrapper.findComponent(UserTableStub), 'toggle', user())
    await flushPromises()
    expect(mockUpdateUser).toHaveBeenCalledWith('u1', { status: 'disabled', version: 2 })
    expect(messages.success).toHaveBeenCalledWith('已停用')
    expect(listCalls()).toHaveLength(1)

    mockListUsers.mockClear()
    mockUpdateUser.mockRejectedValue(new Error('用户已被其他人修改'))
    emitFrom(wrapper.findComponent(UserTableStub), 'toggle', user({ status: 'disabled' }))
    await flushPromises()
    expect(messages.error).toHaveBeenCalledWith('用户已被其他人修改')
    expect(listCalls()).toHaveLength(0)

    mockConfirm.mockRejectedValue('cancel')
    mockUpdateUser.mockClear()
    emitFrom(wrapper.findComponent(UserTableStub), 'toggle', user())
    await flushPromises()
    expect(mockUpdateUser).not.toHaveBeenCalled()
  })

  it('新建账号后初始密码只弹一次，列表刷新', async () => {
    const wrapper = await mountPage()
    mockListUsers.mockClear()
    emitFrom(wrapper.findComponent(CreateDrawerStub), 'created', { username: 'li', temporaryPassword: 'Tmp#2026' })
    await flushPromises()
    const once = wrapper.find('.once')
    expect([once.attributes('data-open'), once.attributes('data-password')]).toEqual(['true', 'Tmp#2026'])
    expect(listCalls()).toHaveLength(1)
  })
})
