<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus, Refresh } from '@element-plus/icons-vue'

import { deleteDepartment, listDepartments, type DepartmentItem } from '@/api/departments'
import { errorMessage } from '@/api/errors'
import ListEmpty from '@/components/ListEmpty.vue'
import ListPage from '@/components/ListPage.vue'
import TableSkeleton from '@/components/TableSkeleton.vue'
import { useAuthStore } from '@/stores/auth'
import DepartmentFormDialog from './DepartmentFormDialog.vue'
import { buildTree } from './departmentTree'

/**
 * 部门管理：公司的组织架构树。部门只表示人在哪，能用哪些模块仍由角色决定。
 * 人放进哪个部门在「用户管理」里选；这里点人数可以直接跳过去看这个部门的人。
 */
const auth = useAuthStore()
const router = useRouter()
const canEdit = computed(() => auth.canFull('system.departments'))
const canSeeUsers = computed(() => auth.canRead('system.users'))
const items = ref<DepartmentItem[]>([])
const loading = ref(false)
const loadError = ref('')
const deletingId = ref('')
const dialogOpen = ref(false)
const editing = ref<DepartmentItem | null>(null)
const presetParentId = ref<string | null>(null)

const tree = computed(() => buildTree(items.value))
const totalPeople = computed(() => items.value.reduce((sum, item) => sum + item.user_count, 0))
const hint = '公司的组织架构。部门只表示人在哪，能用哪些模块仍由角色决定；人放进哪个部门在「用户管理」里选。'

async function load(): Promise<void> {
  loading.value = true
  loadError.value = ''
  try {
    items.value = (await listDepartments()).items
  } catch (error) {
    loadError.value = errorMessage(error, '部门加载失败')
  } finally {
    loading.value = false
  }
}

function openCreate(parent: DepartmentItem | null = null): void {
  editing.value = null
  presetParentId.value = parent?.id ?? null
  dialogOpen.value = true
}

function openEdit(item: DepartmentItem): void {
  editing.value = item
  presetParentId.value = null
  dialogOpen.value = true
}

function hasChildren(item: DepartmentItem): boolean {
  return items.value.some(other => other.parent_id === item.id)
}

async function remove(item: DepartmentItem): Promise<void> {
  if (deletingId.value) return
  if (hasChildren(item)) {
    ElMessage.warning(`「${item.name}」下面还有部门，先把它们挪走或删掉`)
    return
  }
  if (item.user_count > 0) {
    ElMessage.warning(`「${item.name}」里还有 ${item.user_count} 人，先在用户管理里把他们调到别的部门`)
    return
  }
  const sure = await ElMessageBox.confirm(`删除「${item.path}」？删除后不能恢复。`, '删除部门', {
    type: 'warning',
    confirmButtonText: '删除',
    cancelButtonText: '取消',
  }).then(() => true, () => false)
  if (!sure) return
  deletingId.value = item.id
  try {
    await deleteDepartment(item.id)
    ElMessage.success('已删除')
  } catch (error) {
    ElMessage.error(errorMessage(error, '删除失败'))
  } finally {
    deletingId.value = ''
  }
  await load()
}

function showPeople(item: DepartmentItem): void {
  void router.push({ name: 'system-users', query: { department_id: item.id } })
}

onMounted(load)
</script>

