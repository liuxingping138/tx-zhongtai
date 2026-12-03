// @vitest-environment happy-dom
import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { ComponentPublicInstance } from 'vue'
import { createMemoryHistory, createRouter, type Router } from 'vue-router'

import { PROPOSAL_LIBRARY } from '../proposals/library'
import { REPORT_LIBRARY } from '../reports/library'
import LibraryPreview from './LibraryPreview.vue'

const mocks = vi.hoisted(() => ({
  previewReport: vi.fn(),
  previewProposal: vi.fn(),
  updateProposal: vi.fn(),
  deleteProposal: vi.fn(),
  confirm: vi.fn(),
}))

vi.mock('@/api/thinktank', async (importOriginal) => ({
  ...await importOriginal<typeof import('@/api/thinktank')>(),
  previewReport: mocks.previewReport,
  previewProposal: mocks.previewProposal,
  updateProposal: mocks.updateProposal,
  deleteProposal: mocks.deleteProposal,
}))
vi.mock('@/api/filterOptions', () => ({ fetchFilterOptions: () => Promise.resolve({ options: {} }) }))
vi.mock('@/stores/auth', () => ({ useAuthStore: () => ({ user: { id: 'u1', display_name: '张三' } }) }))
vi.mock('element-plus', () => ({
  ElMessage: { success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn(() => ({ close: vi.fn() })) },
  ElMessageBox: { confirm: mocks.confirm },
}))

const SummaryStub = {
  props: ['title', 'auditModule', 'extraTag', 'facts'],
  emits: ['delete'],
  template: '<div class="summary" :data-title="title" :data-audit="auditModule" :data-tag="extraTag?.label ?? \'\'" />',
}
const MetaStub = {
  props: ['item', 'displayRow', 'multiKeys', 'save', 'validate', 'specsBySection'],
  setup: () => ({ confirmDiscard: () => Promise.resolve(true), startEdit: vi.fn() }),
  template: '<div class="meta" />',
}
const ViewerStub = { props: ['fileName'], template: '<div class="viewer" :data-file="fileName" />' }

let router: Router

function payload(item: Record<string, unknown>) {
  return { item: { file_suffix: 'PDF', updated_at: '', file_size_bytes: 1, can_edit: true, ...item }, preview: { mode: 'summary', has_binary: false, content_text: '摘要' } }
}

async function mountPreview(config: typeof REPORT_LIBRARY | typeof PROPOSAL_LIBRARY, id: string) {
  const page = { template: '<div />' }
  router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: config.path, component: page }, { path: `${config.path}/:id`, component: page }],
  })
  await router.push(`${config.path}/${id}`)
  await router.isReady()
  const wrapper = mount(LibraryPreview, {
    props: { config: config as never }, // 泛型组件按 ThinktankBaseItem 推断，两个库的配置直接传
    global: {
      plugins: [router],
      stubs: {
        ThinktankSummaryCard: SummaryStub,
        ThinktankMetaCard: MetaStub,
        KnowledgeDocViewer: ViewerStub,
        ThinktankLogsDrawer: true,
        DetailSkeleton: true,
        'el-icon': true,
        'el-button': true,
        'el-alert': true,
      },
    },
  })
  await flushPromises()
  return wrapper
}

describe('LibraryPreview.vue', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mocks.previewReport.mockResolvedValue(payload({ id: 'r1', report_name: '年度报告', report_type: '' }))
    mocks.previewProposal.mockResolvedValue(
      payload({ id: 'p1', proposal_name: '智慧园区方案', proposal_type: '', result_status: '中标', version: 3 }),
    )
    mocks.confirm.mockResolvedValue(undefined)
    mocks.deleteProposal.mockResolvedValue({ deleted: true })
  })

  it('报告库：名称、审计模块、类型显示都取自己的字段，没有结果标签', async () => {
    const wrapper = await mountPreview(REPORT_LIBRARY, 'r1')
    expect(mocks.previewReport).toHaveBeenCalledWith('r1')
    expect(wrapper.find('.summary').attributes()).toMatchObject({ 'data-title': '年度报告', 'data-audit': 'thinktank.reports', 'data-tag': '' })
    expect(wrapper.find('.viewer').attributes('data-file')).toBe('年度报告')
    const meta = wrapper.findComponent(MetaStub)
    expect(meta.props('displayRow')).toMatchObject({ report_type: '未定义' })
    expect(meta.props('multiKeys')).toEqual(['industry_tags'])
    expect(wrapper.text()).toContain('返回报告库')
  })

  it('方案库：带中标结果标签，保存走方案的更新接口，删除后回方案库列表', async () => {
    const wrapper = await mountPreview(PROPOSAL_LIBRARY, 'p1')
    expect(wrapper.find('.summary').attributes('data-tag')).toBe('中标')

    const save = wrapper.findComponent(MetaStub).props('save') as (id: string, body: object) => Promise<unknown>
    await save('p1', { version: 3, owner_name: '李四' })
    expect(mocks.updateProposal).toHaveBeenCalledWith('p1', { version: 3, owner_name: '李四' })
    const validate = wrapper.findComponent(MetaStub).props('validate') as (v: object) => Record<string, string>
    expect(validate({ proposal_name: '' })).toEqual({ proposal_name: '请填写方案名称' })

    ;(wrapper.findComponent(SummaryStub).vm as ComponentPublicInstance).$emit('delete')
    await flushPromises()
    expect(mocks.confirm.mock.calls[0]![0]).toContain('「智慧园区方案」')
    expect(mocks.deleteProposal).toHaveBeenCalledWith('p1')
    expect(router.currentRoute.value.path).toBe('/thinktank/proposals')
  })
})
