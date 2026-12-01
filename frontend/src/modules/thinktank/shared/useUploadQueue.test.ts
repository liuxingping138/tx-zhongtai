import { afterEach, describe, expect, it, vi } from 'vitest'

import { ApiRequestError } from '@/api/errors'
import {
  batchNotes,
  isOutcomeUnknown,
  rejectReason,
  summaryText,
  UPLOAD_BATCH_MAX,
  UPLOAD_CONCURRENCY,
  useUploadQueue,
} from './useUploadQueue'

function file(name: string, size = 10, lastModified = 1): File {
  return { name, size, lastModified } as File
}

function apiError(status: number, code = 'X'): ApiRequestError {
  return new ApiRequestError({ status, code, message: `错误${status}`, requestId: null })
}

describe('rejectReason', () => {
  it('收支持的类型，后缀不分大小写', () => {
    expect(rejectReason(file('a.PDF'))).toBe('')
    expect(rejectReason(file('b.docx'))).toBe('')
  })

  it('拦下不支持的类型和超过 50MB 的', () => {
    expect(rejectReason(file('a.exe'))).toContain('仅支持')
    expect(rejectReason(file('noext'))).toContain('仅支持')
    expect(rejectReason(file('a.pdf', 51 * 1024 * 1024))).toContain('50MB')
  })
})

describe('isOutcomeUnknown', () => {
  it('超时、断网、网关超时算结果不明，服务端明确拒了的不算', () => {
    expect(isOutcomeUnknown(apiError(0, 'TIMEOUT'))).toBe(true)
    expect(isOutcomeUnknown(apiError(504))).toBe(true)
    expect(isOutcomeUnknown(apiError(502))).toBe(true)
    expect(isOutcomeUnknown(new Error('x'))).toBe(true)
    expect(isOutcomeUnknown(apiError(422))).toBe(false)
    expect(isOutcomeUnknown(apiError(403))).toBe(false)
    expect(isOutcomeUnknown(apiError(503))).toBe(false)
  })
})

describe('useUploadQueue', () => {
  it('同一个文件不重复加，不合格的不加并给出说明', () => {
    const q = useUploadQueue(async () => {})
    const notes = q.add([file('a.pdf'), file('a.pdf'), file('b.exe'), file('a.pdf', 10, 2)])
    expect(q.items.value.map(i => i.file.name)).toEqual(['a.pdf', 'a.pdf'])
    expect(notes).toEqual([expect.stringContaining('b.exe')])
  })

  it(`一次最多 ${UPLOAD_BATCH_MAX} 个`, () => {
    const q = useUploadQueue(async () => {})
    const notes = q.add(Array.from({ length: UPLOAD_BATCH_MAX + 2 }, (_, i) => file(`${i}.pdf`)))
    expect(q.items.value).toHaveLength(UPLOAD_BATCH_MAX)
    expect(notes).toHaveLength(1)
  })

  it('同时最多传两个，成功、失败、结果不明分开记', async () => {
    let inFlight = 0
    let peak = 0
    const outcomes: Record<string, () => void> = {
      'ok.pdf': () => {},
      'bad.pdf': () => { throw apiError(422) },
      'lost.pdf': () => { throw apiError(0, 'TIMEOUT') },
    }
    const q = useUploadQueue(async (f: File) => {
      inFlight += 1
      peak = Math.max(peak, inFlight)
      await new Promise(resolve => setTimeout(resolve, 1))
      inFlight -= 1
      outcomes[f.name]!()
    })
    q.add([file('ok.pdf'), file('bad.pdf'), file('lost.pdf')])
    const summary = await q.start()
    expect(peak).toBe(UPLOAD_CONCURRENCY)
    expect(summary).toEqual({ done: 1, failed: 1, unknown: 1 })
    expect(q.items.value.map(i => i.status)).toEqual(['done', 'failed', 'unknown'])
    expect(q.items.value[1]!.error).toBe('错误422')
    expect(q.running.value).toBe(false)
  })

  it('再点上传只传失败和新加的，已上传、结果不明的不再传', async () => {
    const sent: string[] = []
    let fail = true
    const q = useUploadQueue((f: File) => {
      sent.push(f.name)
      if (f.name === 'bad.pdf' && fail) return Promise.reject(apiError(422))
      if (f.name === 'lost.pdf') return Promise.reject(apiError(504))
      return Promise.resolve()
    })
    q.add([file('ok.pdf'), file('bad.pdf'), file('lost.pdf')])
    await q.start()
    expect(q.sendable.value).toBe(1)
    sent.length = 0
    fail = false
    q.add([file('new.pdf')])
    const summary = await q.start()
    expect(sent.sort()).toEqual(['bad.pdf', 'new.pdf'])
    expect(summary).toEqual({ done: 2, failed: 0, unknown: 1 })
  })

  it('结果不明的只有单独重传才会再传', async () => {
    const sent: string[] = []
    let lost = true
    const q = useUploadQueue((f: File) => {
      sent.push(f.name)
      return lost ? Promise.reject(apiError(0, 'NETWORK_ERROR')) : Promise.resolve()
    })
    q.add([file('a.pdf')])
    await q.start()
    lost = false
    sent.length = 0
    await q.retry(q.items.value[0]!.key)
    expect(sent).toEqual(['a.pdf'])
    expect(q.items.value[0]!.status).toBe('done')
  })

  it('传的过程中不能移除', async () => {
    let release!: () => void
    const q = useUploadQueue(() => new Promise<void>(resolve => { release = resolve }))
    q.add([file('a.pdf')])
    const running = q.start()
    q.remove(q.items.value[0]!.key)
    expect(q.items.value).toHaveLength(1)
    release()
    await running
    q.add([file('b.pdf')])
    q.remove(q.items.value[1]!.key)
    expect(q.items.value.map(i => i.file.name)).toEqual(['a.pdf'])
  })
})

describe('summaryText', () => {
  it('全部成功、部分失败、结果不明分别说明', () => {
    expect(summaryText({ done: 1, failed: 0, unknown: 0 })).toBe('上传成功')
    expect(summaryText({ done: 3, failed: 0, unknown: 0 })).toBe('已上传 3 个文件')
    expect(summaryText({ done: 2, failed: 1, unknown: 1 })).toBe('已上传 2 个，1 个失败、1 个结果不明，原因见文件列表')
    expect(summaryText({ done: 0, failed: 0, unknown: 2 })).toBe('2 个结果不明，原因见文件列表')
  })
})

describe('batchNotes', () => {
  afterEach(() => { vi.useRealTimers() })

  it('同一轮的说明合成一条，超过三个只列前三个', () => {
    vi.useFakeTimers()
    const show = vi.fn()
    const note = batchNotes(show)
    note([])
    for (let i = 0; i < 5; i++) note([`f${i}：不支持`])
    expect(show).not.toHaveBeenCalled()
    vi.runAllTimers()
    expect(show).toHaveBeenCalledTimes(1)
    expect(show.mock.calls[0]![0]).toBe('f0：不支持；f1：不支持；f2：不支持；等 5 个文件没有加入')
    note(['x：不支持'])
    vi.runAllTimers()
    expect(show).toHaveBeenLastCalledWith('x：不支持')
  })
})
