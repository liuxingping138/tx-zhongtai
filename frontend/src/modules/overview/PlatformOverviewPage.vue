<script setup lang="ts">
import { Calendar, Download, InfoFilled } from '@element-plus/icons-vue'
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'

import { errorMessage } from '@/api/errors'
import {
  getEmployeeFootprint,
  getOnlineUsers,
  getPlatformOverview,
  type EmployeeFootprintResponse,
  type OnlineUserItem,
  type OverviewModuleKey,
  type OverviewPreset,
  type PlatformOverviewResponse,
} from '@/api/overview'
import BaseChart from '@/components/charts/BaseChart.vue'
import { useChartPalette } from '@/components/charts/echarts'
import CardSkeleton from '@/components/CardSkeleton.vue'
import ChartSkeleton from '@/components/ChartSkeleton.vue'
import TableSkeleton from '@/components/TableSkeleton.vue'
import { useExcelExport } from '@/composables/useExcelExport'
import { useAuthStore } from '@/stores/auth'
import {
  MODULE_OPTIONS,
  PRESET_OPTIONS,
  type TrendMetricKey,
} from './overview'
import { overviewTrendOption } from './overviewChart'
import OverviewDetailDrawer from './OverviewDetailDrawer.vue'
import OverviewEmployeeTable from './OverviewEmployeeTable.vue'
import OverviewKpiRow from './OverviewKpiRow.vue'
import OverviewModuleRank from './OverviewModuleRank.vue'
import './overview.css'

const auth = useAuthStore()
const palette = useChartPalette()

const preset = ref<OverviewPreset>('7d')
const moduleKey = ref<OverviewModuleKey>('all')
const hideAdmin = ref(true)
const trendMetric = ref<TrendMetricKey>('uv')

const loading = ref(false)
const error = ref('')
const data = ref<PlatformOverviewResponse | null>(null)

const drawerVisible = ref(false)
const drawerMode = ref<'online' | 'user'>('user')
const drawerLoading = ref(false)
const onlineUsers = ref<OnlineUserItem[]>([])
const footprint = ref<EmployeeFootprintResponse | null>(null)

const TREND_TABS: { key: TrendMetricKey; label: string }[] = [
  { key: 'uv', label: '访问人数' },
  { key: 'pv', label: '浏览量' },
  { key: 'duration', label: '在线时长' },
  { key: 'actions', label: '操作次数' },
]

const canExport = computed(() => auth.canExport('overview.dashboard'))
const prevLabel = computed(() => {
  if (preset.value === 'today') return '较昨日'
  if (preset.value === '30d') return '较前 30 天'
  if (preset.value === 'month') return '较上月'
  return '较前 7 天'
})
const dateRangeText = computed(() => {
  if (!data.value) return ''
  const w = data.value.window
  return w.date_from === w.date_to ? `${w.date_from}（今日）` : `${w.date_from} 至 ${w.date_to}`
})
const trendOption = computed(() =>
  overviewTrendOption(data.value?.trend ?? [], trendMetric.value, palette.value),
)
const isTrendEmpty = computed(() => {
  const pts = data.value?.trend ?? []
  if (!pts.length) return true
  if (trendMetric.value === 'uv') return pts.every(p => p.uv === 0)
  if (trendMetric.value === 'pv') return pts.every(p => p.pv === 0)
  if (trendMetric.value === 'duration') return pts.every(p => p.duration_seconds === 0)
  return pts.every(p => p.actions === 0)
})
const trendSubtitle = computed(() =>
  data.value?.window.granularity === 'hour'
    ? '按小时统计今日平台活跃变化，悬浮查看 4 项完整指标'
    : '按日统计所选周期活跃变化，悬浮查看 4 项完整指标',
)

let loadSeq = 0
async function load(): Promise<void> {
  const seq = ++loadSeq
  loading.value = true
  try {
    const resp = await getPlatformOverview({
      preset: preset.value,
      module_key: moduleKey.value,
      hide_admin: hideAdmin.value,
    })
    if (seq !== loadSeq) return
    data.value = resp
    error.value = ''
  } catch (cause) {
    if (seq === loadSeq) error.value = errorMessage(cause, '概览数据加载失败，请重试')
  } finally {
    if (seq === loadSeq) loading.value = false
  }
}

function selectPreset(next: Exclude<OverviewPreset, 'custom'>): void {
  if (preset.value === next) return
  preset.value = next
  void load()
}

function onFilterChange(): void {
  void load()
}

// 抽屉里的在线列表、员工足迹共用一个序号：先点 A 再点 B，A 后回来的结果不能盖掉 B。
let drawerSeq = 0

async function openOnlineDrawer(): Promise<void> {
  const seq = ++drawerSeq
  drawerMode.value = 'online'
  drawerVisible.value = true
  drawerLoading.value = true
  try {
    const resp = await getOnlineUsers({ module_key: moduleKey.value, hide_admin: hideAdmin.value })
    if (seq === drawerSeq) onlineUsers.value = resp.items
  } catch (cause) {
    if (seq === drawerSeq) ElMessage.error(errorMessage(cause, '加载实时在线列表失败'))
  } finally {
    if (seq === drawerSeq) drawerLoading.value = false
  }
}

