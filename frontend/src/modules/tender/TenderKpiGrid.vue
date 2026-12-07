<script setup lang="ts">
import { computed } from 'vue'
import type { TenderTotals } from '@/api/tender'
import CardSkeleton from '@/components/CardSkeleton.vue'
import { compactCount } from './statistics'

const props = defineProps<{
  totals: TenderTotals | null
  totalsLoading: boolean
  hasReport: boolean
  rangeTotals: { total: number; days: number; dailyAvg: number }
  workload: number
}>()

const totalPassed = computed(() =>
  props.totals ? (props.totals.purchaser_passed ?? 0) + (props.totals.winbid_passed ?? 0) : undefined,
)
const sharePct = (part?: number, whole?: number) => (!part || !whole ? '0.0%' : `${((part * 100) / whole).toFixed(1)}%`)
const shareNum = (part?: number, whole?: number) => (!part || !whole ? 0 : Math.min(100, (part * 100) / whole))
const count = (value?: number) => (value === undefined ? '—' : value.toLocaleString('zh-CN'))
</script>

<template>
  <div
    v-if="totalsLoading && !totals"
    class="kpi-grid"
    role="status"
    aria-label="统计指标正在加载"
  >
    <CardSkeleton
      v-for="i in 5"
      :key="i"
      variant="kpi"
    />
  </div>

  <div
    v-else
    class="kpi-grid"
  >
    <div class="kpi-card kpi-card--main">
      <div class="kpi-head">
        <span>全库数据总量</span>
        <span class="kpi-badge">原始全表</span>
      </div>
      <strong
        class="kpi-value kpi-value--primary"
        :title="`完整数值：${count(totals?.total)} 条原始记录`"
      >{{ totals ? compactCount(totals.total) : '—' }}</strong>
      <div
        v-if="totals"
        class="kpi-pass-bar kpi-pass-bar--success"
        :title="`累计审核通过 ${count(totalPassed)} 条（招标 ${count(totals.purchaser_passed)} + 中标 ${count(totals.winbid_passed)}）`"
      >
        <span>累计审核通过</span>
        <strong>{{ compactCount(totalPassed ?? 0) }} ({{ sharePct(totalPassed, totals.total) }})</strong>
      </div>
      <span
        v-else
        class="kpi-foot"
      >正在统计中…</span>
    </div>

    <div class="kpi-card">
      <div class="kpi-head">
        <span class="dot-label"><span class="dot dot--primary" />招标总量</span>
        <span class="kpi-pill kpi-pill--primary">{{ sharePct(totals?.purchaser, totals?.total) }}</span>
      </div>
      <strong
        class="kpi-value"
        :title="`招标原始总量：${count(totals?.purchaser)} 条`"
      >{{ totals ? compactCount(totals.purchaser) : '—' }}</strong>
      <div class="kpi-prog-foot">
        <div class="progress-track">
          <div
            class="progress-fill progress-fill--primary"
            :style="{ width: `${shareNum(totals?.purchaser, totals?.total)}%` }"
          />
        </div>
        <div
          v-if="totals"
          class="kpi-pass-bar kpi-pass-bar--primary"
          :title="`招标审核通过：${count(totals.purchaser_passed)} 条`"
        >
          <span>审核通过</span>
          <strong>{{ compactCount(totals.purchaser_passed ?? 0) }} ({{ sharePct(totals.purchaser_passed, totals.purchaser) }})</strong>
        </div>
      </div>
    </div>

    <div class="kpi-card">
      <div class="kpi-head">
        <span class="dot-label"><span class="dot dot--success" />中标总量</span>
        <span class="kpi-pill kpi-pill--success">{{ sharePct(totals?.winbid, totals?.total) }}</span>
      </div>
      <strong
        class="kpi-value"
        :title="`中标原始总量：${count(totals?.winbid)} 条`"
      >{{ totals ? compactCount(totals.winbid) : '—' }}</strong>
      <div class="kpi-prog-foot">
        <div class="progress-track">
          <div
            class="progress-fill progress-fill--success"
            :style="{ width: `${shareNum(totals?.winbid, totals?.total)}%` }"
          />
        </div>
        <div
          v-if="totals"
          class="kpi-pass-bar kpi-pass-bar--success"
          :title="`中标审核通过：${count(totals.winbid_passed)} 条`"
        >
          <span>审核通过</span>
          <strong>{{ compactCount(totals.winbid_passed ?? 0) }} ({{ sharePct(totals.winbid_passed, totals.winbid) }})</strong>
        </div>
      </div>
    </div>

    <div class="kpi-card">
      <div class="kpi-head">
        <span>区间接入合计</span>
        <span class="kpi-badge">{{ rangeTotals.days ? `${rangeTotals.days} 天` : '—' }}</span>
      </div>
      <strong
        class="kpi-value"
        :title="count(rangeTotals.total)"
      >{{ hasReport ? compactCount(rangeTotals.total) : '—' }}</strong>
      <span class="kpi-foot">{{ hasReport ? `日均 ${count(rangeTotals.dailyAvg)} 条` : '等待查询结果' }}</span>
    </div>

    <div class="kpi-card">
      <div class="kpi-head">
        <span>区间审核通过</span>
        <span class="kpi-badge">{{ rangeTotals.days ? `${rangeTotals.days} 天` : '—' }}</span>
      </div>
      <strong class="kpi-value">{{ hasReport ? count(workload) : '—' }}</strong>
      <span class="kpi-foot">标签 / 字段各 {{ hasReport ? count(workload) : '—' }} · 场景暂 0</span>
    </div>
  </div>
</template>

<style scoped src="./tender-statistics.css"></style>
