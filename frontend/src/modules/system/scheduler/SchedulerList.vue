<script setup lang="ts">
import type { RouteLocationRaw } from 'vue-router'
import { computed, onMounted, onBeforeUnmount, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Refresh } from '@element-plus/icons-vue'
import { listAiTasks, type AiTask } from '@/api/aiTagging'
import { listJobs, triggerJob, updateJob, type ScheduledJob, type SchedulerOverview, type WorkerStatus } from '@/api/scheduler'
import { errorMessage } from '@/api/errors'
import { useAuthStore } from '@/stores/auth'
import { formatTime } from '@/utils/time'
import ListPage from '@/components/ListPage.vue'
import TableSkeleton from '@/components/TableSkeleton.vue'
import ColumnPicker from '@/components/ColumnPicker.vue'
import type { DataColumn } from '@/components/dataColumns'
import JobSettingsDrawer from './JobSettingsDrawer.vue'
import SchedulerHistoryDrawer from './SchedulerHistoryDrawer.vue'
import { TASK_INTRO, formatYuan, taskOfJob } from './aiTagging'
import { CRAWLER_CONFIG_JOB, configProgress } from './crawlerConfig'
import { SESSION_CLEANUP_JOB, cleanupProgress } from './sessionCleanup'
import { AUDIT_CLEANUP_JOB, auditCleanupProgress } from './auditCleanup'
import { TENDER_STATS_JOB, tenderStatsProgress } from './tenderStats'
import { STATUS_TEXT, lastFailureReason, statusType, type RunStatus } from './runStatus'
import { useSchedulerHistory } from './useSchedulerHistory'

const auth = useAuthStore()
const canManage = computed(() => auth.canFull('system.scheduler'))
/** 会花钱的任务（AI 打标）除了任务调度，还要它自己的资源可管理才能启用、改设置、立即执行。 */
const canChange = (job: ScheduledJob) => canManage.value && (!job.cost_resource || auth.canFull(job.cost_resource))
const overview = ref<SchedulerOverview | null>(null)
// 任务分散在各服务的执行进程里：哪个服务离线或取不到就点名，不影响看其他服务的任务。
const offline = computed(() => overview.value?.workers.filter(worker => !worker.online) ?? [])
/** 顶部写的是执行进程在不在线；每个任务启没启用另算，不然任务全停着也显示「运行中」。 */
const planText = computed(() => {
  const items = overview.value?.items ?? []
  const enabled = items.filter(job => job.enabled).length
  return enabled === items.length ? `${enabled} 个任务都已启用` : `已启用 ${enabled} 个任务，${items.length - enabled} 个停用`
})
const latestHeartbeat = computed(() =>
  overview.value?.workers.map(worker => worker.heartbeat_at ?? '').sort().at(-1) || null)
