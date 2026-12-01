import { beforeEach, describe, expect, it, vi } from 'vitest'

const message = vi.hoisted(() => ({ success: vi.fn(), warning: vi.fn() }))
vi.mock('element-plus', () => ({ ElMessage: message }))

import { ApiRequestError } from '@/api/errors'
import { useBatchUpload } from './useBatchUpload'

function file(name: string): File {
  return { name, size: 10, lastModified: 1 } as File
}

function setup(upload: (f: File) => Promise<unknown>, ready = () => true) {
  const onUploaded = vi.fn()
  const onAllDone = vi.fn()
  const batch = useBatchUpload({ upload, ready, onUploaded, onAllDone })
  return { batch, onUploaded, onAllDone }
}

beforeEach(() => {
  message.success.mockReset()
  message.warning.mockReset()
})

describe('useBatchUpload', () => {
  it('没选文件、表单不通过时不发请求', async () => {
    const upload = vi.fn(() => Promise.resolve())
    const { batch } = setup(upload, () => false)
    await batch.submit()
    expect(message.warning).toHaveBeenCalledWith('请先选择需要上传的文件')
    batch.pick(file('a.pdf'))
    await batch.submit()
    expect(upload).not.toHaveBeenCalled()
  })

  it('全部成功：刷新列表并关对话框，按钮文字随个数变', async () => {
    const { batch, onUploaded, onAllDone } = setup(() => Promise.resolve())
    batch.pick(file('a.pdf'))
    expect(batch.multiple.value).toBe(false)
    expect(batch.submitText.value).toBe('确认上传')
    batch.pick(file('b.pdf'))
    expect(batch.multiple.value).toBe(true)
    expect(batch.submitText.value).toBe('上传 2 个文件')
    await batch.submit()
    expect(onUploaded).toHaveBeenCalledTimes(1)
    expect(onAllDone).toHaveBeenCalledTimes(1)
    expect(message.success).toHaveBeenCalledWith('已上传 2 个文件')
    expect(batch.unsavedKeys()).toEqual([])
  })

  it('有失败：刷新列表但不关，按钮改成重传失败的', async () => {
    const { batch, onUploaded, onAllDone } = setup(f =>
      f.name === 'bad.pdf'
        ? Promise.reject(new ApiRequestError({ status: 422, code: 'X', message: '不支持', requestId: null }))
        : Promise.resolve(),
    )
    batch.pick(file('ok.pdf'))
    batch.pick(file('bad.pdf'))
    await batch.submit()
    expect(onUploaded).toHaveBeenCalledTimes(1)
    expect(onAllDone).not.toHaveBeenCalled()
    expect(message.warning).toHaveBeenCalledWith('已上传 1 个，1 个失败，原因见文件列表')
    expect(batch.submitText.value).toBe('重传失败的 1 个')
    expect(batch.unsavedKeys()).toHaveLength(1)
  })

  it('单独重传成功但还有没传的：不关对话框', async () => {
    let lost = true
    const { batch, onAllDone } = setup(f =>
      f.name === 'lost.pdf' && lost
        ? Promise.reject(new ApiRequestError({ status: 0, code: 'TIMEOUT', message: '超时', requestId: null }))
        : Promise.resolve(),
    )
    batch.pick(file('lost.pdf'))
    await batch.submit()
    batch.pick(file('later.pdf'))
    lost = false
    await batch.retry(batch.items.value[0]!.key)
    expect(onAllDone).not.toHaveBeenCalled()
    await batch.submit()
    expect(onAllDone).toHaveBeenCalledTimes(1)
  })
})
