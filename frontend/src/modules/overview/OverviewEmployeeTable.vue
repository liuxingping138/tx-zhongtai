<script setup lang="ts">
import { computed, ref } from 'vue'

import type { OverviewEmployeeRow } from '@/api/overview'
import {
  avatarColorVar,
  countEmployeesByStatus,
  filterAndSortEmployees,
  formatDuration,
  formatRelativeTime,
  moduleColorVar,
  type EmpSortKey,
  type EmpStatusFilter,
  type SortDir,
} from './overview'

const props = defineProps<{
  employees: OverviewEmployeeRow[]
}>()

const emit = defineEmits<{
  selectUser: [userId: string]
}>()

const statusFilter = ref<EmpStatusFilter>('all')
const keyword = ref('')
const sortKey = ref<EmpSortKey>('duration_seconds')
const sortDir = ref<SortDir>('desc')

const counts = computed(() => countEmployeesByStatus(props.employees))
const visibleRows = computed(() =>
  filterAndSortEmployees(props.employees, statusFilter.value, keyword.value, sortKey.value, sortDir.value),
)

const STATUS_CHIPS: { value: EmpStatusFilter; label: string; warn?: boolean }[] = [
  { value: 'all', label: '全部' },
  { value: 'online', label: '当前在线' },
  { value: 'active', label: '周期活跃' },
  { value: 'inactive', label: '周期未登录', warn: true },
]

function toggleSort(key: EmpSortKey): void {
  if (sortKey.value === key) {
    sortDir.value = sortDir.value === 'desc' ? 'asc' : 'desc'
  } else {
    sortKey.value = key
    sortDir.value = 'desc'
  }
}

function sortArrow(key: EmpSortKey): string {
  if (sortKey.value !== key) return ''
  return sortDir.value === 'desc' ? '↓' : '↑'
}

function activeBars(activeDays: number, maxDays: number): boolean[] {
  const slots = Math.min(7, Math.max(1, maxDays))
  const filled = Math.round((activeDays / Math.max(1, maxDays)) * slots)
  return Array.from({ length: slots }, (_, idx) => idx < filled)
}
</script>

<template>
  <section class="ov-panel">
    <div class="ov-panel-head">
      <div class="ov-panel-title-wrap">
        <div class="ov-panel-title">
          员工使用明细
        </div>
        <div class="ov-panel-sub">
          点击任意员工，查看他在各模块的停留分布与逐条行为足迹
        </div>
      </div>

      <div class="ov-table-toolbar">
        <button
          v-for="chip in STATUS_CHIPS"
          :key="chip.value"
          type="button"
          class="ov-chip"
          :class="{ 'is-active': statusFilter === chip.value, 'is-warn': chip.warn }"
          @click="statusFilter = chip.value"
        >
          {{ chip.label }} ({{ counts[chip.value] }})
        </button>
        <el-input
          v-model="keyword"
          size="small"
          clearable
          placeholder="搜索员工姓名或角色..."
          style="width: 190px"
        />
      </div>
    </div>

    <div class="ov-table-wrap">
      <table class="ov-table">
        <thead>
          <tr>
            <th>员工与状态</th>
            <th>角色</th>
            <th
              class="is-sortable"
              @click="toggleSort('active_days')"
            >
              活跃天数 {{ sortArrow('active_days') }}
            </th>
            <th
              class="is-num is-sortable"
              @click="toggleSort('duration_seconds')"
            >
              有效在线时长 {{ sortArrow('duration_seconds') }}
            </th>
            <th
              class="is-num is-sortable"
              @click="toggleSort('pv')"
            >
              页面浏览量 {{ sortArrow('pv') }}
            </th>
            <th
              class="is-num is-sortable"
              @click="toggleSort('actions')"
            >
              业务操作 {{ sortArrow('actions') }}
            </th>
            <th>主要去向（按停留占比）</th>
            <th
              class="is-num is-sortable"
              @click="toggleSort('last_active_at')"
            >
              最近活跃 {{ sortArrow('last_active_at') }}
            </th>
            <th />
          </tr>
        </thead>
        <tbody>
          <tr v-if="!visibleRows.length">
            <td
              colspan="9"
              style="text-align: center; padding: 32px"
              class="ov-muted"
            >
              当前筛选条件下暂无匹配员工
            </td>
          </tr>
          <tr
            v-for="row in visibleRows"
            :key="row.user_id"
            @click="emit('selectUser', row.user_id)"
          >
            <td>
              <div class="ov-emp-cell">
                <div
                  class="ov-avatar"
                  :style="{ background: avatarColorVar(row.username) }"
                >
                  {{ row.display_name.slice(0, 1) }}
                  <span
                    class="ov-status-dot"
                    :class="{ 'is-online': row.online }"
                  />
                </div>
                <div class="ov-emp-info">
                  <span class="ov-emp-name-row">
                    <span class="ov-emp-name">{{ row.display_name }}</span>
                    <span class="ov-emp-user">@{{ row.username }}</span>
                  </span>
                  <span
                    v-if="row.online"
                    class="ov-emp-live"
                  >
                    正在看：{{ row.current_module_name }} · {{ row.current_page_title }}
                  </span>
                  <span
                    v-else
                    class="ov-emp-offline"
                  >
                    {{ row.pv > 0 || row.actions > 0 ? '离线' : '本周期未登录' }}
                  </span>
                </div>
              </div>
            </td>
            <td>
              <span class="ov-role-tag">{{ row.roles.join(' / ') || '未分配角色' }}</span>
            </td>
            <td>
              <div class="ov-days-cell">
                <span class="ov-days-bars">
                  <span
                    v-for="(on, idx) in activeBars(row.active_days, row.max_days)"
                    :key="idx"
                    :class="{ 'is-on': on }"
                  />
                </span>
                <span>{{ row.active_days }} / {{ row.max_days }} 天</span>
              </div>
            </td>
            <td
              class="is-num"
              style="font-weight: 650; color: var(--zt-ink-900)"
            >
              {{ formatDuration(row.duration_seconds) }}
            </td>
            <td class="is-num">
              {{ row.pv }} 次
            </td>
            <td class="is-num">
              {{ row.actions }} 次
            </td>
            <td>
              <div
                v-if="row.top_places.length"
                class="ov-focus-tags"
              >
                <span
                  v-for="place in row.top_places.slice(0, 2)"
                  :key="place.page_path"
                  class="ov-focus-tag"
                >
                  <span
                    class="ov-rank-dot"
                    :style="{ background: moduleColorVar(place.module_key) }"
                  />
                  {{ place.module_name }}·{{ place.page_title }}
                  <span class="ov-focus-pct">{{ place.pct }}%</span>
                </span>
              </div>
              <span
                v-else
                class="ov-muted"
              >{{ row.actions > 0 ? '暂无页面停留记录' : '周期内未登录' }}</span>
            </td>
            <td
              class="is-num"
              :style="{ color: row.online ? 'var(--zt-success-text)' : 'var(--zt-ink-500)' }"
            >
              {{ formatRelativeTime(row.last_active_at) }}
            </td>
            <td class="is-num">
              <span class="ov-row-link">足迹 ›</span>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>
</template>
