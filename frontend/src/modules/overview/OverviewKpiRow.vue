<script setup lang="ts">
import { computed } from 'vue'

import type { OverviewKpis } from '@/api/overview'
import { formatDeltaPct, formatDuration } from './overview'

const props = defineProps<{
  kpis: OverviewKpis
  prevLabel: string
  hideAdmin?: boolean
}>()

const emit = defineEmits<{
  openOnline: []
}>()

const avgPv = computed(() =>
  props.kpis.uv > 0 ? (props.kpis.pv / props.kpis.uv).toFixed(1) : '0',
)
const durationDisplay = computed(() => {
  const sec = props.kpis.duration_seconds
  if (sec <= 0) return { val: '0', unit: '分钟' }
  if (sec < 3600) return { val: String(Math.max(1, Math.round(sec / 60))), unit: '分钟' }
  return { val: (sec / 3600).toFixed(1), unit: '小时' }
})
const uvDeltaText = computed(() => {
  const d = props.kpis.uv_delta
  if (d > 0) return `${props.prevLabel} +${d} 人`
  if (d < 0) return `${props.prevLabel} ${d} 人`
  return `${props.prevLabel} 持平`
})
</script>

<template>
  <section class="ov-kpi-grid">
    <div
      class="ov-kpi-card is-clickable"
      role="button"
      tabindex="0"
      title="点击查看当前在线人员与实时所在页面"
      @click="emit('openOnline')"
      @keydown.enter="emit('openOnline')"
    >
      <div class="ov-kpi-top">
        <span class="ov-kpi-label"><span class="ov-live-dot" />当前在线</span>
        <span class="ov-live-link">查看谁在线 ›</span>
      </div>
      <div class="ov-kpi-val-row">
        <span class="ov-kpi-val">{{ kpis.online_users }}</span>
        <span class="ov-kpi-unit">人</span>
      </div>
      <div class="ov-kpi-sub">
        <span>活跃会话 {{ kpis.active_sessions }} 个</span>
        <span>{{ hideAdmin ? '不含管理员' : '5 分钟内活跃' }}</span>
      </div>
    </div>

    <div class="ov-kpi-card">
      <div class="ov-kpi-top">
        <span class="ov-kpi-label">访问人数（UV）</span>
      </div>
      <div class="ov-kpi-val-row">
        <span class="ov-kpi-val">{{ kpis.uv }}</span>
        <span class="ov-kpi-unit">/ {{ kpis.total_accounts }} 人</span>
      </div>
      <div class="ov-kpi-sub">
        <span>全员活跃率 <strong>{{ kpis.active_rate.toFixed(1) }}%</strong></span>
        <span :class="kpis.uv_delta >= 0 ? 'ov-delta-up' : 'ov-delta-down'">{{ uvDeltaText }}</span>
      </div>
    </div>

    <div class="ov-kpi-card">
      <div class="ov-kpi-top">
        <span class="ov-kpi-label">页面浏览量（PV）</span>
      </div>
      <div class="ov-kpi-val-row">
        <span class="ov-kpi-val">{{ kpis.pv.toLocaleString('zh-CN') }}</span>
        <span class="ov-kpi-unit">次</span>
      </div>
      <div class="ov-kpi-sub">
        <span>人均 <strong>{{ avgPv }}</strong> 次</span>
        <span :class="(kpis.pv_delta_pct ?? 0) >= 0 ? 'ov-delta-up' : 'ov-delta-down'">
          {{ formatDeltaPct(kpis.pv_delta_pct) }}
        </span>
      </div>
    </div>

    <div class="ov-kpi-card">
      <div class="ov-kpi-top">
        <span class="ov-kpi-label">有效在线时长</span>
      </div>
      <div class="ov-kpi-val-row">
        <span class="ov-kpi-val">{{ durationDisplay.val }}</span>
        <span class="ov-kpi-unit">{{ durationDisplay.unit }}</span>
      </div>
      <div class="ov-kpi-sub">
        <span>人均日活跃 <strong>{{ formatDuration(kpis.avg_daily_duration_seconds) }}</strong></span>
        <span :class="(kpis.duration_delta_pct ?? 0) >= 0 ? 'ov-delta-up' : 'ov-delta-down'">
          {{ formatDeltaPct(kpis.duration_delta_pct) }}
        </span>
      </div>
    </div>

    <div class="ov-kpi-card">
      <div class="ov-kpi-top">
        <span class="ov-kpi-label">业务操作次数</span>
      </div>
      <div class="ov-kpi-val-row">
        <span class="ov-kpi-val">{{ kpis.action_count.toLocaleString('zh-CN') }}</span>
        <span class="ov-kpi-unit">次</span>
      </div>
      <div class="ov-kpi-sub">
        <span>上传 / 下载 / 审核等</span>
        <span :class="(kpis.action_delta_pct ?? 0) >= 0 ? 'ov-delta-up' : 'ov-delta-down'">
          {{ formatDeltaPct(kpis.action_delta_pct) }}
        </span>
      </div>
    </div>
  </section>
</template>