function offlineText(worker: WorkerStatus): string {
  return worker.error ? `${worker.service}：${worker.error}` : `${worker.service}的执行进程暂未连接，任务保留在队列中，恢复后自动处理`
}
// 政策 AI 打标三个任务的设置、今天花费和进度，按调度编码对到任务行上。
const aiTasks = ref<AiTask[]>([])
const loading = ref(false)
const loadError = ref('')
const pending = ref('')
// 计划和下次时间、状态和结束时间各并成一列，六列在常见宽度下一屏放下。
const columns: DataColumn[] = [
  { prop: 'name', label: '任务名称', minWidth: 180 },
  { prop: 'plan', label: '每日计划', minWidth: 230 },
  { prop: 'status', label: '最近执行', minWidth: 200 },
  { prop: 'cost', label: '今日费用 / 上限', width: 150 },
  { prop: 'watermark', label: '数据进度', fullLabel: '数据进度：爬虫是源数据的入库时间，类型判断是读到的采集日，其余打标任务是还有多少待办，清理类是上次处理了多少，招中标统计是统计表算到哪天', minWidth: 190 },
]
const defaults = columns.map(col => col.prop)
const selected = ref([...defaults])
const visibleColumns = computed(() => columns.filter(col => selected.value.includes(col.prop)))
function aiTask(job: ScheduledJob): AiTask | null {
  return aiTasks.value.find(task => task.job_code === job.code) ?? null
}
/** 数据进度：爬虫是源数据入库时间；类型判断是读到的采集日和排队重判的条数；解读、市场机会是待办条数。 */
// 各任务自己的「数据进度」写法；打标任务按设置里的读取进度和待办写。
const PROGRESS: Record<string, (job: ScheduledJob) => string> = {
  crawler: job => formatTime(job.watermark),
  [CRAWLER_CONFIG_JOB]: job => configProgress(job.last_run),
  [SESSION_CLEANUP_JOB]: job => cleanupProgress(job.last_run),
  [AUDIT_CLEANUP_JOB]: job => auditCleanupProgress(job.last_run),
  [TENDER_STATS_JOB]: job => tenderStatsProgress(job.last_run),
}
/** 按待办做的打标任务，「数据进度」写还有多少待办。 */
const PENDING_TEXT: Record<string, (count: number) => string> = {
  interpret: count => `待解读 ${count} 条`,
  opportunity: count => `待补 ${count} 条`,
  scenario: count => `待找相似 ${count} 个场景`,
  enrich: count => `待补描述 ${count} 个场景`,
}
function progress(job: ScheduledJob): string {
  const own = PROGRESS[job.code]
  if (own) return own(job)
  const task = aiTask(job)
  if (!task) return '—'
  const pendingText = PENDING_TEXT[task.code]
  if (pendingText) return task.pending ? pendingText(task.pending) : '没有待办'
  const read = task.cursor_date ? `读到 ${task.cursor_date}` : '—'
  return task.pending ? `${read} · 待重判 ${task.pending}` : read
}
/** 待办点进去看的就是这几条：基础标签按「打标状态」筛好，新增场景进新增场景审核，补描述进码表按「补充状态」筛好。没有查看权限时只显示文字。 */
const PENDING_LINKS: Record<string, { resource: string; to: RouteLocationRaw }> = {
  type: { resource: 'policy.base_tags', to: { name: 'policy-base-tags', query: { ai_status: '等待重新判断类型' } } },
  interpret: { resource: 'policy.base_tags', to: { name: 'policy-base-tags', query: { ai_status: '待解读' } } },
  opportunity: { resource: 'policy.base_tags', to: { name: 'policy-base-tags', query: { ai_status: '待补市场机会' } } },
  scenario: { resource: 'policy.scenario_candidates', to: { name: 'policy-scenario-candidates' } },
  enrich: { resource: 'codebook.scenarios', to: { name: 'codebook-scenarios', query: { enrich_status: '待补充' } } },
}
function pendingLink(job: ScheduledJob): RouteLocationRaw | null {
  const task = aiTask(job)
  const link = task?.pending ? PENDING_LINKS[task.code] : undefined
  return link && auth.canRead(link.resource) ? link.to : null
}
function cost(job: ScheduledJob): string {
  const task = aiTask(job)
  return task ? `${formatYuan(task.spent_today)} / ${formatYuan(task.daily_cost_limit)}` : '—'
}
/** 「2026-10-22 17:01:10」只留月日时分，并在一列里放得下。 */
function short(value: string | null | undefined): string {
  const text = formatTime(value)
  return text.length >= 16 ? text.slice(5, 16) : text
}
/** 每日计划开关旁边：启用写下次什么时候跑（日期带时刻），停用写原定时刻。列窄，写短。 */
function planNote(job: ScheduledJob): string {
  if (!job.enabled) return `已停用，原定每天 ${job.daily_time}`
  return job.next_run_at ? `下次 ${short(job.next_run_at)}` : `每天 ${job.daily_time}`
}
/** 最近执行旁边一行：执行中的打标任务写模型答到第几条，失败写原因，结束了写结束时间。 */
function runNote(job: ScheduledJob): string {
  const current = job.active_run ? aiTask(job)?.current : null
  if (current) return current.total ? `${current.done ?? 0} / ${current.total} 条` : current.stage_name
  return lastFailureReason(job.last_run) || (job.last_run?.finished_at ? short(job.last_run.finished_at) : '')
}
function cell(job: ScheduledJob, prop: string) {
  if (prop === 'name') return job.name
  if (prop === 'cost') return cost(job)
  if (prop === 'watermark') return progress(job)
  return ''
}
let disposed = false
let loadSequence = 0
async function load(quiet = false) {
  if (loading.value) return
  loading.value = !quiet
  const current = ++loadSequence
  try {
    // 打标设置取不到（如 ai-service 维护）不影响看任务列表，保留上一次的数据。
    const [data, tasks] = await Promise.all([
      listJobs(cause => errorMessage(cause, '服务暂不可用')),
      listAiTasks().catch(() => null),
    ])
    if (!disposed && current === loadSequence) {
      overview.value = data
      if (tasks) aiTasks.value = tasks.items
      loadError.value = ''
    }
  } catch (e) {
    if (!disposed && current === loadSequence) loadError.value = errorMessage(e, '任务加载失败，请重试')
  } finally { if (current === loadSequence) loading.value = false }
}
async function execute(job: ScheduledJob) {
  if (pending.value) return
  const task = taskOfJob(job.code)
  const sync = job.code === 'crawler' || job.code === CRAWLER_CONFIG_JOB
  const [message, title] = task
    ? [`${TASK_INTRO[task]}会产生模型费用，按这个任务的每日上限封顶。`, `立即执行一批「${job.name}」？`]
    : sync
      ? [`按上次成功水位补齐「${job.name}」的数据，不改变每日计划。`, '立即执行增量同步？']
      : ['立即执行一次，不改变每日计划。', `立即执行「${job.name}」？`]
  const ok = await ElMessageBox.confirm(message, title,
    { confirmButtonText: '开始执行', cancelButtonText: '取消', type: 'info' }).then(() => true, () => false)
  if (!ok) return
  pending.value = job.code
  try {
    await triggerJob(job.code, { base: job.base })
    ElMessage.success('任务已加入队列，执行进程会自动处理')
    await load()
  } catch (e) { ElMessage.error(errorMessage(e, '提交失败')) }
  finally { pending.value = '' }
}
const toggling = ref('')
/** 列表上直接启停每日计划。打标任务启用后每天自动花钱，先确认；停用立即生效。 */
async function toggle(job: ScheduledJob, enabled: boolean) {
  if (toggling.value) return
  if (enabled && taskOfJob(job.code)) {
    const ok = await ElMessageBox.confirm(
      `启用后每天 ${job.daily_time}（北京时间）自动执行一批「${job.name}」，会产生模型费用，按这个任务的每日上限封顶。`,
      `启用「${job.name}」的每日计划？`,
      { confirmButtonText: '启用', cancelButtonText: '取消', type: 'warning' },
    ).then(() => true, () => false)
    if (!ok) return
  }
  toggling.value = job.code
  try {
    await updateJob(job.code, { enabled, daily_time: job.daily_time, version: job.version }, { base: job.base })
    ElMessage.success(enabled ? `已启用，每天 ${job.daily_time} 执行` : '已停用每日计划，排队中的执行已取消')
  } catch (e) { ElMessage.error(errorMessage(e, '切换失败，请刷新后重试')) }
  finally {
    toggling.value = ''
    await load()
  }
}
const settings = ref<InstanceType<typeof JobSettingsDrawer>>()
function edit(job: ScheduledJob) {
  settings.value?.open(job, aiTask(job))
}
const history = useSchedulerHistory()
let timer: ReturnType<typeof setTimeout> | undefined
async function poll() {
  if (!document.hidden) {
    await load(true)
    if (history.visible.value && !history.loading.value) await history.load(true)
  }
  if (!disposed) timer = setTimeout(() => { void poll() }, 5000)
}
onMounted(async () => { await load(); if (!disposed) timer = setTimeout(() => { void poll() }, 5000) })
onBeforeUnmount(() => { disposed = true; history.stop(); clearTimeout(timer) })
</script>

