// @vitest-environment happy-dom
import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { ComponentPublicInstance } from 'vue'

import { PROPOSAL_LIBRARY } from '../proposals/library'
import { REPORT_LIBRARY } from '../reports/library'
import LibraryUploadDialog from './LibraryUploadDialog.vue'

const mocks = vi.hoisted(() => ({
  uploadReport: vi.fn<(file: File, metadata: Record<string, string>) => Promise<unknown>>(),
  uploadProposal: vi.fn<(file: File, metadata: Record<string, string>) => Promise<unknown>>(),
  warning: vi.fn(),
  success: vi.fn(),
}))

vi.mock('@/api/thinktank', async (importOriginal) => ({
  ...await importOriginal<typeof import('@/api/thinktank')>(),
  uploadReportFile: mocks.uploadReport,
  uploadProposalFile: mocks.uploadProposal,
}))
vi.mock('element-plus', () => ({
  ElMessage: { warning: mocks.warning, success: mocks.success, error: vi.fn() },
  ElMessageBox: { confirm: vi.fn(() => Promise.resolve()) },
}))

const BatchFieldStub = { props: ['items', 'running', 'titleLabel'], emits: ['pick'], template: '<div class="batch" :data-label="titleLabel" />' }
const DialogStub = { props: ['modelValue', 'title'], template: '<div class="dialog" :data-title="title"><slot /><slot name="footer" /></div>' }
const ColStub = { template: '<div class="col"><slot /></div>' }
const ItemStub = { props: ['label'], template: '<label class="item" :data-label="label"><slot /></label>' }
const InputStub = {
  props: ['modelValue', 'disabled', 'placeholder'],
  emits: ['update:modelValue'],
  template: '<input class="input" :value="modelValue" :disabled="disabled" :placeholder="placeholder" @input="$emit(\'update:modelValue\', $event.target.value)" />',
}
const SelectStub = {
  props: ['modelValue', 'placeholder', 'multiple'],
  emits: ['update:modelValue'],
  template: '<div class="select" :data-placeholder="placeholder" :data-multiple="multiple"><slot /></div>',
}
const ButtonStub = { emits: ['click'], template: '<button class="btn" @click="$emit(\'click\')"><slot /></button>' }

function mountDialog(config: typeof REPORT_LIBRARY | typeof PROPOSAL_LIBRARY) {
  return mount(LibraryUploadDialog, {
    props: { modelValue: true, config: config as never },
    global: {
      stubs: {
        BatchUploadField: BatchFieldStub,
        'el-dialog': DialogStub,
        'el-form': { template: '<form><slot /></form>' },
        'el-row': { template: '<div><slot /></div>' },
        'el-col': ColStub,
        'el-form-item': ItemStub,
        'el-input': InputStub,
        'el-select': SelectStub,
        'el-option': true,
        'el-date-picker': true,
        'el-button': ButtonStub,
      },
    },
  })
}

type Dialog = ReturnType<typeof mountDialog>
const field = (wrapper: Dialog, label: string) => wrapper.find(`.item[data-label="${label}"]`)
const pick = (wrapper: Dialog, name: string) => {
  (wrapper.findComponent(BatchFieldStub).vm as ComponentPublicInstance).$emit('pick', new File(['x'], name, { type: 'application/pdf' }))
}
const submit = async (wrapper: Dialog) => {
  const buttons = wrapper.findAll('.btn')
  await buttons[buttons.length - 1]!.trigger('click')
  await flushPromises()
}