<template>
  <ListPage
    title="部门管理"
    :hint="hint"
    :total="items.length"
    :page="1"
    :page-size="items.length || 1"
    :loading="loading"
    :error="loadError"
    hide-pager
    expanded-results
    @retry="load"
  >
    <template
      v-if="items.length"
      #summary
    >
      <p class="department-summary">
        共 {{ items.length }} 个部门，{{ totalPeople }} 人已分配部门。
      </p>
    </template>
    <template #actions>
      <el-button
        v-if="canEdit"
        type="primary"
        :icon="Plus"
        @click="openCreate()"
      >
        新建部门
      </el-button>
      <el-button
        :icon="Refresh"
        :loading="loading"
        @click="load"
      >
        刷新
      </el-button>
    </template>
    <TableSkeleton
      v-if="loading && items.length === 0"
      :columns="5"
      :has-actions="canEdit"
    />
    <el-table
      v-else
      class="data-table"
      :class="{ 'is-refreshing': loading }"
      :data="tree"
      row-key="id"
      default-expand-all
      :tree-props="{ children: 'children' }"
      stripe
    >
      <template #empty>
        <ListEmpty
          :loading="loading"
          :filtered="false"
        />
      </template>
      <el-table-column
        label="部门名称"
        min-width="220"
        show-overflow-tooltip
      >
        <template #default="{ row }">
          <span :class="row.status === 'active' ? 'department-name' : 'department-name is-disabled'">{{ row.name }}</span>
        </template>
      </el-table-column>
      <el-table-column
        label="人数"
        min-width="100"
      >
        <template #default="{ row }">
          <button
            v-if="canSeeUsers && row.user_count"
            type="button"
            class="department-count department-count--link"
            :title="`在用户管理里看${row.name}的人`"
            @click="showPeople(row)"
          >
            {{ row.user_count }}
          </button>
          <span
            v-else
            :class="row.user_count ? 'department-count' : 'department-count department-count--zero'"
          >{{ row.user_count }}</span>
        </template>
      </el-table-column>
      <el-table-column
        label="负责人"
        min-width="120"
        show-overflow-tooltip
      >
        <template #default="{ row }">
          <span v-if="row.leader">{{ row.leader.display_name }}</span>
          <span
            v-else
            class="department-empty"
          >未设置</span>
        </template>
      </el-table-column>
      <el-table-column
        label="排序"
        min-width="90"
        prop="sort_order"
      />
      <el-table-column
        label="状态"
        min-width="100"
      >
        <template #default="{ row }">
          <el-tag
            :type="row.status === 'active' ? 'success' : 'info'"
            size="small"
          >
            {{ row.status === 'active' ? '启用' : '停用' }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column
        label="最后修改"
        min-width="170"
        prop="updated_at"
      />
      <el-table-column
        v-if="canEdit"
        label="操作"
        width="220"
        class-name="table-action"
      >
        <template #default="{ row }">
          <div class="row-actions">
            <button
              type="button"
              class="row-action"
              @click="openCreate(row)"
            >
              新建下级
            </button>
            <button
              type="button"
              class="row-action"
              @click="openEdit(row)"
            >
              编辑
            </button>
            <button
              type="button"
              class="row-action row-action--danger"
              :disabled="Boolean(deletingId)"
              @click="remove(row)"
            >
              {{ deletingId === row.id ? '删除中…' : '删除' }}
            </button>
          </div>
        </template>
      </el-table-column>
    </el-table>
    <DepartmentFormDialog
      v-model="dialogOpen"
      :item="editing"
      :preset-parent-id="presetParentId"
      :departments="items"
      @saved="load"
    />
  </ListPage>
</template>

<style scoped>
.department-empty { color: var(--zt-ink-500); }
.department-count {
  display: inline-block;
  font-variant-numeric: tabular-nums;
  line-height: 1.4;
}
.department-count--zero { color: var(--zt-ink-500); }
.department-count--link {
  padding: 0;
  border: 0;
  background: none;
  color: var(--zt-blue-600);
  font: inherit;
  font-weight: 550;
  font-variant-numeric: tabular-nums;
  cursor: pointer;
}
.department-count--link:hover {
  color: var(--zt-blue-700);
  text-decoration: underline;
  text-underline-offset: 2px;
}
.department-count--link:focus-visible {
  outline: 2px solid var(--zt-blue-600);
  outline-offset: 2px;
  border-radius: 3px;
}
.department-summary {
  margin: 0 0 12px;
  color: var(--zt-ink-500);
  font-size: 13px;
}
.department-name { color: var(--zt-ink-900); font-weight: 550; }
.department-name.is-disabled { color: var(--zt-ink-500); font-weight: 400; }
.is-refreshing {
  opacity: 0.65;
  pointer-events: none;
  transition: opacity 0.2s ease;
}
</style>
