<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { Download, Search } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'

import { downloadFile } from '@/api/download'
import { errorMessage } from '@/api/errors'
import { listPermissionHolders, listResourceTree } from '@/api/system'
import type { PermissionHolderItem, PermissionHoldersResponse, ResourceNode } from '@/api/types'
import TableSkeleton from '@/components/TableSkeleton.vue'
import { formatGrantLevel, isThinktankDownloadCode } from '@/permissions/catalog'
import {
  buildHolderResourceGroups,
  defaultHolderOption,
  formatHolderFilename,
  holderLevelTagType,
  type ActiveGrantLevel,
  type HolderResourceOption,
} from '@/permissions/holderOptions'
import { useAuthStore } from '@/stores/auth'

const visible = defineModel<boolean>({ required: true })
const auth = useAuthStore()
const router = useRouter()

const canOpenUser = computed(() => auth.canRead('system.users'))

const tree = ref<ResourceNode[]>([])
const loadingTree = ref(false)
const selectedCode = ref('')
const minLevel = ref<ActiveGrantLevel>('READ')
const keyword = ref('')
const includeDisabled = ref(false)

const loading = ref(false)
const exporting = ref(false)
const loadError = ref('')
const result = ref<PermissionHoldersResponse | null>(null)

const optionGroups = computed(() => buildHolderResourceGroups(tree.value))
const optionMap = computed(() => {
  const map = new Map<string, HolderResourceOption>()
  for (const group of optionGroups.value) {
    for (const opt of group.options) map.set(opt.code, opt)
  }
  return map
})
const activeOption = computed(() => optionMap.value.get(selectedCode.value) ?? null)
const isDownloadSelected = computed(() => isThinktankDownloadCode(selectedCode.value))
const holders = computed<PermissionHolderItem[]>(() => result.value?.items ?? [])

let querySeq = 0
let debounceTimer: number | null = null

async function ensureTreeLoaded(): Promise<void> {
  if (tree.value.length || loadingTree.value) return
  loadingTree.value = true
  loadError.value = ''
  try {
    const res = await listResourceTree()
    tree.value = res.tree
    if (!selectedCode.value) {
      const def = defaultHolderOption(optionGroups.value)
      if (def) selectedCode.value = def.code
    }
  } catch (error) {
    loadError.value = errorMessage(error, '暂时无法加载权限目录，请稍后重试。')
  } finally {
    loadingTree.value = false
  }
}

async function fetchHolders(): Promise<void> {
  const code = selectedCode.value
  if (!code) return
  const seq = ++querySeq
  loading.value = true
  loadError.value = ''
  try {
    const data = await listPermissionHolders({
      resource_code: code,
      level: minLevel.value,
      keyword: keyword.value.trim() || undefined,
      include_disabled: includeDisabled.value || undefined,
    })
    if (seq !== querySeq) return
    result.value = data
  } catch (error) {
    if (seq === querySeq) loadError.value = errorMessage(error, '查询权限持有人员失败，请稍后重试。')
  } finally {
    if (seq === querySeq) loading.value = false
  }
}

function scheduleFetch(): void {
  if (debounceTimer !== null) window.clearTimeout(debounceTimer)
  debounceTimer = window.setTimeout(() => {
    debounceTimer = null
    if (visible.value && selectedCode.value) void fetchHolders()
  }, 220)
}

watch(visible, async (open) => {
  if (!open) return
  await ensureTreeLoaded()
  if (selectedCode.value) void fetchHolders()
})

watch(selectedCode, (code) => {
  const opt = optionMap.value.get(code)
  if (opt && !opt.filterLevels.some(f => f.value === minLevel.value)) {
    minLevel.value = 'READ'
  }
  if (visible.value && code) void fetchHolders()
})

watch([minLevel, includeDisabled], () => {
  if (visible.value && selectedCode.value) void fetchHolders()
})

watch(keyword, () => {
  if (visible.value && selectedCode.value) scheduleFetch()
})

onBeforeUnmount(() => {
  if (debounceTimer !== null) window.clearTimeout(debounceTimer)
})

function openUser(userId: string): void {
  if (!canOpenUser.value) return
  visible.value = false
  void router.push({ name: 'system-user-detail', params: { id: userId } })
}

async function onExport(): Promise<void> {
  if (!selectedCode.value || exporting.value) return
  exporting.value = true
  try {
    const filename = formatHolderFilename(result.value?.resource.name ?? activeOption.value?.label ?? selectedCode.value)
    await downloadFile('/system/permissions/holders/export', filename, {
      resource_code: selectedCode.value,
      level: minLevel.value,
      keyword: keyword.value.trim() || undefined,
      include_disabled: includeDisabled.value ? 'true' : undefined,
    })
    ElMessage.success('已导出权限人员清单')
  } catch (error) {
    ElMessage.error(errorMessage(error, '导出失败'))
  } finally {
    exporting.value = false
  }
}
</script>

