import { computed, markRaw, ref } from 'vue'

import { errorMessage, isApiError } from '@/api/errors'
import { UPLOAD_ACCEPT, uploadSizeError } from './options'

/** 一次批量最多选多少个。服务端同时只处理 3 个上传，出口 3～4 Mbps，再多一批要传很久，宁可分几批。 */
export const UPLOAD_BATCH_MAX = 50

/** 同时在传的个数。服务端三个库合计 3 个名额，留一个给别人，不让一个人的批量把名额占满。 */
export const UPLOAD_CONCURRENCY = 2

/**
 * pending 待传；uploading 在传；done 已建记录（不会再传，免得出重复资料）；failed 服务端明确拒了，可以改标签后重传；
 * unknown 超时、断网或网关 502/504：服务端可能已经建了记录，不自动重传，要人先刷新列表确认再单独点重传。
 */
export type UploadStatus = 'pending' | 'uploading' | 'done' | 'failed' | 'unknown'

export interface UploadQueueItem {
  key: string
  file: File
  status: UploadStatus
  error: string
}

export interface UploadSummary {
  done: number
  failed: number
  unknown: number
}

const ACCEPTED_SUFFIXES = new Set(UPLOAD_ACCEPT.split(',').map(s => s.trim().toLowerCase()))

function fileKey(file: File): string {
  return `${file.name}\u0000${file.size}\u0000${file.lastModified}`
}

/** 不支持的类型、超过 50MB 返回提示，可以收返回空串。服务端照样校验。 */
export function rejectReason(file: File): string {
  const dot = file.name.lastIndexOf('.')
  const suffix = dot >= 0 ? file.name.slice(dot).toLowerCase() : ''
  if (!ACCEPTED_SUFFIXES.has(suffix)) return '仅支持 PDF、Word、Excel、PPT、TXT、CSV、MD 文件'
  return uploadSizeError(file)
}

/** 请求有没有到服务端、结果说不准：超时、断网、网关超时。 */
export function isOutcomeUnknown(error: unknown): boolean {
  if (!isApiError(error)) return true
  return error.status === 0 || error.status === 502 || error.status === 504
}

/** 一批结束后的一句话结果；有失败或结果不明的要人看文件列表。 */
export function summaryText(summary: UploadSummary): string {
  if (!summary.failed && !summary.unknown) return summary.done > 1 ? `已上传 ${summary.done} 个文件` : '上传成功'
  const parts = summary.failed ? [`${summary.failed} 个失败`] : []
  if (summary.unknown) parts.push(`${summary.unknown} 个结果不明`)
  const head = summary.done ? `已上传 ${summary.done} 个，` : ''
  return `${head}${parts.join('、')}，原因见文件列表`
}

/** 同一轮里陆续来的说明合成一条再交给 show：一次拖进二十个不合格的文件只弹一条，最多列出前三个。 */
export function batchNotes(show: (text: string) => void): (notes: readonly string[]) => void {
  let pending: string[] = []
  return notes => {
    if (!notes.length) return
    if (!pending.length) {
      setTimeout(() => {
        const unique = [...new Set(pending)]
        pending = []
        show(unique.length > 3 ? `${unique.slice(0, 3).join('；')}；等 ${unique.length} 个文件没有加入` : unique.join('；'))
      })
    }
    pending.push(...notes)
  }
}

export function useUploadQueue(upload: (file: File) => Promise<unknown>) {
  const items = ref<UploadQueueItem[]>([])
  const running = ref(false)

  const counts = computed(() => {
    const out: Record<UploadStatus, number> = { pending: 0, uploading: 0, done: 0, failed: 0, unknown: 0 }
    for (const item of items.value) out[item.status] += 1
    return out
  })
  /** 点「上传」会传的：待传和服务端明确拒了的。结果不明的不算，要人单独确认。 */
  const sendable = computed(() => counts.value.pending + counts.value.failed)

  /** 加入文件，返回被拦下的说明（每条带文件名）。同一个文件（名称、大小、修改时间都一样）不重复加。 */
  function add(files: readonly File[]): string[] {
    const notes: string[] = []
    const known = new Set(items.value.map(i => i.key))
    for (const file of files) {
      const key = fileKey(file)
      if (known.has(key)) continue
      const reason = rejectReason(file)
      if (reason) {
        notes.push(`${file.name}：${reason}`)
        continue
      }
      if (items.value.length >= UPLOAD_BATCH_MAX) {
        notes.push(`一次最多 ${UPLOAD_BATCH_MAX} 个文件，${file.name} 及之后的没有加入，请分批上传`)
        break
      }
      known.add(key)
      // File 不能进响应式代理：代理过的对象过不了 FormData.append 的类型检查
      items.value.push({ key, file: markRaw(file), status: 'pending', error: '' })
    }
    return notes
  }

  function remove(key: string): void {
    if (running.value) return
    items.value = items.value.filter(i => i.key !== key || i.status === 'uploading')
  }

  function reset(): void {
    items.value = []
  }

  async function sendOne(item: UploadQueueItem): Promise<void> {
    item.status = 'uploading'
    item.error = ''
    try {
      await upload(item.file)
      item.status = 'done'
    } catch (error) {
      item.error = errorMessage(error, '上传失败')
      item.status = isOutcomeUnknown(error) ? 'unknown' : 'failed'
    }
  }

  async function runAll(targets: UploadQueueItem[]): Promise<UploadSummary> {
    running.value = true
    try {
      let next = 0
      const lane = async () => {
        while (next < targets.length) {
          const item = targets[next++]!
          await sendOne(item)
        }
      }
      await Promise.all(Array.from({ length: Math.min(UPLOAD_CONCURRENCY, targets.length) }, lane))
    } finally {
      running.value = false
    }
    return { done: targets.filter(i => i.status === 'done').length, failed: counts.value.failed, unknown: counts.value.unknown }
  }

  /** 传待传和失败的；已建记录的、结果不明的都不碰。 */
  function start(): Promise<UploadSummary> {
    return runAll(items.value.filter(i => i.status === 'pending' || i.status === 'failed'))
  }

  /** 人确认过列表里没有它之后，单独重传一个结果不明的。 */
  function retry(key: string): Promise<UploadSummary> {
    return runAll(items.value.filter(i => i.key === key && i.status === 'unknown'))
  }

  return { items, running, counts, sendable, add, remove, reset, start, retry }
}
