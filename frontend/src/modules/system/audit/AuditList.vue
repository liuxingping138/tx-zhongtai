<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'

import { getAuditEvent, listAuditDepartmentOptions, listAuditEvents } from '@/api/audit'
import { NO_DEPARTMENT, type DepartmentOption } from '@/api/departments'
import { errorMessage } from '@/api/errors'
import FilterSelect from '@/components/FilterSelect.vue'
import ListPage from '@/components/ListPage.vue'
import FilterBar from '@/components/FilterBar.vue'
import { useFilterOptions } from '@/composables/useFilterOptions'
import { useListQuery } from '@/composables/useListQuery'
import ListEmpty from '@/components/ListEmpty.vue'
import TableSkeleton from '@/components/TableSkeleton.vue'
import type { AuditEventItem } from '@/api/types'
import {
  ACTION_LABELS, DIRECTORIES, LINES, LINE_LABELS, MODULE_LABELS,
  actionLabel, businessLineLabel, directoryLabel, moduleLabel, modulesInDirectories,
} from '@/utils/auditLabels'
import { DEFAULT_RANGE_TIME, formatTime } from '@/utils/time'
import { selectOptions } from '../departments/departmentTree'
import AuditDetailDrawer from './AuditDetailDrawer.vue'
import { EMPTY, OUTCOME_LABELS, summaryText } from './auditDisplay'
import { emptyAuditQuery, hasFilters, toRequestParams } from './auditQuery'

const loading = ref(false)
const loadError = ref('')
const resultFiltered = ref(false)
const events = ref<AuditEventItem[]>([])
const total = ref(0)
const query = reactive(emptyAuditQuery())
const filters = useFilterOptions('/audit/events')
// 「模块」随「业务模块」收窄：只列所选目录下的模块。
const moduleBinding = computed(() => {
  const binding = filters.bind('module_code')
  return { ...binding, options: modulesInDirectories(binding.options, query.directory) }
})
// 业务模块改了，模块里不在这些目录下的选择去掉。只在真的去掉了值时才赋值：换成新数组会再触发监听，来回死循环。
watch(() => query.directory, directories => {
  const kept = modulesInDirectories(query.module_code, directories)
  if (kept.length !== query.module_code.length) query.module_code = kept
})

const detailVisible = ref(false)
const detailLoading = ref(false)
const detailError = ref('')
const detail = ref<AuditEventItem | null>(null)

// 按部门筛选：选上级部门连下级部门的人一起出来；取不到部门树时下拉为空，日志照常能看。
const departments = ref<DepartmentOption[]>([])
const departmentOptions = computed(() => [
  { value: NO_DEPARTMENT, label: '未分配部门' },
  ...selectOptions(departments.value),
])
async function loadDepartments(): Promise<void> {
  try {
    departments.value = (await listAuditDepartmentOptions()).items
  } catch {
    departments.value = []
  }
}

// 从用户管理「操作记录」跳过来时带着人员：人员名不写 URL（非共享条件），经 history.state 传入。
const presetActor = typeof window.history.state?.auditActor === 'string' ? window.history.state.auditActor : ''
if (presetActor) query.actor_name = [presetActor]
const listQuery = useListQuery(query, load, ['actor_name'])

let loadSequence = 0

async function load() {
  const params = listQuery.requested()
  void listQuery.commitPage()
  const sequence = ++loadSequence
  loading.value = true
  loadError.value = ''
  const filtered = hasFilters(params)
  try {
    const page = await listAuditEvents(toRequestParams(params))
    if (sequence !== loadSequence) return
    events.value = page.items
    total.value = page.total
    resultFiltered.value = filtered
  } catch (error) {
    if (sequence !== loadSequence) return
    loadError.value = errorMessage(error, '加载审计日志失败')
  } finally {
    if (sequence === loadSequence) loading.value = false
  }
}

function onResetFilters() {
  query.actor_name = []
  query.actor_department = []
  query.directory = []
  query.business_line = []
  query.module_code = []
  query.action_code = []
  query.outcome = []
  query.range = []
  onSearch()
}

function onSearch() {
  query.page = 1
  listQuery.captureApplied()
  void load()
}

let detailSequence = 0

async function openDetail(row: AuditEventItem) {
  const sequence = ++detailSequence
  detailVisible.value = true
  detailLoading.value = true
  detailError.value = ''
  detail.value = row
  try {
    const result = await getAuditEvent(row.id)
    if (sequence === detailSequence) detail.value = result
  } catch (error) {
    if (sequence === detailSequence) detailError.value = errorMessage(error, '加载详情失败')
  } finally {
    if (sequence === detailSequence) detailLoading.value = false
  }
}

onMounted(() => {
  void load()
  void filters.load()
  void loadDepartments()
})
</script>