describe('LibraryUploadDialog.vue', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mocks.uploadReport.mockResolvedValue({ id: 'r1' })
    mocks.uploadProposal.mockResolvedValue({ id: 'p1' })
  })

  async function openTags(wrapper: ReturnType<typeof mountDialog>) {
    await wrapper.find('.upload-tags-toggle__btn').trigger('click')
  }

  it.each([
    [REPORT_LIBRARY, '上传报告库文件', '报告名称', ['所属项目', '交付部门', '是否临时支撑', '交付日期', '核心结论摘要']],
    [PROPOSAL_LIBRARY, '上传方案库文件', '方案名称', ['商机来源', '招标方式', '投标截止日期', '报价(万元)', '结果', '方案核心卖点摘要']],
  ])('默认折叠标签区，展开后字段就是标签编辑那一套：%#', async (config, title, nameLabel, labels) => {
    const wrapper = mountDialog(config)
    expect(wrapper.find('.dialog').attributes('data-title')).toBe(title)
    expect(wrapper.find('.batch').attributes('data-label')).toBe(nameLabel)
    expect(wrapper.find('.upload-tags-form').exists()).toBe(false)
    await openTags(wrapper)
    for (const label of [nameLabel, ...labels]) expect(field(wrapper, label).exists(), label).toBe(true)
    // 类型留空归入未定义；行业可多选
    const typeLabel = config === REPORT_LIBRARY ? '报告类型' : '方案类型'
    expect(field(wrapper, typeLabel).find('.select').attributes('data-placeholder')).toBe('留空则归入未定义')
    expect(field(wrapper, '行业赛道标签').find('.select').attributes('data-placeholder')).toBe('可多选')
  })

  it('不展开标签也能直接上传', async () => {
    const wrapper = mountDialog(REPORT_LIBRARY)
    pick(wrapper, '快速上传.pdf')
    await submit(wrapper)
    expect(mocks.uploadReport).toHaveBeenCalledOnce()
    const [file, metadata] = mocks.uploadReport.mock.calls[0]!
    expect(file.name).toBe('快速上传.pdf')
    expect(metadata.report_name).toBe('')
  })

  it('一个文件：标签随文件发出，多选的行业按 | 拼成一列', async () => {
    const wrapper = mountDialog(REPORT_LIBRARY)
    await openTags(wrapper)
    pick(wrapper, '行业研究.pdf')
    await field(wrapper, '报告名称').find('input').setValue(' 年度报告 ')
    await field(wrapper, '所属项目').find('input').setValue('项目甲')
    const industries = wrapper.findAllComponents(SelectStub).find(select => select.props('placeholder') === '可多选')!
    ;(industries.vm as ComponentPublicInstance).$emit('update:modelValue', ['党政', '教育'])
    await submit(wrapper)
    expect(mocks.uploadReport).toHaveBeenCalledOnce()
    const [file, metadata] = mocks.uploadReport.mock.calls[0]!
    expect(file.name).toBe('行业研究.pdf')
    expect(metadata).toMatchObject({ report_name: '年度报告', project_name: '项目甲', industry_tags: '党政|教育', remark: '' })
    expect(wrapper.emitted('uploaded')).toBeTruthy()
  })

  it('多个文件：名称框清空并禁用，各用各的文件名', async () => {
    const wrapper = mountDialog(PROPOSAL_LIBRARY)
    await openTags(wrapper)
    await field(wrapper, '方案名称').find('input').setValue('会被清掉')
    pick(wrapper, 'a.pdf')
    pick(wrapper, 'b.pdf')
    await flushPromises()
    const name = field(wrapper, '方案名称').find('input')
    expect([name.element.value, name.attributes('disabled')]).toEqual(['', ''])
    await submit(wrapper)
    expect(mocks.uploadProposal).toHaveBeenCalledTimes(2)
    expect(mocks.uploadProposal.mock.calls.map(([, metadata]) => metadata.proposal_name)).toEqual(['', ''])
  })

  it('名称以外校验不过就不发：摘要超过 100 字', async () => {
    const wrapper = mountDialog(REPORT_LIBRARY)
    await openTags(wrapper)
    pick(wrapper, 'a.pdf')
    await field(wrapper, '核心结论摘要').find('input').setValue('字'.repeat(101))
    await submit(wrapper)
    expect(mocks.warning).toHaveBeenCalledWith('核心结论摘要不能超过 100 字')
    expect(mocks.uploadReport).not.toHaveBeenCalled()
  })
})