<template>
  <el-drawer
    v-model="visible"
    title="按权限查人"
    size="min(920px, 100vw)"
    append-to-body
    class="holders-drawer"
  >
    <p class="holders__intro">
      选定任意模块、下载权限或智库数据范围，一键反查当前拥有该权限的所有人员及授权来源（角色或单独授权），支持直接导出审计清单。
    </p>

    <div class="holders__filters">
      <el-select
        v-model="selectedCode"
        filterable
        :loading="loadingTree"
        placeholder="搜索并选择权限项"
        aria-label="选择权限项"
        class="holders__resource-select"
      >
        <el-option-group
          v-for="group in optionGroups"
          :key="group.label"
          :label="group.label"
        >
          <el-option
            v-for="opt in group.options"
            :key="opt.code"
            :label="opt.label"
            :value="opt.code"
          />
        </el-option-group>
      </el-select>

      <el-radio-group
        v-if="activeOption && activeOption.filterLevels.length > 1"
        v-model="minLevel"
        size="small"
        class="holders__levels"
        aria-label="能力档位筛选"
      >
        <el-radio-button
          v-for="opt in activeOption.filterLevels"
          :key="opt.value"
          :value="opt.value"
        >
          {{ opt.label }}
        </el-radio-button>
      </el-radio-group>
    </div>

    <div class="holders__toolbar">
      <div class="holders__toolbar-left">
        <el-input
          v-model="keyword"
          clearable
          size="small"
          placeholder="按姓名、账号或部门筛选"
          aria-label="按人员筛选"
          class="holders__search"
        >
          <template #prefix>
            <el-icon><Search /></el-icon>
          </template>
        </el-input>
        <el-checkbox v-model="includeDisabled">
          含停用账号
        </el-checkbox>
      </div>
      <el-button
        size="small"
        type="primary"
        plain
        :icon="Download"
        :loading="exporting"
        :disabled="!selectedCode || loadingTree"
        @click="onExport"
      >
        导出 Excel
      </el-button>
    </div>

    <div
      v-if="result"
      class="holders__summary"
      role="status"
    >
      <span class="holders__resource-path">
        {{ result.resource.group_name ? `${result.resource.group_name} / ` : '' }}<strong>{{ result.resource.name }}</strong>
      </span>
      <span class="holders__total">
        共 <strong>{{ result.total }}</strong> 人
      </span>
      <span
        v-if="isDownloadSelected"
        class="holders__note"
      >
        仅统计同时具备对应子库访问权限且可下载原文件的账号
      </span>
    </div>

    <el-alert
      v-if="loadError"
      type="error"
      :closable="false"
      show-icon
      :title="loadError"
      class="holders__error"
    >
      <template #default>
        <el-button
          size="small"
          link
          type="primary"
          @click="tree.length ? fetchHolders() : ensureTreeLoaded()"
        >
          重试
        </el-button>
      </template>
    </el-alert>

    <TableSkeleton
      v-else-if="(loading || loadingTree) && !result"
      :columns="4"
    />

    <el-table
      v-else
      :data="holders"
      class="data-table holders__table"
      :class="{ 'is-refreshing': loading }"
    >
      <template #empty>
        <el-empty
          :image-size="60"
          description="当前筛选条件下没有拥有此权限的人员"
        />
      </template>

      <el-table-column
        label="人员"
        min-width="200"
      >
        <template #default="{ row }">
          <div class="holders__user">
            <button
              v-if="canOpenUser"
              type="button"
              class="holders__user-link"
              @click="openUser(row.user_id)"
            >
              {{ row.display_name }}
            </button>
            <span
              v-else
              class="holders__user-name"
            >{{ row.display_name }}</span>
            <el-tag
              v-if="row.status !== 'active'"
              size="small"
              type="info"
            >
              停用
            </el-tag>
            <span class="holders__username">{{ row.username }}</span>
          </div>
        </template>
      </el-table-column>

      <el-table-column
        label="部门"
        min-width="120"
        show-overflow-tooltip
      >
        <template #default="{ row }">
          <span :class="{ holders__username: !row.department_name }">{{ row.department_name || '未分配' }}</span>
        </template>
      </el-table-column>

      <el-table-column
        label="生效权限"
        width="124"
      >
        <template #default="{ row }">
          <el-tag
            size="small"
            :type="holderLevelTagType(selectedCode, row.effective_level)"
            effect="plain"
          >
            {{ formatGrantLevel(selectedCode, row.effective_level) }}
          </el-tag>
        </template>
      </el-table-column>

      <el-table-column
        label="权限来源"
        min-width="260"
      >
        <template #default="{ row }">
          <div class="holders__sources">
            <span
              v-for="(src, idx) in row.sources"
              :key="`${src.role_id ?? 'direct'}-${idx}`"
              class="holders__source-chip"
              :class="{ 'is-direct': src.role_id === null }"
            >
              {{ src.role_name }}（{{ formatGrantLevel(selectedCode, src.level) }}）
            </span>
          </div>
        </template>
      </el-table-column>

      <el-table-column
        v-if="canOpenUser"
        label="操作"
        width="88"
        align="right"
      >
        <template #default="{ row }">
          <el-button
            size="small"
            link
            type="primary"
            @click="openUser(row.user_id)"
          >
            查看详情
          </el-button>
        </template>
      </el-table-column>
    </el-table>
  </el-drawer>
</template>

<style scoped src="./permission-holders.css"></style>
