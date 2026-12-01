<script setup lang="ts">
import { UploadFilled } from '@element-plus/icons-vue'
import type { UploadFile } from 'element-plus'

import { UPLOAD_ACCEPT } from './options'
import { UPLOAD_BATCH_MAX, type UploadQueueItem, type UploadStatus } from './useUploadQueue'

defineProps<{
  items: UploadQueueItem[]
  running: boolean
  /** 多选时提示里说名称怎么来，如「资料名称」「报告名称」。 */
  titleLabel: string
}>()

const emit = defineEmits<{
  pick: [file: File]
  remove: [key: string]
  retry: [key: string]
}>()

const STATUS_TEXT: Record<UploadStatus, string> = {
  pending: '待上传',
  uploading: '上传中',
  done: '已上传',
  failed: '失败',
  unknown: '结果不明',
}

const UNKNOWN_HINT = '服务端可能已经收下，请先刷新列表确认没有这份资料再点「重传」，免得出重复资料'

function sizeText(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(1)}MB`
  return `${Math.max(1, Math.round(bytes / 1024))}KB`
}

function onChange(uploadFile: UploadFile) {
  if (uploadFile.raw) emit('pick', uploadFile.raw)
}
</script>

<template>
  <el-upload
    drag
    multiple
    :auto-upload="false"
    :show-file-list="false"
    :accept="UPLOAD_ACCEPT"
    :disabled="running"
    :on-change="onChange"
  >
    <el-icon class="el-icon--upload">
      <UploadFilled />
    </el-icon>
    <div class="el-upload__text">
      拖拽文件到此，或点击选择 PDF / Word / PPT / Excel，可一次选多个（单个 50MB 以内，一次最多 {{ UPLOAD_BATCH_MAX }} 个）
    </div>
  </el-upload>
  <ul
    v-if="items.length"
    class="queue"
    aria-label="待上传文件"
  >
    <li
      v-for="item in items"
      :key="item.key"
      class="queue-row"
    >
      <div class="queue-main">
        <span
          class="queue-name"
          :title="item.file.name"
        >{{ item.file.name }}</span>
        <span class="queue-size">{{ sizeText(item.file.size) }}</span>
        <span
          class="queue-status"
          :class="`is-${item.status}`"
        >{{ STATUS_TEXT[item.status] }}</span>
        <el-button
          v-if="item.status === 'unknown'"
          link
          type="primary"
          :disabled="running"
          @click="emit('retry', item.key)"
        >
          重传
        </el-button>
        <el-button
          v-if="item.status !== 'uploading' && item.status !== 'done'"
          link
          :disabled="running"
          :aria-label="`移除 ${item.file.name}`"
          @click="emit('remove', item.key)"
        >
          移除
        </el-button>
      </div>
      <p
        v-if="item.error"
        class="queue-error"
      >
        {{ item.status === 'unknown' ? `${item.error}。${UNKNOWN_HINT}` : item.error }}
      </p>
    </li>
  </ul>
  <p
    v-if="items.length > 1"
    class="queue-hint"
  >
    这 {{ items.length }} 个文件共用下面这套标签，{{ titleLabel }}取各自的文件名；标签不同的请分批上传，或传完在列表里逐条编辑
  </p>
</template>

<style scoped>
.queue { max-height: 200px; margin: 12px 0 0; padding: 0; overflow-y: auto; border: 1px solid var(--zt-border); border-radius: var(--zt-radius); list-style: none; }
.queue-row { padding: 6px 12px; border-bottom: 1px solid var(--zt-border); }
.queue-row:last-child { border-bottom: 0; }
.queue-main { display: flex; align-items: center; gap: 8px; min-height: 24px; }
.queue-name { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.queue-size { color: var(--zt-ink-400); font-size: 12px; }
.queue-status { min-width: 56px; font-size: 12px; text-align: right; }
.queue-status.is-pending { color: var(--zt-ink-400); }
.queue-status.is-done { color: var(--zt-success-text); }
.queue-status.is-failed { color: var(--zt-danger-text); }
.queue-status.is-unknown { color: var(--zt-warning-text); }
.queue-error { margin: 2px 0 0; color: var(--zt-danger-text); font-size: 12px; line-height: 1.5; }
.queue-hint { margin: 8px 0 0; color: var(--zt-ink-400); font-size: 12px; }
</style>
