// @vitest-environment happy-dom
import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { ComponentPublicInstance } from 'vue'
import { createMemoryHistory, createRouter, type Router } from 'vue-router'

import type { PromptTemplate } from '@/api/ai'
import { ApiRequestError } from '@/api/errors'
import PromptEditorPage from './PromptEditorPage.vue'

type Payload = Record<string, unknown>
const mockEditorData = vi.fn<(id?: string) => Promise<unknown>>()
const mockUpdate = vi.fn<(id: string, payload: Payload) => Promise<PromptTemplate>>()
const mockCreate = vi.fn<(payload: Payload) => Promise<PromptTemplate>>()
const grants = new Set<string>()
const messages = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn(), warning: vi.fn() }))

vi.mock('@/api/ai', async (importOriginal) => ({
  ...await importOriginal<typeof import('@/api/ai')>(),
  promptEditorData: (id?: string) => mockEditorData(id),
  updatePrompt: (id: string, payload: Payload) => mockUpdate(id, payload),
  createPrompt: (payload: Payload) => mockCreate(payload),
}))
vi.mock('@/stores/auth', () => ({
  useAuthStore: () => ({ canFull: (res: string) => grants.has(res), canExport: () => false, canRead: () => true }),
}))
vi.mock('element-plus', () => ({
  ElMessage: Object.assign(vi.fn(), messages),
  ElMessageBox: { confirm: vi.fn(() => Promise.resolve()) },
}))

const HeaderStub = {
  props: { title: String, dirty: Boolean, saving: Boolean, canEdit: Boolean, template: Object },
  emits: ['save', 'update:title'],
  setup: () => ({ focusTitle: vi.fn() }),
  template: '<header class="header-stub" :data-dirty="dirty" :data-can-edit="canEdit" />',
}
const EditorStub = {
  props: { modelValue: String },
  emits: ['update:modelValue', 'save'],
  setup: () => ({ focus: vi.fn() }),
  template: '<textarea class="editor-stub" :value="modelValue" />',
}

function template(overrides: Partial<PromptTemplate> = {}): PromptTemplate {
  return {
    id: 't1',
    title: '客户画像',
    category: 'customer',
    editable: true,
    content: '原提示词',
    output_fields: '画像',
    model_id: 'm1',
    code_table: '',
    code_name: '',
    release: null,
    sample: null,
    version: 3,
    ...overrides,
  } as PromptTemplate
}

const EDITOR = {
  models: [{ id: 'm1', name: '模型', available: true, web_search: false }],
  categories: [{ code: 'customer', name: '客户', editable: true }],
  code_tables: [],
}

let router: Router

async function mountPage(path: string) {
  router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/ai/prompts', name: 'ai-prompts', component: { template: '<div />' } },
      { path: '/ai/prompts/:id', name: 'ai-prompt-edit', component: { template: '<div />' } },
      { path: '/403', name: 'forbidden', component: { template: '<div />' } },
    ],
  })
  await router.push(path)
  await router.isReady()
  const wrapper = mount(PromptEditorPage, {
    global: {
      plugins: [router],
      stubs: {
        PromptEditorHeader: HeaderStub,
        PromptEditor: EditorStub,
        PromptSettings: true,
        OutputFieldsDock: true,
        TestPanel: true,
        ReleaseDrawer: true,
        DetailSkeleton: true,
        'el-alert': true,
        'el-button': true,
      },
    },
  })
  await flushPromises()
  return wrapper
}

type Page = Awaited<ReturnType<typeof mountPage>>
const header = (wrapper: Page) => wrapper.findComponent(HeaderStub)
const typeContent = async (wrapper: Page, text: string) => {
  emitFrom(wrapper.findComponent(EditorStub), 'update:modelValue', text)
  await flushPromises()
}

/** 从替身组件发事件：findComponent 找普通对象替身拿到的 vm 没有类型。 */
function emitFrom(target: { vm: unknown }, event: string, ...args: unknown[]): void {
  (target.vm as ComponentPublicInstance).$emit(event, ...args)
}