async function openUserDrawer(userId: string): Promise<void> {
  const seq = ++drawerSeq
  drawerMode.value = 'user'
  drawerVisible.value = true
  drawerLoading.value = true
  footprint.value = null
  try {
    const resp = await getEmployeeFootprint(userId, {
      preset: preset.value,
      module_key: moduleKey.value,
    })
    if (seq === drawerSeq) footprint.value = resp
  } catch (cause) {
    if (seq === drawerSeq) ElMessage.error(errorMessage(cause, '加载员工足迹失败'))
  } finally {
    if (seq === drawerSeq) drawerLoading.value = false
  }
}

const { exporting, onExport } = useExcelExport({
  path: '/audit/overview/export',
  filename: () => {
    const w = data.value?.window
    return w ? `平台概览_${w.date_from}_${w.date_to}.xlsx` : '平台概览.xlsx'
  },
  filters: () => ({
    preset: preset.value,
    module_key: moduleKey.value,
    hide_admin: String(hideAdmin.value),
  }),
})

onMounted(() => void load())
</script>

<template>
  <div class="ov-page">
    <div class="ov-control-bar">
      <div class="ov-control-inner">
        <div class="ov-control-left">
          <div
            class="ov-seg"
            role="group"
            aria-label="统计周期"
          >
            <button
              v-for="opt in PRESET_OPTIONS"
              :key="opt.value"
              type="button"
              class="ov-seg-btn"
              :class="{ 'is-active': preset === opt.value }"
              @click="selectPreset(opt.value)"
            >
              {{ opt.label }}
            </button>
          </div>

          <el-select
            v-model="moduleKey"
            style="width: 128px"
            aria-label="按模块筛选"
            @change="onFilterChange"
          >
            <el-option
              v-for="opt in MODULE_OPTIONS"
              :key="opt.value"
              :label="opt.label"
              :value="opt.value"
            />
          </el-select>

          <span
            v-if="dateRangeText"
            class="ov-date-pill"
          >
            <el-icon><Calendar /></el-icon>
            <span>{{ dateRangeText }}</span>
          </span>
        </div>

        <div class="ov-control-right">
          <label
            class="ov-toggle-pill"
            title="默认排除系统管理员账号，更真实反映业务团队使用情况"
          >
            <input
              v-model="hideAdmin"
              type="checkbox"
              @change="onFilterChange"
            >
            <span>隐藏管理员账号</span>
          </label>

          <el-popover
            placement="bottom-end"
            :width="368"
            trigger="click"
          >
            <template #reference>
              <el-button>
                <el-icon><InfoFilled /></el-icon>
                <span>口径说明</span>
              </el-button>
            </template>
            <div class="ov-caliber-list">
              <div class="ov-caliber-title">
                数据统计口径说明
              </div>
              <div><strong>有效在线时长</strong>：仅在浏览器标签页前台可见、且 5 分钟内有键鼠/滚动交互时计时，切屏或挂机自动暂停。</div>
              <div><strong>访问人数（UV）与浏览量（PV）</strong>：切换业务页面即计 1 次浏览；所选周期内有浏览或业务操作计为活跃员工。</div>
              <div><strong>业务操作次数</strong>：汇总自全平台操作日志，涵盖上传、下载、预览、审核、编辑、导出、批量任务等实际业务动作。</div>
            </div>
          </el-popover>

          <el-button
            v-if="canExport"
            :loading="exporting"
            @click="onExport"
          >
            <el-icon><Download /></el-icon>
            <span>导出 Excel</span>
          </el-button>
        </div>
      </div>
    </div>

    <div class="ov-container">
      <el-alert
        v-if="error"
        type="error"
        show-icon
        :closable="false"
        :title="error"
      >
        <template #default>
          <el-button
            size="small"
            link
            type="primary"
            @click="load"
          >
            重新加载
          </el-button>
        </template>
      </el-alert>

      <template v-if="loading && !data">
        <CardSkeleton :count="5" />
        <ChartSkeleton />
        <TableSkeleton />
      </template>

      <template v-else-if="data">
        <OverviewKpiRow
          :kpis="data.kpis"
          :prev-label="prevLabel"
          :hide-admin="hideAdmin"
          @open-online="openOnlineDrawer"
        />

        <section class="ov-mid-grid">
          <div class="ov-panel">
            <div class="ov-panel-head">
              <div class="ov-panel-title-wrap">
                <div class="ov-panel-title">
                  活跃趋势
                </div>
                <div class="ov-panel-sub">
                  {{ trendSubtitle }}
                </div>
              </div>
              <div class="ov-seg">
                <button
                  v-for="tab in TREND_TABS"
                  :key="tab.key"
                  type="button"
                  class="ov-seg-btn"
                  :class="{ 'is-active': trendMetric === tab.key }"
                  @click="trendMetric = tab.key"
                >
                  {{ tab.label }}
                </button>
              </div>
            </div>
            <div class="ov-panel-body ov-trend-body">
              <div class="ov-trend-stage">
                <BaseChart
                  :option="trendOption"
                  height="360px"
                  label="平台活跃趋势图"
                />
                <div
                  v-if="isTrendEmpty"
                  class="ov-chart-empty"
                >
                  当前筛选条件下暂无趋势数据
                </div>
              </div>
            </div>
          </div>

          <OverviewModuleRank
            :modules="data.modules"
            :selected-module="moduleKey"
          />
        </section>

        <OverviewEmployeeTable
          :employees="data.employees"
          @select-user="openUserDrawer"
        />
      </template>
    </div>

    <OverviewDetailDrawer
      v-model:visible="drawerVisible"
      :mode="drawerMode"
      :loading="drawerLoading"
      :online-users="onlineUsers"
      :footprint="footprint"
      @select-user="openUserDrawer"
    />
  </div>
</template>
