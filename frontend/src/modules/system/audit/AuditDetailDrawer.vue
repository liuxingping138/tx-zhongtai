<script setup lang="ts">
import { computed } from 'vue'

import type { AuditEventItem } from '@/api/types'
import DetailSkeleton from '@/components/DetailSkeleton.vue'
import { actionLabel, businessLineLabel, directoryLabel, moduleLabel } from '@/utils/auditLabels'
import { formatTime } from '@/utils/time'
import { browserOf } from '../sessions/loginText'
import { EMPTY, OUTCOME_LABELS, changeView, errorText, sourceLabel, summaryText, targetText } from './auditDisplay'

/** 一条操作日志的详情：谁、什么时候、在哪台设备上、对什么做了什么、改了哪些字段。原始内容折叠在最下面，排查用。 */
const props = defineProps<{ event: AuditEventItem | null; loading: boolean; error: string }>()
const visible = defineModel<boolean>({ required: true })
const emit = defineEmits<{ retry: [] }>()

const view = computed(() => changeView(props.event?.changes))
const failed = computed(() => Boolean(props.event && props.event.outcome !== 'success'))
</script>

<template>
  <el-drawer
    v-model="visible"
    title="操作详情"
    size="560px"
  >
    <el-alert
      v-if="error"
      type="error"
      :closable="false"
      show-icon
      :title="error"
    >
      <el-button
        v-if="event"
        @click="emit('retry')"
      >
        重试
      </el-button>
    </el-alert>
    <DetailSkeleton
      v-if="loading"
      :sections="2"
      :fields-per-section="6"
    />
    <template v-else-if="event">
      <h3 class="audit-section">
        操作
      </h3>
      <el-descriptions :column="1">
        <el-descriptions-item label="时间">
          {{ formatTime(event.occurred_at) }}
        </el-descriptions-item>
        <el-descriptions-item label="人员">
          {{ event.actor_name_snapshot || EMPTY }}
        </el-descriptions-item>
        <el-descriptions-item label="部门">
          {{ event.actor_department || EMPTY }}
        </el-descriptions-item>
        <el-descriptions-item label="业务模块">
          {{ directoryLabel(event.module_code) }} / {{ moduleLabel(event.module_code) }}
        </el-descriptions-item>
        <el-descriptions-item label="类型">
          {{ businessLineLabel(event.business_line) }}
        </el-descriptions-item>
        <el-descriptions-item label="动作">
          {{ actionLabel(event.action_code) }}
        </el-descriptions-item>
        <el-descriptions-item label="结果">
          <span :class="{ 'audit-failed': failed }">{{ OUTCOME_LABELS[event.outcome] || event.outcome }}</span>
          <template v-if="failed && event.error_code">
            ：{{ errorText(event.error_code) }}
          </template>
        </el-descriptions-item>
        <el-descriptions-item label="对象">
          {{ targetText(event.target_type, event.target_id) }}
        </el-descriptions-item>
        <el-descriptions-item label="摘要">
          {{ summaryText(event) }}
        </el-descriptions-item>
      </el-descriptions>

      <h3 class="audit-section">
        变更
      </h3>
      <el-table
        v-if="view.diffs.length"
        :data="view.diffs"
        size="small"
        class="audit-diff"
      >
        <el-table-column
          prop="label"
          label="字段"
          width="110"
        />
        <el-table-column
          prop="before"
          label="修改前"
        />
        <el-table-column
          prop="after"
          label="修改后"
        />
      </el-table>
      <el-descriptions
        v-if="view.facts.length"
        :column="1"
      >
        <el-descriptions-item
          v-for="fact in view.facts"
          :key="fact.key"
          :label="fact.label"
        >
          {{ fact.value }}
        </el-descriptions-item>
      </el-descriptions>
      <p
        v-if="!view.diffs.length && !view.facts.length"
        class="audit-muted"
      >
        这次操作没有记录字段变化。
      </p>

      <h3 class="audit-section">
        来源
      </h3>
      <el-descriptions :column="1">
        <el-descriptions-item label="IP">
          {{ event.client_ip || EMPTY }}
        </el-descriptions-item>
        <el-descriptions-item label="设备">
          <span :title="event.user_agent || ''">{{ event.user_agent ? browserOf(event.user_agent) : EMPTY }}</span>
        </el-descriptions-item>
        <el-descriptions-item label="上报服务">
          {{ sourceLabel(event.source_service) }}
        </el-descriptions-item>
        <el-descriptions-item label="请求编号">
          <span class="audit-mono">{{ event.request_id || EMPTY }}</span>
        </el-descriptions-item>
      </el-descriptions>

      <details class="audit-raw">
        <summary>原始内容（排查问题用）</summary>
        <pre class="audit-json">{{ JSON.stringify(event.changes, null, 2) }}</pre>
      </details>
    </template>
  </el-drawer>
</template>

<style scoped>
.audit-section {
  margin: 20px 0 8px;
  color: var(--zt-ink-900);
  font-size: 14px;
  font-weight: 600;
}
.audit-section:first-of-type { margin-top: 0; }
.audit-diff { margin-bottom: 12px; }
.audit-muted { margin: 0; color: var(--zt-ink-500); font-size: 13px; }
.audit-failed { color: var(--zt-danger-text); }
.audit-mono { font-family: "SFMono-Regular", Consolas, monospace; font-size: 12px; }
.audit-raw { margin-top: 16px; color: var(--zt-ink-500); font-size: 12px; }
.audit-raw summary { cursor: pointer; }
.audit-json {
  margin: 8px 0 0;
  white-space: pre-wrap;
  word-break: break-all;
  font-size: 12px;
}
</style>
