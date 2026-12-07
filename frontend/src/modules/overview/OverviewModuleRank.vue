<script setup lang="ts">
import { computed, ref, watch } from 'vue'

import type { OverviewModuleKey, OverviewModuleStat } from '@/api/overview'
import { formatDuration, formatHoursShort, moduleColorVar, type RankMetricKey } from './overview'

const props = defineProps<{
  modules: OverviewModuleStat[]
  selectedModule: OverviewModuleKey
}>()

const rankMetric = ref<RankMetricKey>('duration')
const drillKey = ref<string | null>(null)

watch(() => props.selectedModule, (next) => {
  drillKey.value = next === 'all' ? null : next
})

const activeModule = computed(() => {
  const key = props.selectedModule !== 'all' ? props.selectedModule : drillKey.value
  if (!key) return null
  return props.modules.find(m => m.key === key) ?? null
})

const sortedModules = computed(() =>
  [...props.modules].sort((a, b) =>
    rankMetric.value === 'duration' ? b.duration_seconds - a.duration_seconds : b.pv - a.pv,
  ),
)

const sortedPages = computed(() => {
  if (!activeModule.value) return []
  return [...activeModule.value.pages].sort((a, b) =>
    rankMetric.value === 'duration' ? b.duration_seconds - a.duration_seconds : b.pv - a.pv,
  )
})

const maxModuleVal = computed(() =>
  Math.max(1, ...sortedModules.value.map(m => (rankMetric.value === 'duration' ? m.duration_seconds : m.pv))),
)

const maxPageVal = computed(() =>
  Math.max(1, ...sortedPages.value.map(p => (rankMetric.value === 'duration' ? p.duration_seconds : p.pv))),
)

function barWidth(value: number, max: number): string {
  if (value <= 0) return '0%'
  return `${Math.max(4, Math.round((value / max) * 100))}%`
}
</script>

<template>
  <div class="ov-panel">
    <div class="ov-panel-head">
      <div class="ov-panel-title-wrap">
        <div class="ov-panel-title">
          <template v-if="activeModule">
            <button
              v-if="selectedModule === 'all'"
              type="button"
              class="ov-crumb-btn"
              @click="drillKey = null"
            >
              ← 全部模块
            </button>
            <span>{{ activeModule.name }} · 具体页面分布</span>
          </template>
          <template v-else>
            模块使用分布
          </template>
        </div>
        <div class="ov-panel-sub">
          <template v-if="activeModule">
            按{{ rankMetric === 'duration' ? '停留时长' : '页面浏览量' }}排序，展示员工在「{{ activeModule.name }}」内的停留落点
          </template>
          <template v-else>
            点击任意模块，下钻查看内部具体页面的停留与浏览
          </template>
        </div>
      </div>

      <div class="ov-seg">
        <button
          type="button"
          class="ov-seg-btn"
          :class="{ 'is-active': rankMetric === 'duration' }"
          @click="rankMetric = 'duration'"
        >
          按时长
        </button>
        <button
          type="button"
          class="ov-seg-btn"
          :class="{ 'is-active': rankMetric === 'pv' }"
          @click="rankMetric = 'pv'"
        >
          按浏览
        </button>
      </div>
    </div>

    <div class="ov-panel-body">
      <div
        v-if="activeModule"
        class="ov-rank-list"
      >
        <div
          v-if="!sortedPages.length"
          class="ov-empty-box"
        >
          <span>当前周期内「{{ activeModule.name }}」暂无页面浏览记录</span>
          <span class="ov-muted">员工进入该模块任意页面后将实时开始累计</span>
        </div>
        <div
          v-for="page in sortedPages"
          :key="page.path"
          class="ov-rank-item"
        >
          <div class="ov-rank-top">
            <span class="ov-rank-name">
              <span
                class="ov-rank-dot"
                :style="{ background: moduleColorVar(activeModule.key) }"
              />
              {{ page.title }}
            </span>
            <span class="ov-rank-val">
              {{ rankMetric === 'duration' ? formatHoursShort(page.duration_seconds) : `${page.pv} 次浏览` }}
            </span>
          </div>
          <div class="ov-bar-track">
            <div
              class="ov-bar-fill"
              :style="{
                width: barWidth(rankMetric === 'duration' ? page.duration_seconds : page.pv, maxPageVal),
                background: moduleColorVar(activeModule.key),
              }"
            />
          </div>
          <div class="ov-rank-meta">
            <span>访问 {{ page.uv }} 人</span>
            <span>浏览 {{ page.pv }} 次</span>
            <span>人均停留 {{ formatDuration(page.avg_duration_seconds) }}</span>
          </div>
        </div>
      </div>

      <div
        v-else
        class="ov-rank-list"
      >
        <div
          v-for="mod in sortedModules"
          :key="mod.key"
          class="ov-rank-item is-drillable"
          role="button"
          tabindex="0"
          @click="drillKey = mod.key"
          @keydown.enter="drillKey = mod.key"
          @keydown.space.prevent="drillKey = mod.key"
        >
          <div class="ov-rank-top">
            <span class="ov-rank-name">
              <span
                class="ov-rank-dot"
                :style="{ background: moduleColorVar(mod.key) }"
              />
              {{ mod.name }}
            </span>
            <span class="ov-rank-val">
              {{ rankMetric === 'duration' ? formatHoursShort(mod.duration_seconds) : `${mod.pv} 次浏览` }}
              <span
                class="ov-rank-chevron"
                aria-hidden="true"
              >›</span>
            </span>
          </div>
          <div class="ov-bar-track">
            <div
              class="ov-bar-fill"
              :style="{
                width: barWidth(rankMetric === 'duration' ? mod.duration_seconds : mod.pv, maxModuleVal),
                background: moduleColorVar(mod.key),
              }"
            />
          </div>
          <div class="ov-rank-meta">
            <span>访问 {{ mod.uv }} 人</span>
            <span>浏览 {{ mod.pv }} 次</span>
            <span>业务操作 {{ mod.actions }} 次</span>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