<template>
  <div>
    <ListPage
      title="操作日志"
      hint="查看操作记录，按时间、人员和模块追溯变更。"
      :total="total"
      :page="query.page"
      :page-size="query.page_size"
      :loading="loading"
      :error="loadError"
      expanded-results
      @retry="load"
      @update:page="query.page = $event"
      @update:page-size="query.page_size = $event"
      @change="load"
    >
      <template #filters>
        <FilterBar
          :query="query"
          :applied="listQuery.applied"
          @search="onSearch"
          @reset="onResetFilters"
        >
          <el-form-item
            class="filter-form__item--wide"
            label="时间"
          >
            <el-date-picker
              v-model="query.range"
              type="datetimerange"
              start-placeholder="开始"
              end-placeholder="结束"
              value-format="YYYY-MM-DDTHH:mm:ss"
              :default-time="DEFAULT_RANGE_TIME"
            />
          </el-form-item>
          <el-form-item label="人员">
            <FilterSelect
              v-model="query.actor_name"
              v-bind="filters.bind('actor_name')"
              placeholder="输入或选择人员"
            />
          </el-form-item>
          <el-form-item label="部门">
            <el-tree-select
              v-model="query.actor_department"
              :data="departmentOptions"
              multiple
              check-strictly
              default-expand-all
              collapse-tags
              collapse-tags-tooltip
              clearable
              filterable
              :render-after-expand="false"
              placeholder="全部"
            />
          </el-form-item>
          <el-form-item label="业务模块">
            <FilterSelect
              v-model="query.directory"
              :options="DIRECTORIES"
              placeholder="选择业务模块"
            />
          </el-form-item>
          <el-form-item label="类型">
            <FilterSelect
              v-model="query.business_line"
              :options="LINES"
              :labels="LINE_LABELS"
              placeholder="政策 / 客户 / 招投标"
            />
          </el-form-item>
          <el-form-item label="模块">
            <FilterSelect
              v-model="query.module_code"
              v-bind="moduleBinding"
              :labels="MODULE_LABELS"
              placeholder="输入或选择模块"
            />
          </el-form-item>
          <template #advanced>
            <el-form-item label="动作">
              <FilterSelect
                v-model="query.action_code"
                v-bind="filters.bind('action_code')"
                :labels="ACTION_LABELS"
                placeholder="输入或选择动作"
              />
            </el-form-item>
            <el-form-item label="结果">
              <el-select
                v-model="query.outcome"
                multiple
                collapse-tags
                collapse-tags-tooltip
                clearable
                placeholder="全部"
              >
                <el-option
                  label="成功"
                  value="success"
                />
                <el-option
                  label="失败"
                  value="failure"
                />
                <el-option
                  label="拒绝"
                  value="denied"
                />
              </el-select>
            </el-form-item>
          </template>
        </FilterBar>
      </template>
      <TableSkeleton
        v-if="loading && events.length === 0"
        :columns="7"
        :has-actions="true"
      />
      <el-table
        v-else
        class="data-table"
        :class="{ 'is-refreshing': loading }"
        :data="events"
        stripe
      >
        <template #empty>
          <ListEmpty
            :loading="loading"
            :filtered="resultFiltered"
            @reset="onResetFilters"
          />
        </template>
        <el-table-column
          label="时间"
          width="190"
        >
          <template #default="{ row }">
            {{ formatTime(row.occurred_at) }}
          </template>
        </el-table-column>
        <el-table-column
          label="人员"
          width="120"
          show-overflow-tooltip
        >
          <template #default="{ row }">
            {{ row.actor_name_snapshot || EMPTY }}
          </template>
        </el-table-column>
        <el-table-column
          label="部门"
          width="120"
          show-overflow-tooltip
        >
          <template #default="{ row }">
            {{ row.actor_department || EMPTY }}
          </template>
        </el-table-column>
        <el-table-column
          label="业务模块"
          width="100"
        >
          <template #default="{ row }">
            {{ directoryLabel(row.module_code) }}
          </template>
        </el-table-column>
        <el-table-column
          label="类型"
          width="80"
        >
          <template #default="{ row }">
            {{ businessLineLabel(row.business_line) }}
          </template>
        </el-table-column>
        <el-table-column
          label="模块"
          width="140"
        >
          <template #default="{ row }">
            {{ moduleLabel(row.module_code) }}
          </template>
        </el-table-column>
        <el-table-column
          label="动作"
          width="100"
        >
          <template #default="{ row }">
            {{ actionLabel(row.action_code) }}
          </template>
        </el-table-column>
        <el-table-column
          label="结果"
          width="80"
        >
          <template #default="{ row }">
            <span :class="{ 'audit-failed': row.outcome !== 'success' }">{{ OUTCOME_LABELS[row.outcome] || row.outcome }}</span>
          </template>
        </el-table-column>
        <el-table-column
          label="摘要"
          min-width="240"
          show-overflow-tooltip
        >
          <template #default="{ row }">
            {{ summaryText(row) }}
          </template>
        </el-table-column>
        <el-table-column
          label="操作"
          width="90"
          class-name="table-action"
        >
          <template #default="{ row }">
            <button
              type="button"
              class="row-action"
              @click="openDetail(row)"
            >
              详情
            </button>
          </template>
        </el-table-column>
      </el-table>
    </ListPage>
    <AuditDetailDrawer
      v-model="detailVisible"
      :event="detail"
      :loading="detailLoading"
      :error="detailError"
      @retry="detail && openDetail(detail)"
    />
  </div>
</template>

<style scoped>
.audit-failed { color: var(--zt-danger-text); }

.is-refreshing {
  opacity: 0.65;
  pointer-events: none;
  transition: opacity 0.2s ease;
}
</style>
