<script setup lang="ts">
import type { EmployeeFootprintResponse, OnlineUserItem } from '@/api/overview'
import {
  avatarColorVar,
  formatDuration,
  formatHoursShort,
  formatTimelineRange,
  moduleColorVar,
} from './overview'

defineProps<{
  visible: boolean
  mode: 'online' | 'user'
  loading: boolean
  onlineUsers: OnlineUserItem[]
  footprint: EmployeeFootprintResponse | null
}>()

const emit = defineEmits<{
  'update:visible': [value: boolean]
  selectUser: [userId: string]
}>()
</script>

<template>
  <el-drawer
    :model-value="visible"
    size="520px"
    destroy-on-close
    @update:model-value="emit('update:visible', $event)"
  >
    <template #header>
      <div v-if="mode === 'online'">
        <div style="display: flex; align-items: center; gap: 8px; font-size: 16px; font-weight: 700; color: var(--zt-ink-900)">
          <span class="ov-live-dot" />
          当前在线动态（{{ onlineUsers.length }} 人）
        </div>
        <div style="font-size: 12px; color: var(--zt-ink-500); margin-top: 4px">
          展示最近 5 分钟内有前台交互的在线员工，点击可查看个人详细足迹
        </div>
      </div>
      <div
        v-else-if="footprint"
        style="display: flex; align-items: center; gap: 12px"
      >
        <div
          class="ov-avatar"
          style="width: 38px; height: 38px; font-size: 14px"
          :style="{ background: avatarColorVar(footprint.user.username) }"
        >
          {{ footprint.user.display_name.slice(0, 1) }}
          <span
            class="ov-status-dot"
            :class="{ 'is-online': footprint.user.online }"
          />
        </div>
        <div>
          <div style="display: flex; align-items: center; gap: 8px">
            <strong style="font-size: 16px; color: var(--zt-ink-900)">{{ footprint.user.display_name }}</strong>
            <span class="ov-role-tag">{{ footprint.user.roles.join(' / ') || '未分配角色' }}</span>
          </div>
          <div
            style="font-size: 12px; margin-top: 3px"
            :style="{ color: footprint.user.online ? 'var(--zt-success-text)' : 'var(--zt-ink-500)' }"
          >
            <template v-if="footprint.user.online">
              当前在线 · 正在看「{{ footprint.user.current_module_name }} · {{ footprint.user.current_page_title }}」（已停留 {{ formatDuration(footprint.user.live_stay_seconds) }}）
            </template>
            <template v-else>
              统计周期：{{ footprint.window.date_from }} 至 {{ footprint.window.date_to }}
            </template>
          </div>
        </div>
      </div>
      <div v-else>
        加载中...
      </div>
    </template>

    <div
      v-loading="loading"
      style="min-height: 220px"
    >
      <!-- 在线列表模式 -->
      <template v-if="mode === 'online'">
        <div
          v-if="!onlineUsers.length"
          class="ov-muted"
          style="padding: 24px 0; text-align: center"
        >
          当前筛选条件下暂无在线员工
        </div>
        <div
          v-else
          style="display: flex; flex-direction: column; gap: 10px"
        >
          <div
            v-for="item in onlineUsers"
            :key="item.user_id"
            class="ov-online-card"
            @click="emit('selectUser', item.user_id)"
          >
            <div class="ov-emp-cell">
              <div
                class="ov-avatar"
                :style="{ background: avatarColorVar(item.username) }"
              >
                {{ item.display_name.slice(0, 1) }}
                <span class="ov-status-dot is-online" />
              </div>
              <div class="ov-emp-info">
                <span class="ov-emp-name">{{ item.display_name }}</span>
                <span style="font-size: 12px; color: var(--zt-ink-700)">
                  正在看：<strong>{{ item.module_name }} · {{ item.page_title }}</strong>
                </span>
              </div>
            </div>
            <div style="text-align: right; flex-shrink: 0">
              <div style="font-size: 12.5px; font-weight: 650; color: var(--zt-blue-600)">
                已停留 {{ formatDuration(item.stay_seconds) }}
              </div>
              <div class="ov-muted">
                查看足迹 ›
              </div>
            </div>
          </div>
        </div>
      </template>

      <!-- 员工个人足迹模式 -->
      <template v-else-if="footprint">
        <div class="ov-mini-kpis">
          <div class="ov-mini-kpi">
            <div class="ov-mini-kpi-label">
              有效在线时长
            </div>
            <div class="ov-mini-kpi-val">
              {{ formatHoursShort(footprint.summary.duration_seconds) }}
            </div>
          </div>
          <div class="ov-mini-kpi">
            <div class="ov-mini-kpi-label">
              页面浏览量
            </div>
            <div class="ov-mini-kpi-val">
              {{ footprint.summary.pv }} 次
            </div>
          </div>
          <div class="ov-mini-kpi">
            <div class="ov-mini-kpi-label">
              业务操作数
            </div>
            <div class="ov-mini-kpi-val">
              {{ footprint.summary.actions }} 次
            </div>
          </div>
          <div class="ov-mini-kpi">
            <div class="ov-mini-kpi-label">
              活跃天数
            </div>
            <div class="ov-mini-kpi-val">
              {{ footprint.summary.active_days }}/{{ footprint.summary.max_days }} 天
            </div>
          </div>
        </div>

        <div class="ov-drawer-sec">
          <h4 class="ov-drawer-sec-title">
            <span>停留模块与页面分布</span>
            <span class="ov-muted">按有效停留时长排序</span>
          </h4>
          <div
            v-if="!footprint.page_breakdown.length"
            class="ov-muted"
          >
            当前所选周期内暂无页面访问记录
          </div>
          <div
            v-else
            class="ov-rank-list"
          >
            <div
              v-for="page in footprint.page_breakdown"
              :key="page.page_path"
              class="ov-rank-item"
              style="margin: 0; padding: 4px 0"
            >
              <div class="ov-rank-top">
                <span
                  class="ov-rank-name"
                  style="font-size: 13px"
                >
                  <span
                    class="ov-rank-dot"
                    :style="{ background: moduleColorVar(page.module_key) }"
                  />
                  {{ page.module_name }} · {{ page.page_title }}
                </span>
                <span
                  class="ov-rank-val"
                  style="font-size: 12.5px"
                >
                  {{ formatDuration(page.duration_seconds) }}（{{ page.pct }}%）
                </span>
              </div>
              <div class="ov-bar-track">
                <div
                  class="ov-bar-fill"
                  :style="{ width: `${Math.max(4, page.pct)}%`, background: moduleColorVar(page.module_key) }"
                />
              </div>
              <div class="ov-rank-meta">
                <span>浏览 {{ page.pv }} 次</span>
              </div>
            </div>
          </div>
        </div>

        <div class="ov-drawer-sec">
          <h4 class="ov-drawer-sec-title">
            <span>近期行为足迹</span>
            <span class="ov-muted">页面停留 + 业务操作合并呈现</span>
          </h4>
          <div
            v-if="!footprint.timeline.length"
            class="ov-muted"
          >
            当前周期内暂无行为足迹
          </div>
          <div
            v-else
            class="ov-timeline"
          >
            <div
              v-for="(item, idx) in footprint.timeline"
              :key="`${item.started_at}-${idx}`"
              class="ov-tl-card"
            >
              <span
                class="ov-tl-dot"
                :style="{ background: moduleColorVar(item.module_key) }"
              />
              <div class="ov-tl-top">
                <span class="ov-tl-time">{{ formatTimelineRange(item.started_at, item.ended_at, item.ongoing) }}</span>
                <span
                  v-if="item.duration_seconds > 0"
                  class="ov-tl-dur"
                >
                  停留 {{ formatDuration(item.duration_seconds) }}
                </span>
              </div>
              <div class="ov-tl-place">
                {{ item.module_name }} · {{ item.page_title }}
              </div>
              <div class="ov-tl-desc">
                {{ item.description }}
              </div>
            </div>
          </div>
        </div>
      </template>
    </div>
  </el-drawer>
</template>
