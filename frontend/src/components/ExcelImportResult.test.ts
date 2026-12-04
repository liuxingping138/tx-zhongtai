// @vitest-environment happy-dom
import { mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it } from 'vitest'
import { h, toRaw, type Component, type ComponentPublicInstance } from 'vue'

import { clearImportResult, importResultUi, reportImportResult } from '@/api/excelImport'
import ExcelImportResult from './ExcelImportResult.vue'

const ElDialogStub: Component = {
  props: { modelValue: Boolean },
  emits: ['update:modelValue', 'closed'],
  setup(props, { slots }) {
    return () => (props.modelValue ? h('div', { class: 'dialog' }, [slots.default?.(), slots.footer?.()]) : null)
  },
}

beforeEach(() => {
  clearImportResult()
})

describe('ExcelImportResult.vue', () => {
  it('弹窗关闭后清空缓存的导入结果与报告文件', () => {
    const blob = new Blob(['passwords'])
    reportImportResult(
      { inserted: 1, updated: 0, skipped: 0, total: 1, report_blob: blob, report_filename: '初始密码.xlsx' },
      '跳过.xlsx',
    )
    const wrapper = mount(ExcelImportResult, {
      global: {
        stubs: {
          'el-dialog': ElDialogStub,
          'el-icon': true,
          'el-button': true,
        },
      },
    })

    // 弹窗仍处于打开状态时，即使收到旧动画的 closed 事件也不误清
    ;(wrapper.findComponent(ElDialogStub).vm as ComponentPublicInstance).$emit('closed')
    expect(toRaw(importResultUi.result?.report_blob)).toBe(blob)

    // 弹窗关闭后触发 closed：清空 result 与 filename
    importResultUi.visible = false
    ;(wrapper.findComponent(ElDialogStub).vm as ComponentPublicInstance).$emit('closed')
    expect(importResultUi.result).toBeNull()
    expect(importResultUi.filename).toBe('')
  })
})
