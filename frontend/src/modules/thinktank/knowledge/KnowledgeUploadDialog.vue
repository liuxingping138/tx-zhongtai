<script setup lang="ts">
import { ElMessage } from 'element-plus'
import { computed, reactive, ref, watch } from 'vue'

import { uploadKnowledgeFile } from '@/api/thinktank'
import { useUnsavedForm } from '@/composables/useUnsavedForm'
import BatchUploadField from '../shared/BatchUploadField.vue'
import { preferOptions, scopedOptions } from '../shared/options'
import { useBatchUpload } from '../shared/useBatchUpload'
import {
  DEPARTMENT_OPTIONS,
  EDITABLE_FILE_TYPE_OPTIONS,
  INDUSTRY_OPTIONS,
  MARKET_CATEGORY_OPTIONS,
  OPERATOR_OPTIONS,
  PRODUCT_TYPE_OPTIONS,
  PROVINCE_OPTIONS,
  joinPipeTags,
  type KnowledgeDynamicOptions,
} from './fields'

const props = defineProps<{
  modelValue: boolean
  provinces: readonly string[]
  options?: KnowledgeDynamicOptions
  editableFileTypes: string[]
  editableIndustries: string[]
}>()

const emit = defineEmits<{
  'update:modelValue': [value: boolean]
  uploaded: []
}>()

const batch = useBatchUpload({
  upload: file => uploadKnowledgeFile(file, uploadMetadata()),
  ready: tagsReady,
  onUploaded: () => emit('uploaded'),
  onAllDone: () => {
    markSaved()
    emit('update:modelValue', false)
  },
})
const uploading = batch.uploading

const emptyForm = () => ({
  file_type: '',
  operator_type: '',
  depart_affiliation: '',
  industry_types: [] as string[],
  app_scenario: '',
  market_category: '',
  product_types: [] as string[],
  product_sub_type: '',
  prov_name: '',
  data_time: '',
  remark: '',
})
const form = reactive(emptyForm())

const fileTypeChoices = computed(() =>
  scopedOptions(props.options?.file_type, EDITABLE_FILE_TYPE_OPTIONS, props.editableFileTypes, ['未定义']),
)
const canLeaveUndefined = computed(() => props.editableFileTypes.includes('未定义'))

const industryChoices = computed(() =>
  scopedOptions(props.options?.industry_type, INDUSTRY_OPTIONS, props.editableIndustries),
)
const canLeaveNoIndustry = computed(() => props.editableIndustries.includes('无'))

const departmentChoices = computed(() => preferOptions(props.options?.depart_affiliation, DEPARTMENT_OPTIONS))
const productTypeChoices = computed(() => preferOptions(props.options?.product_type, PRODUCT_TYPE_OPTIONS))
const marketCategoryChoices = computed(() => preferOptions(props.options?.market_category, MARKET_CATEGORY_OPTIONS))
const provinceChoices = computed(() => preferOptions(props.options?.prov_name ?? props.provinces, PROVINCE_OPTIONS))

const visible = computed({
  get: () => props.modelValue,
  set: (value: boolean) => emit('update:modelValue', value),
})
// 能留空上传的账号默认折叠标签区，小屏直接看到上传按钮；无「未定义/无」权限的账号必须选类型/行业，默认展开。
const mustPickTags = computed(() => !canLeaveUndefined.value || !canLeaveNoIndustry.value)
const tagsOpen = ref(false)
const filledCount = computed(() =>
  Object.values(form).filter(val => (Array.isArray(val) ? val.length > 0 : Boolean(typeof val === 'string' && val.trim()))).length,
)

watch(() => props.modelValue, open => {
  if (!open) return
  batch.reset()
  tagsOpen.value = mustPickTags.value
  Object.assign(form, emptyForm())
}, { flush: 'sync' })

const { markSaved, close: closeDialog, beforeClose } = useUnsavedForm(
  visible,
  () => ({ files: batch.unsavedKeys(), ...form }),
  uploading,
)

function uploadMetadata() {
  return {
    file_type: form.file_type,
    operator_type: form.operator_type,
    depart_affiliation: form.depart_affiliation.trim(),
    industry_type: joinPipeTags(form.industry_types),
    app_scenario: form.app_scenario.trim(),
    market_category: form.market_category,
    product_type: joinPipeTags(form.product_types),
    product_sub_type: form.product_sub_type.trim(),
    prov_name: form.prov_name,
    data_time: form.data_time.trim(),
    remark: form.remark.trim(),
  }
}

function tagsReady(): boolean {
  if (!form.file_type && !canLeaveUndefined.value) {
    tagsOpen.value = true
    ElMessage.warning('当前账号无「未定义」文件类型管理权限，请选择具体文件类型')
    return false
  }
  if (!form.industry_types.length && !canLeaveNoIndustry.value) {
    tagsOpen.value = true
    ElMessage.warning('当前账号无「无」行业类型管理权限，请选择具体行业类型')
    return false
  }
  return true
}
</script>

