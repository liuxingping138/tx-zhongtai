<script setup lang="ts">
import { capabilityChangeText, formatGrantLevel, isThinktankDownloadCode } from '@/permissions/catalog'
import type { GrantLevel } from '@/permissions/levels'
import type { DiffEntry } from '@/permissions/thinktankScopes'

const props = defineProps<{
  changes: DiffEntry[]
  names: Record<string, string>
  saving: boolean
  memberCount?: number
  roleStatus?: 'active' | 'disabled'
}>()

const visible = defineModel<boolean>({ required: true })
const emit = defineEmits<{ save: [] }>()

function impactBanner(): { type: 'warning' | 'info'; text: string } | null {
  if (props.memberCount === undefined) return null
  if (props.roleStatus === 'disabled') {
    return {
      type: 'info',
      text: `角色当前已停用，本次保存不会立即生效；重新启用后将对 ${props.memberCount} 位成员生效。`,
    }
  }
  if (props.memberCount > 0) {
    return {
      type: 'warning',
      text: `保存后将立即影响 ${props.memberCount} 位成员的线上权限（下次操作即生效）。`,
    }
  }
  return { type: 'info', text: '当前角色还没有分配给任何成员，可放心调整。' }
}

function toTagType(code: string, level: GrantLevel): 'info' | 'success' | 'warning' | 'primary' {
  if (level === 'NONE') return 'info'
  if (isThinktankDownloadCode(code)) return 'success'
  if (level === 'EXPORT') return 'success'
  if (level === 'MANAGE') return 'warning'
  return 'primary'
}

function onConfirm() {
  visible.value = false
  emit('save')
}
</script>

<template>
  <el-dialog
    v-model="visible"
    :title="`待保存的 ${changes.length} 项权限修改`"
    width="560px"
    append-to-body
  >
    <el-alert
      v-if="impactBanner()"
      :type="impactBanner()!.type"
      :closable="false"
      show-icon
      :title="impactBanner()!.text"
      class="diff-impact"
    />
    <div class="diff-list">
      <div
        v-for="item in changes"
        :key="item.code"
        class="diff-item"
      >
        <span>{{ item.label ?? names[item.code] ?? item.code }}</span>
        <span class="diff-item__flow">
          <el-tag
            size="small"
            type="info"
            effect="plain"
          >{{ formatGrantLevel(item.code, item.from) }}</el-tag>
          <span>→</span>
          <el-tag
            size="small"
            :type="toTagType(item.code, item.to)"
            effect="plain"
          >{{ formatGrantLevel(item.code, item.to) }}</el-tag>
          <span
            v-if="capabilityChangeText(item.code, item.from, item.to)"
            class="diff-item__caps"
          >{{ capabilityChangeText(item.code, item.from, item.to) }}</span>
        </span>
      </div>
    </div>
    <template #footer>
      <el-button @click="visible = false">
        继续调整
      </el-button>
      <el-button
        type="primary"
        :loading="saving"
        @click="onConfirm"
      >
        确认并保存
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.diff-impact {
  margin-bottom: 12px;
}

.diff-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  max-height: 56vh;
  overflow-y: auto;
  padding-right: 4px;
}

.diff-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 8px 12px;
  border-radius: 8px;
  background: var(--zt-surface-subtle);
  border: 1px solid var(--zt-border);
  font-size: 13px;
  color: var(--zt-ink-900);
}

.diff-item__caps {
  color: var(--zt-ink-400);
  font-size: 11.5px;
}

.diff-item__flow {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
  font-size: 12px;
  color: var(--zt-ink-500);
}
</style>
