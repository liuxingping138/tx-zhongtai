// @vitest-environment happy-dom
import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'

import type { DocPeekPayload, RankedDocItem } from '@/api/thinktankStats'

const peek = vi.hoisted(() => vi.fn<(library: string, id: string) => Promise<DocPeekPayload>>())
const push = vi.hoisted(() => vi.fn())
vi.mock('@/api/thinktankStats', () => ({ getThinktankDocPeek: peek }))
vi.mock('vue-router', () => ({ useRouter: () => ({ push }) }))
vi.mock('element-plus', () => ({ ElMessage: { error: vi.fn() } }))

import ThinktankDocPeekDrawer from './ThinktankDocPeekDrawer.vue'

function doc(id: string, downloads: number): RankedDocItem {
  return {
    id, library: 'knowledge', library_label: '资料库', title: `文档${id}`, category: '产品', industry: '', dept: '',
    file_suffix: 'PDF', file_size_bytes: 1, file_size_display: '1 B', uploader: '', uploaded_at: '', is_defined: true,
    downloads, previews: 0, favorites: 0,
  }
}

function deferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>((done) => { resolve = done })
  return { promise, resolve }
}

const stubs = {
  'el-drawer': { template: '<div><slot /><slot name="footer" /></div>' },
  'el-button': { template: '<button @click="$emit(\'click\')"><slot /></button>', emits: ['click'] },
  'el-tag': { template: '<span><slot /></span>' },
}

describe('ThinktankDocPeekDrawer', () => {
  it('先点的文档晚回来，不盖掉现在这篇，「打开预览」也去现在这篇', async () => {
    const first = deferred<DocPeekPayload>()
    const second = deferred<DocPeekPayload>()
    peek.mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise)
    const wrapper = mount(ThinktankDocPeekDrawer, {
      props: { modelValue: false, target: null },
      global: { stubs, directives: { loading: {} } },
    })
    // 页面上的用法：先点文档 a 打开抽屉，没等它回来又点了文档 b
    await wrapper.setProps({ target: doc('a', 1), modelValue: true })
    await flushPromises()
    await wrapper.setProps({ target: doc('b', 2) })
    await flushPromises()
    expect(peek).toHaveBeenCalledTimes(2)

    second.resolve({ document: doc('b', 222), recent_logs: [] })
    await flushPromises()
    first.resolve({ document: doc('a', 111), recent_logs: [] })
    await flushPromises()

    expect(wrapper.text()).toContain('222')
    expect(wrapper.text()).not.toContain('111')
    const open = wrapper.findAll('button').find(button => button.text().includes('预览'))
    await open?.trigger('click')
    expect(push).toHaveBeenCalledWith(expect.objectContaining({ params: { id: 'b' } }))
  })
})
