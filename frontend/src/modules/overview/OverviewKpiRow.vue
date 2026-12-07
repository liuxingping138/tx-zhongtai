<script setup lang="ts">
import { computed } from 'vue'

import type { OverviewKpis } from '@/api/overview'
import { formatDeltaPct, formatDuration, type TrendMetricKey } from './overview'

const props = defineProps<{
  kpis: OverviewKpis
  prevLabel: string
  hideAdmin?: boolean
  activeMetric?: TrendMetricKey
}>()

const emit = defineEmits<{
  openOnline: []
  selectMetric: [metric: TrendMetricKey]
}>()

const hasOnline = computed(() => props.kpis.online_users > 0)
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

function deltaBadgeClass(val: number | null): string {
  if (val === null || Number.isNaN(val) || val === 0) return 'ov-delta-badge is-flat'
  return val > 0 ? 'ov-delta-badge is-up' : 'ov-delta-badge is-down'
}

function deltaArrow(val: number | null): string {
  if (val === null || Number.isNaN(val) || val === 0) return ''
  return val > 0 ? '↗ ' : '↘ '
}
</script>

<template>
  <section
    class="ov-kpi-grid"
    aria-label="核心概览指标"
  >
    <div
      class="ov-kpi-card is-clickable"
      :class="{ 'is-online-active': hasOnline }"
      role="button"
      tabindex="0"
      title="点击查看当前在线人员与实时所在页面"
      @click="emit('openOnline')"
      @keydown.enter="emit('openOnline')"
      @keydown.space.prevent="emit('openOnline')"
    >
      <div class="ov-kpi-top">
        <span class="ov-kpi-label">
          <span
            class="ov-live-dot"
            :class="{ 'is-online': hasOnline }"
          />
          当前在线
        </span>
        <span
          class="ov-live-link"
          :class="{ 'is-online': hasOnline }"
        >
          查看谁在线 ›
        </span>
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

    <div
      class="ov-kpi-card is-metric"
      :class="{ 'is-selected': activeMetric === 'uv' }"
      role="button"
      tabindex="0"
      title="点击切换下方趋势图为访问人数"
      @click="emit('selectMetric', 'uv')"
      @keydown.enter="emit('selectMetric', 'uv')"
      @keydown.space.prevent="emit('selectMetric', 'uv')"
    >
      <div class="ov-kpi-top">
        <span class="ov-kpi-label">访问人数（UV）</span>
      </div>
      <div class="ov-kpi-val-row">
        <span class="ov-kpi-val">{{ kpis.uv }}</span>
        <span class="ov-kpi-unit">/ {{ kpis.total_accounts }} 人</span>
      </div>
      <div class="ov-kpi-sub">
        <span>全员活跃率 <strong>{{ kpis.active_rate.toFixed(1) }}%</strong></span>
        <span :class="deltaBadgeClass(kpis.uv_delta)">{{ deltaArrow(kpis.uv_delta) }}{{ uvDeltaText }}</span>
      </div>
    </div>

    <div
      class="ov-kpi-card is-metric"
      :class="{ 'is-selected': activeMetric === 'pv' }"
      role="button"
      tabindex="0"
      title="点击切换下方趋势图为页面浏览量"
      @click="emit('selectMetric', 'pv')"
      @keydown.enter="emit('selectMetric', 'pv')"
      @keydown.space.prevent="emit('selectMetric', 'pv')"
    >
      <div class="ov-kpi-top">
        <span class="ov-kpi-label">页面浏览量（PV）</span>
      </div>
      <div class="ov-kpi-val-row">
        <span class="ov-kpi-val">{{ kpis.pv.toLocaleString('zh-CN') }}</span>
        <span class="ov-kpi-unit">次</span>
      </div>
      <div class="ov-kpi-sub">
        <span>人均 <strong>{{ avgPv }}</strong> 次</span>
        <span :class="deltaBadgeClass(kpis.pv_delta_pct)">
          {{ deltaArrow(kpis.pv_delta_pct) }}{{ formatDeltaPct(kpis.pv_delta_pct) }}
        </span>
      </div>
    </div>

    <div
      class="ov-kpi-card is-metric"
      :class="{ 'is-selected': activeMetric === 'duration' }"
      role="button"
      tabindex="0"
      title="点击切换下方趋势图为有效在线时长"
      @click="emit('selectMetric', 'duration')"
      @keydown.enter="emit('selectMetric', 'duration')"
      @keydown.space.prevent="emit('selectMetric', 'duration')"
    >
      <div class="ov-kpi-top">
        <span class="ov-kpi-label">有效在线时长</span>
      </div>
      <div class="ov-kpi-val-row">
        <span class="ov-kpi-val">{{ durationDisplay.val }}</span>
        <span class="ov-kpi-unit">{{ durationDisplay.unit }}</span>
      </div>
      <div class="ov-kpi-sub">
        <span>人均日活跃 <strong>{{ formatDuration(kpis.avg_daily_duration_seconds) }}</strong></span>
        <span :class="deltaBadgeClass(kpis.duration_delta_pct)">
          {{ deltaArrow(kpis.duration_delta_pct) }}{{ formatDeltaPct(kpis.duration_delta_pct) }}
        </span>
      </div>
    </div>

    <div
      class="ov-kpi-card is-metric"
      :class="{ 'is-selected': activeMetric === 'actions' }"
      role="button"
      tabindex="0"
      title="点击切换下方趋势图为业务操作次数"
      @click="emit('selectMetric', 'actions')"
      @keydown.enter="emit('selectMetric', 'actions')"
      @keydown.space.prevent="emit('selectMetric', 'actions')"
    >
      <div class="ov-kpi-top">
        <span class="ov-kpi-label">业务操作次数</span>
      </div>
      <div class="ov-kpi-val-row">
        <span class="ov-kpi-val">{{ kpis.action_count.toLocaleString('zh-CN') }}</span>
        <span class="ov-kpi-unit">次</span>
      </div>
      <div class="ov-kpi-sub">
        <span>上传 / 下载 / 审核等</span>
        <span :class="deltaBadgeClass(kpis.action_delta_pct)">
          {{ deltaArrow(kpis.action_delta_pct) }}{{ formatDeltaPct(kpis.action_delta_pct) }}
        </span>
      </div>
    </div>
  </section>
</template>