<template>
  <el-dialog
    :model-value="modelValue"
    title="上传资料库文件"
    width="640px"
    top="6vh"
    destroy-on-close
    :close-on-click-modal="!uploading"
    :close-on-press-escape="!uploading"
    :show-close="!uploading"
    :before-close="beforeClose"
    @update:model-value="$emit('update:modelValue', $event)"
  >
    <div class="upload-dialog-body">
      <BatchUploadField
        :items="batch.items.value"
        :running="uploading"
        title-label="资料名称"
        @pick="batch.pick"
        @remove="batch.remove"
        @retry="batch.retry"
      />

      <div class="upload-tags-toggle">
        <button
          type="button"
          class="upload-tags-toggle__btn"
          :aria-expanded="tagsOpen"
          @click="tagsOpen = !tagsOpen"
        >
          <span class="upload-tags-toggle__arrow">{{ tagsOpen ? '▾' : '▸' }}</span>
          <span>{{ tagsOpen ? '收起标签表单' : '填写标签（选填，也可上传后批量补标签）' }}</span>
          <span
            v-if="filledCount"
            class="upload-tags-toggle__count"
          >已填 {{ filledCount }} 项</span>
        </button>
      </div>

      <el-form
        v-if="tagsOpen"
        class="upload-tags-form"
        label-width="92px"
        :disabled="uploading"
      >
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="文件类型">
              <el-select
                v-model="form.file_type"
                filterable
                :clearable="canLeaveUndefined"
                :placeholder="canLeaveUndefined ? '留空则归入未定义' : '请选择文件类型'"
                class="w-full"
              >
                <el-option
                  v-for="item in fileTypeChoices"
                  :key="item"
                  :label="item"
                  :value="item"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="行业类型">
              <el-select
                v-model="form.industry_types"
                multiple
                filterable
                collapse-tags
                :clearable="canLeaveNoIndustry"
                :placeholder="canLeaveNoIndustry ? '留空视为「无」' : '请选择行业类型'"
                class="w-full"
              >
                <el-option
                  v-for="item in industryChoices"
                  :key="item"
                  :label="item"
                  :value="item"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="运营商类型">
              <el-select
                v-model="form.operator_type"
                clearable
                placeholder="请选择"
                class="w-full"
              >
                <el-option
                  v-for="item in OPERATOR_OPTIONS"
                  :key="item"
                  :label="item"
                  :value="item"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="市场类别">
              <el-select
                v-model="form.market_category"
                clearable
                placeholder="请选择"
                class="w-full"
              >
                <el-option
                  v-for="item in marketCategoryChoices"
                  :key="item"
                  :label="item"
                  :value="item"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="产品类型">
              <el-select
                v-model="form.product_types"
                multiple
                filterable
                collapse-tags
                clearable
                placeholder="请选择"
                class="w-full"
              >
                <el-option
                  v-for="item in productTypeChoices"
                  :key="item"
                  :label="item"
                  :value="item"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="省份">
              <el-select
                v-model="form.prov_name"
                filterable
                clearable
                placeholder="请选择"
                class="w-full"
              >
                <el-option
                  v-for="item in provinceChoices"
                  :key="item"
                  :label="item"
                  :value="item"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="部门归属">
              <el-select
                v-model="form.depart_affiliation"
                filterable
                allow-create
                default-first-option
                clearable
                placeholder="请选择或输入部门"
                class="w-full"
              >
                <el-option
                  v-for="item in departmentChoices"
                  :key="item"
                  :label="item"
                  :value="item"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="资料时间">
              <el-input
                v-model="form.data_time"
                placeholder="如 2026/6"
                clearable
              />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="产品子类型">
              <el-input
                v-model="form.product_sub_type"
                placeholder="多项用|分隔"
                clearable
              />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="应用场景">
              <el-input
                v-model="form.app_scenario"
                placeholder="请输入应用场景"
                clearable
              />
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item label="备注">
          <el-input
            v-model="form.remark"
            type="textarea"
            :rows="2"
            placeholder="可选"
          />
        </el-form-item>
      </el-form>
    </div>

    <template #footer>
      <el-button
        :disabled="uploading"
        @click="closeDialog"
      >
        取消
      </el-button>
      <el-button
        type="primary"
        :loading="uploading"
        @click="batch.submit"
      >
        {{ batch.submitText.value }}
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.upload-dialog-body { max-height: calc(84vh - 150px); overflow-y: auto; padding-right: 4px; }
.upload-tags-toggle { margin-top: 14px; }
.upload-tags-toggle__btn { display: inline-flex; align-items: center; gap: 6px; padding: 6px 10px; border: 1px dashed var(--zt-border-strong); border-radius: 8px; background: var(--zt-panel-muted, transparent); color: var(--zt-ink-700); font: inherit; font-size: 13px; cursor: pointer; }
.upload-tags-toggle__btn:hover { border-color: var(--zt-blue-600); color: var(--zt-blue-600); }
.upload-tags-toggle__arrow { font-size: 12px; width: 12px; text-align: center; }
.upload-tags-toggle__count { padding: 1px 7px; border-radius: 999px; background: var(--el-color-primary-light-9); color: var(--zt-blue-600); font-size: 12px; font-weight: 500; }
.upload-tags-form { margin-top: 14px; }
.upload-tags-form :deep(.el-form-item) { margin-bottom: 12px; }
.w-full { width: 100%; }
</style>