describe('PromptEditorPage.vue', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    grants.clear()
    grants.add('ai.prompts')
    mockEditorData.mockResolvedValue({ ...EDITOR, item: template() })
  })

  it('保存带上打开时的版本号；保存成功后不再算「未保存」', async () => {
    const wrapper = await mountPage('/ai/prompts/t1')
    expect(header(wrapper).attributes('data-dirty')).toBe('false')
    await typeContent(wrapper, '新提示词')
    expect(header(wrapper).attributes('data-dirty')).toBe('true')

    mockUpdate.mockResolvedValue(template({ content: '新提示词', version: 4 }))
    emitFrom(header(wrapper), 'save')
    await flushPromises()
    expect(mockUpdate).toHaveBeenCalledWith('t1', expect.objectContaining({ content: '新提示词', version: 3 }))
    expect(header(wrapper).attributes('data-dirty')).toBe('false')
    expect(messages.success).toHaveBeenCalledWith('模板已保存')
  })

  it('别人先保存过（409）：提示冲突，改的内容留在页面上、仍算未保存', async () => {
    const wrapper = await mountPage('/ai/prompts/t1')
    await typeContent(wrapper, '我的改动')
    mockUpdate.mockRejectedValue(
      new ApiRequestError({ status: 409, code: 'VERSION_CONFLICT', message: '模板已被其他人修改，请刷新后重试', requestId: null }),
    )
    emitFrom(header(wrapper), 'save')
    await flushPromises()
    expect(messages.error).toHaveBeenCalledWith('模板已被其他人修改，请刷新后重试')
    expect(wrapper.find('.editor-stub').element).toHaveProperty('value', '我的改动')
    expect(header(wrapper).attributes('data-dirty')).toBe('true')
  })

  it('保存请求在路上时又改了内容：新改的不被服务端返回的旧内容冲掉，仍算未保存', async () => {
    const wrapper = await mountPage('/ai/prompts/t1')
    await typeContent(wrapper, '第一版')
    let resolve: (value: PromptTemplate) => void = () => undefined
    mockUpdate.mockReturnValue(new Promise(done => { resolve = done }))
    emitFrom(header(wrapper), 'save')
    await flushPromises()
    await typeContent(wrapper, '第二版')
    resolve(template({ content: '第一版', version: 4 }))
    await flushPromises()
    expect(wrapper.find('.editor-stub').element).toHaveProperty('value', '第二版')
    expect(header(wrapper).attributes('data-dirty')).toBe('true')

    // 下一次保存用服务端返回的新版本号，不会自己撞自己
    mockUpdate.mockResolvedValue(template({ content: '第二版', version: 5 }))
    emitFrom(header(wrapper), 'save')
    await flushPromises()
    expect(mockUpdate).toHaveBeenLastCalledWith('t1', expect.objectContaining({ content: '第二版', version: 4 }))
  })

  it('新建：先要名字；存好后地址换成这个模板的', async () => {
    mockEditorData.mockResolvedValue({ ...EDITOR, item: null })
    const wrapper = await mountPage('/ai/prompts/new')
    emitFrom(header(wrapper), 'save')
    await flushPromises()
    expect(mockCreate).not.toHaveBeenCalled()
    expect(messages.warning).toHaveBeenCalled()

    emitFrom(header(wrapper), 'update:title', '新模板')
    mockCreate.mockResolvedValue(template({ id: 't9', title: '新模板', version: 1 }))
    emitFrom(header(wrapper), 'save')
    await flushPromises()
    expect(mockCreate).toHaveBeenCalledWith(expect.objectContaining({ title: '新模板', category: 'customer', version: undefined }))
    expect(router.currentRoute.value.fullPath).toBe('/ai/prompts/t9')
  })

  it('没有提示词管理档：新建页直接去无权限页，已有模板只读', async () => {
    grants.clear()
    await mountPage('/ai/prompts/new')
    expect(router.currentRoute.value.name).toBe('forbidden')
    expect(mockEditorData).not.toHaveBeenCalled()

    const wrapper = await mountPage('/ai/prompts/t1')
    expect(header(wrapper).attributes('data-can-edit')).toBe('false')
    emitFrom(header(wrapper), 'save')
    await flushPromises()
    expect(mockUpdate).not.toHaveBeenCalled()
  })
})