<template>
  <div class="scheduler-page">
    <div
      class="scheduler-strip"
      role="status"
    >
      <div>
        <el-tag
          :type="overview && !offline.length ? 'success' : 'warning'"
          effect="plain"
        >
          {{ !overview ? '正在检查调度状态' : !offline.length ? '执行进程在线' : `${offline.length} 个服务的执行进程离线` }}
        </el-tag>
        <span>{{ overview ? `${planText} · ` : '' }}每日按北京时间执行 · 自动补齐缺失增量</span>
      </div>
      <span v-if="latestHeartbeat && !offline.length">最近心跳 {{ formatTime(latestHeartbeat) }}</span>
    </div>
    <el-alert
      v-for="worker in offline"
      :key="worker.service"
      :title="offlineText(worker)"
      type="warning"
      :closable="false"
      show-icon
    />
    <ListPage
      title="任务调度"
      :total="overview?.items.length ?? 0"
      :page="1"
      :page-size="20"
      hide-pager
      :loading="loading"
      :error="loadError"
      @retry="load()"
    >
      <template #tools>
        <el-button
          :icon="Refresh"
          :loading="loading"
          @click="load()"
        >
          刷新
        </el-button>
        <ColumnPicker
          v-model="selected"
          :columns="columns"
          :defaults="defaults"
        />
      </template>
      <TableSkeleton
        v-if="loading && !overview?.items?.length"
        :columns="visibleColumns.length || 7"
        :has-actions="true"
      />
      <el-table
        v-else
        :data="overview?.items ?? []"
        class="data-table"
        :class="{ 'is-refreshing': loading }"
        row-key="code"
        empty-text="暂无任务，请联系管理员初始化任务配置"
      >
        <el-table-column
          v-for="col in visibleColumns"
          :key="col.prop"
          :label="col.label"
          :width="col.width"
          :min-width="col.minWidth"
          show-overflow-tooltip
        >
          <template #header>
            <span :title="col.fullLabel || col.label">{{ col.label }}</span>
          </template>
          <template #default="{ row }">
            <span
              v-if="col.prop === 'plan'"
              class="job-cell"
            >
              <el-switch
                v-if="canChange(row)"
                :model-value="row.enabled"
                :loading="toggling === row.code"
                :disabled="!!toggling && toggling !== row.code"
                :aria-label="`${row.name}每日自动执行`"
                @change="(value: string | number | boolean) => toggle(row, Boolean(value))"
              />
              <el-tag
                v-else
                :type="row.enabled ? 'success' : 'info'"
                size="small"
              >
                {{ row.enabled ? '已启用' : '已停用' }}
              </el-tag>
              <span class="job-cell__note">{{ planNote(row) }}</span>
            </span>
            <span
              v-else-if="col.prop === 'status'"
              class="job-cell"
            >
              <el-tag
                :type="statusType(row.last_run?.status)"
                size="small"
              >
                {{ row.last_run ? STATUS_TEXT[row.last_run.status as RunStatus] : '尚未执行' }}
              </el-tag>
              <span class="job-cell__note">{{ runNote(row) }}</span>
            </span>
            <router-link
              v-else-if="col.prop === 'watermark' && pendingLink(row)"
              class="job-cell__link"
              :to="pendingLink(row)!"
            >
              {{ cell(row, col.prop) }}
            </router-link>
            <span v-else>{{ cell(row, col.prop) }}</span>
          </template>
        </el-table-column>
        <el-table-column
          label="操作"
          width="236"
          class-name="table-action"
        >
          <template #default="{ row }">
            <div class="row-actions">
              <button
                v-if="canChange(row)"
                type="button"
                class="row-action"
                :disabled="!!row.active_run || !!pending"
                @click="execute(row)"
              >
                {{ pending === row.code ? '提交中…' : '立即执行' }}
              </button>
              <button
                v-if="canChange(row)"
                type="button"
                class="row-action row-action--primary"
                @click="edit(row)"
              >
                设置
              </button>
              <button
                type="button"
                class="row-action"
                @click="history.open(row)"
              >
                执行记录
              </button>
            </div>
          </template>
        </el-table-column>
      </el-table>
    </ListPage>
    <!-- 页面底下只留一句；每个任务做什么写在它的「设置」里，「数据进度」的含义在表头悬停可见（2026-11-03 原来三行说明太密） -->
    <p class="scheduler-note">
      五个 AI 打标任务彼此独立，前一步没跑、后一步就没有待办，各做什么点「设置」看；失败自动重试 2 次，同一任务不会同时跑两次。
    </p>
    <JobSettingsDrawer
      ref="settings"
      @saved="load()"
    />
    <SchedulerHistoryDrawer :history="history" />
  </div>
</template>

<style scoped>
.scheduler-strip, .scheduler-strip > div { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 12px; }
.scheduler-strip {
  padding: 12px 16px; margin-bottom: 10px; border: 1px solid var(--zt-border);
  background: var(--zt-panel); border-radius: var(--zt-radius); box-shadow: var(--zt-shadow);
  color: var(--zt-ink-500); font-size: 13px;
}
.job-cell { display: inline-flex; align-items: center; gap: 8px; }
.job-cell__note { color: var(--zt-ink-500); font-size: 12px; font-variant-numeric: tabular-nums; }
.job-cell__link { color: var(--zt-blue-600); font-weight: 500; text-decoration: none; }
.job-cell__link:hover { text-decoration: underline; }
.scheduler-note { color: var(--zt-ink-500); font-size: 12.5px; line-height: 1.7; margin: 12px 2px 0; }
.scheduler-page :deep(.list-page) { min-height: 0; max-height: none; }
.scheduler-page :deep(.list-page__results) { flex: none; height: auto; max-height: max(360px, calc(100dvh - 250px)); }
.scheduler-page :deep(.list-page__results .scroll-port__view) { flex: 0 1 auto; }
</style>
