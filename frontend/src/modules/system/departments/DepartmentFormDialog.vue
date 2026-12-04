<script setup lang="ts">
import { ElMessage, type FormInstance } from 'element-plus'
import { computed, reactive, ref, watch } from 'vue'

import {
  createDepartment,
  searchDepartmentLeaders,
  updateDepartment,
  type DepartmentItem,
  type DepartmentLeader,
} from '@/api/departments'
import { errorMessage } from '@/api/errors'
import { useFieldValidation } from '@/composables/useFieldValidation'
import { useUnsavedForm } from '@/composables/useUnsavedForm'
import { nextSortOrder, selectOptions, subtreeIds } from './departmentTree'

/** 新建 / 编辑部门：名称、上级、负责人、排序、状态。编辑时自己和下级不能当新上级。负责人可不填。 */
const props = defineProps<{
  item: DepartmentItem | null
  /** 新建下级时预选的上级 */
  presetParentId?: string | null
  departments: DepartmentItem[]
}>()

const visible = defineModel<boolean>({ required: true })
const emit = defineEmits<{ saved: [] }>()

const form = reactive({ name: '', parent_id: '', leader_id: '' })
// 排序号和状态不是文本，不放进 form（字段校验只管文本框）
const sortOrder = ref(10)
const status = ref<'active' | 'disabled'>('active')
const formRef = ref<FormInstance>()
const saving = ref(false)
const leaderOptions = ref<DepartmentLeader[]>([])
const searching = ref(false)
const submitError = ref('')
const validation = useFieldValidation(form, formRef)
const guard = useUnsavedForm(visible, () => ({ ...form, sortOrder: sortOrder.value, status: status.value }), saving)

const isEdit = computed(() => props.item !== null)
const title = computed(() => (isEdit.value ? '编辑部门' : '新建部门'))
const parentOptions = computed(() =>
  selectOptions(props.departments, { blocked: props.item ? subtreeIds(props.departments, props.item.id) : new Set() }),
)
const disablingWithPeople = computed(
  () => isEdit.value && status.value === 'disabled' && props.item?.status === 'active' && (props.item?.user_count ?? 0) > 0,
)

function fillForm(): void {
  const item = props.item
  if (item) {
    form.name = item.name
    form.parent_id = item.parent_id ?? ''
    form.leader_id = item.leader?.id ?? ''
    leaderOptions.value = item.leader ? [item.leader] : []
    sortOrder.value = item.sort_order
    status.value = item.status
    return
  }
  const parentId = props.presetParentId ?? null
  form.name = ''
  form.parent_id = parentId ?? ''
  form.leader_id = ''
  leaderOptions.value = []
  sortOrder.value = nextSortOrder(props.departments, parentId)
  status.value = 'active'
}

let searchSeq = 0

watch(visible, (open) => {
  searchSeq += 1
  searching.value = false
  if (!open) return
  submitError.value = ''
  fillForm()
  void validation.validate({})
  guard.markSaved()
})

async function searchLeaders(keyword: string): Promise<void> {
  const seq = ++searchSeq
  searching.value = true
  try {
    const result = await searchDepartmentLeaders(keyword)
    if (seq !== searchSeq) return
    leaderOptions.value = result.items
  } catch (error) {
    if (seq !== searchSeq) return
    submitError.value = errorMessage(error, '用户列表加载失败')
  } finally {
    if (seq === searchSeq) searching.value = false
  }
}

function leaderLabel(user: DepartmentLeader): string {
  return `${user.display_name}（${user.username}）${user.status === 'active' ? '' : '·已停用'}`
}

async function onSubmit(): Promise<void> {
  if (saving.value) return
  submitError.value = ''
  if (!await validation.validate({ name: form.name.trim() ? '' : '请填写部门名称' })) return
  saving.value = true
  const payload = {
    name: form.name.trim(),
    parent_id: form.parent_id || null,
    sort_order: sortOrder.value ?? 0,
    status: status.value,
    leader_id: form.leader_id || null,
  }
  try {
    if (props.item) await updateDepartment(props.item.id, { ...payload, version: props.item.version })
    else await createDepartment(payload)
    guard.markSaved()
    visible.value = false
    ElMessage.success(isEdit.value ? '已保存' : '部门已建好')
    emit('saved')
  } catch (error) {
    submitError.value = errorMessage(error, '保存失败，请检查后重试')
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <el-dialog
    v-model="visible"
    class="editor-overlay"
    :before-close="guard.beforeClose"
    :close-on-click-modal="!saving"
    :close-on-press-escape="!saving"
    :show-close="!saving"
    :title="title"
    width="520px"
  >
    <el-form
      ref="formRef"
      novalidate
      :disabled="saving"
      label-position="top"
      @submit.prevent="onSubmit"
    >
      <el-alert
        v-if="submitError"
        :title="submitError"
        type="error"
        show-icon
        :closable="false"
        class="form-submit-error"
      />
      <el-form-item
        label="部门名称"
        required
        :error="validation.errors.name"
      >
        <el-input
          v-model="form.name"
          maxlength="64"
          autocomplete="off"
          placeholder="如：行业研究部"
          :aria-invalid="Boolean(validation.errors.name)"
        />
      </el-form-item>
      <el-form-item label="上级部门">
        <el-tree-select
          v-model="form.parent_id"
          :data="parentOptions"
          check-strictly
          default-expand-all
          clearable
          filterable
          :render-after-expand="false"
          placeholder="不选为顶层部门"
          class="department-full"
          aria-label="上级部门"
        />
      </el-form-item>
      <el-form-item label="负责人">
        <el-select
          v-model="form.leader_id"
          filterable
          remote
          clearable
          :remote-method="searchLeaders"
          :loading="searching"
          placeholder="不填为未设置；输入姓名或账号搜索"
          class="department-full"
          aria-label="负责人"
          @visible-change="(open: boolean) => open && leaderOptions.length <= 1 && searchLeaders('')"
        >
          <el-option
            v-for="user in leaderOptions"
            :key="user.id"
            :label="leaderLabel(user)"
            :value="user.id"
          />
        </el-select>
      </el-form-item>
      <div class="department-grid">
        <el-form-item label="排序">
          <el-input-number
            v-model="sortOrder"
            :min="0"
            :max="99999"
            :step="10"
            :precision="0"
            controls-position="right"
            class="department-full"
            aria-label="排序"
          />
        </el-form-item>
        <el-form-item label="状态">
          <el-radio-group
            v-model="status"
            aria-label="状态"
          >
            <el-radio-button value="active">
              启用
            </el-radio-button>
            <el-radio-button value="disabled">
              停用
            </el-radio-button>
          </el-radio-group>
        </el-form-item>
      </div>
      <p class="department-hint">
        负责人可以不是这个部门的人，可以先不填。排序号小的排在前面。停用后不能再把人放进这个部门，已在里面的人不受影响。
        <template v-if="disablingWithPeople">
          这个部门现在有 {{ item?.user_count }} 人。
        </template>
      </p>
    </el-form>
    <template #footer>
      <span
        v-if="guard.dirty.value"
        class="editor-dirty"
        role="status"
      >有未保存的修改</span>
      <el-button
        :disabled="saving"
        @click="guard.close"
      >
        取消
      </el-button>
      <el-button
        type="primary"
        :loading="saving"
        @click="onSubmit"
      >
        {{ isEdit ? '保存' : '新建' }}
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.department-full { width: 100%; }
.department-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  column-gap: 16px;
}
.department-hint {
  margin: 0;
  color: var(--zt-ink-500);
  font-size: 12px;
  line-height: 1.5;
}
</style>
