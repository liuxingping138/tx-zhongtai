import { ElMessage } from 'element-plus'
import { computed } from 'vue'

import { batchNotes, summaryText, useUploadQueue, type UploadSummary } from './useUploadQueue'

export interface BatchUploadOptions {
  /** 传一个文件；标签在发出那一刻从表单读，失败后改了标签再重传用的是新标签。 */
  upload: (file: File) => Promise<unknown>
  /** 发出前检查表单，不通过时自己提示并返回 false。 */
  ready?: () => boolean
  /** 这一轮有传成功的：刷新列表。 */
  onUploaded: () => void
  /** 列表里全部传完：标记已保存并关对话框。 */
  onAllDone: () => void
}

/** 智库三个库上传对话框共用：一批文件共用一套标签，逐个调单文件上传接口。 */
export function useBatchUpload(options: BatchUploadOptions) {
  const queue = useUploadQueue(options.upload)
  // el-upload 选多个文件时每个文件触发一次 on-change：拦下的说明合成一条提示
  const noteRejected = batchNotes(text => ElMessage.warning(text))

  function pick(file: File) {
    noteRejected(queue.add([file]))
  }

  function finish(summary: UploadSummary) {
    if (summary.done) options.onUploaded()
    if (summary.failed + summary.unknown) {
      ElMessage.warning(summaryText(summary))
      return
    }
    ElMessage.success(summaryText(summary))
    // 单独重传一个时列表里可能还有没传的，全部传完才关
    if (queue.items.value.every(i => i.status === 'done')) options.onAllDone()
  }

  async function submit() {
    if (!queue.items.value.length) {
      ElMessage.warning('请先选择需要上传的文件')
      return
    }
    if (!queue.sendable.value) {
      ElMessage.warning('没有待上传的文件；结果不明的请先刷新列表确认，再在文件列表里单独重传')
      return
    }
    if (options.ready && !options.ready()) return
    finish(await queue.start())
  }

  async function retry(key: string) {
    if (options.ready && !options.ready()) return
    finish(await queue.retry(key))
  }

  const submitText = computed(() => {
    const n = queue.sendable.value
    if (queue.counts.value.failed && !queue.counts.value.pending) return `重传失败的 ${n} 个`
    return n > 1 ? `上传 ${n} 个文件` : '确认上传'
  })

  /** 选了不止一个：名称类字段不能一个名字套给所有文件，各用自己的文件名。 */
  const multiple = computed(() => queue.items.value.length > 1)

  /** 未保存比对用：已上传的不算，关掉对话框不会丢它们。 */
  const unsavedKeys = () => queue.items.value.filter(i => i.status !== 'done').map(i => i.key)

  return {
    items: queue.items,
    uploading: queue.running,
    multiple,
    submitText,
    reset: queue.reset,
    remove: queue.remove,
    pick,
    submit,
    retry,
    unsavedKeys,
  }
}
