// @vitest-environment happy-dom
import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { ComponentPublicInstance } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'

import { PROPOSAL_LIBRARY } from '../proposals/library'
import { REPORT_LIBRARY } from '../reports/library'
import LibraryList from './LibraryList.vue'

const mocks = vi.hoisted(() => ({
  listReports: vi.fn(),
  listProposals: vi.fn(),
  deleteReport: vi.fn(),
  exportUndefinedProposals: vi.fn(),
  downloadBlob: vi.fn(),
  confirm: vi.fn(),
  success: vi.fn(),
  error: vi.fn(),
}))

vi.mock('@/api/thinktank', async (importOriginal) => ({
  ...await importOriginal<typeof import('@/api/thinktank')>(),
  listReports: mocks.listReports,
  listProposals: mocks.listProposals,
  deleteReport: mocks.deleteReport,
  exportUndefinedProposals: mocks.exportUndefinedProposals,
}))
vi.mock('@/api/download', () => ({ downloadBlob: mocks.downloadBlob, downloadFile: vi.fn() }))
vi.mock('@/api/filterOptions', () => ({
  fetchFilterOptions: () => Promise.resolve({ options: {} }),
  searchFilterOptions: () => Promise.resolve({ items: [] }),
}))
vi.mock('@/stores/auth', () => ({
  useAuthStore: () => ({ canFull: () => true, canExport: () => true, canRead: () => true }),
}))
vi.mock('element-plus', () => ({
  ElMessage: { success: mocks.success, error: mocks.error, warning: vi.fn(), info: vi.fn(() => ({ close: vi.fn() })) },
  ElMessageBox: { confirm: mocks.confirm },
}))

const ListPageStub = {
  props: ['title', 'hint'],
  template: '<div class="page" :data-title="title" :data-hint="hint"><slot name="actions" /><slot name="filters" /><slot /></div>',
}
// 只渲染第一行：类型列的插槽、行内操作
const TableStub = {
  props: ['items', 'titleKey', 'detailRoute', 'detailTitle'],
  template: `<div class="table" :data-title-key="titleKey" :data-detail-title="detailTitle">
    <template v-if="items.length">
      <slot :name="'cell-' + (items[0].report_type !== undefined ? 'report_type' : 'proposal_type')" :row="items[0]" />
      <slot name="row-actions" :row="items[0]" :index="0" />
    </template>
  </div>`,
}
const RowActionsStub = { props: ['title', 'itemNoun', 'detailTo'], emits: ['delete'], template: '<div class="row-actions" :data-title="title" />' }
const ButtonStub = { emits: ['click'], template: '<button class="btn" @click="$emit(\'click\')"><slot /></button>' }

function blob() {
  return { data: new Blob(['x']), headers: {} }
}

async function mountList(config: typeof REPORT_LIBRARY | typeof PROPOSAL_LIBRARY) {
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/:p(.*)*', component: { template: '<div />' } }] })
  await router.push(config.path)
  await router.isReady()
  const wrapper = mount(LibraryList, {
    props: { config: config as never }, // 泛型组件按 ThinktankBaseItem 推断，两个库的配置直接传
    global: {
      plugins: [router],
      stubs: {
        ListPage: ListPageStub,
        BusinessTable: TableStub,
        ThinktankRowActions: RowActionsStub,
        LibraryUploadDialog: true,
        ThinktankLogsDrawer: true,
        ThinktankBatchToolbar: true,
        FilterBar: true,
        ColumnPicker: true,
        ImportButton: true,
        ExportButton: true,
        AuditLogButton: true,
        'el-button': ButtonStub,
        'el-tag': { template: '<span class="tag"><slot /></span>' },
        'el-icon': true,
      },
    },
  })
  await flushPromises()
  return wrapper
}

describe('LibraryList.vue', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mocks.listReports.mockResolvedValue({ items: [{ id: 'r1', report_name: '年度报告', report_type: '' }], total: 1 })
    mocks.listProposals.mockResolvedValue({ items: [{ id: 'p1', proposal_name: '智慧园区方案', proposal_type: '解决方案' }], total: 1 })
    mocks.confirm.mockResolvedValue(undefined)
    mocks.deleteReport.mockResolvedValue({ deleted: true })
    mocks.exportUndefinedProposals.mockResolvedValue(blob())
  })

  it('每个库按自己的筛选字段查，标题、类型列、行内操作用自己的名称', async () => {
    const reports = await mountList(REPORT_LIBRARY)
    expect(mocks.listReports).toHaveBeenCalledWith(expect.objectContaining({ project_name: [], is_temp_support: [], page: 1 }))
    expect(reports.find('.page').attributes('data-title')).toBe('报告库')
    expect(reports.find('.table').attributes()).toMatchObject({ 'data-title-key': 'report_name', 'data-detail-title': '报告详情' })
    expect(reports.find('.tag').text()).toBe('未定义')
    expect(reports.find('.row-actions').attributes('data-title')).toBe('年度报告')

    const proposals = await mountList(PROPOSAL_LIBRARY)
    expect(mocks.listProposals).toHaveBeenCalledWith(expect.objectContaining({ bidding_method: [], result_status: [] }))
    expect(proposals.find('.page').attributes('data-title')).toBe('方案库')
    expect(proposals.find('.tag').text()).toBe('解决方案')
    expect(proposals.findComponent(RowActionsStub).props('detailTo')).toMatchObject({ path: '/thinktank/proposals/p1' })
  })

  it('删除先确认（带名称），调这个库的删除接口后刷新', async () => {
    const wrapper = await mountList(REPORT_LIBRARY)
    mocks.listReports.mockClear()
    ;(wrapper.findComponent(RowActionsStub).vm as ComponentPublicInstance).$emit('delete')
    await flushPromises()
    expect(mocks.confirm.mock.calls[0]![0]).toContain('「年度报告」')
    expect(mocks.deleteReport).toHaveBeenCalledWith('r1')
    expect(mocks.listReports).toHaveBeenCalledOnce()
  })

  it('导出未定义数据用这个库的接口和文件名', async () => {
    const wrapper = await mountList(PROPOSAL_LIBRARY)
    await wrapper.findAll('.btn').find(button => button.text().includes('导出未定义数据'))!.trigger('click')
    await flushPromises()
    expect(mocks.exportUndefinedProposals).toHaveBeenCalledOnce()
    expect(mocks.downloadBlob.mock.calls[0]![1]).toBe('方案库未定义数据.xlsx')
  })
})
