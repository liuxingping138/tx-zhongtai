<script setup lang="ts" generic="T extends ThinktankBaseItem">
import { ElMessage } from 'element-plus'
import { computed, reactive, ref, watch } from 'vue'

import type { ThinktankBaseItem } from '@/api/thinktank'
import { useUnsavedForm } from '@/composables/useUnsavedForm'
import BatchUploadField from './BatchUploadField.vue'
import type { DynamicOptions, FormValues, LibraryConfig } from './library'
import { joinPipeTags } from './options'
import { useBatchUpload } from './useBatchUpload'

/**
 * 报告库、方案库的上传对话框：表单字段就是标签编辑（ThinktankMetaCard）那一套 metaSpecs，
 * 一批文件共用这套标签。名称可以空着：单个文件用文件名，多个文件时名称框禁用、各用各的文件名。
 */
const props = defineProps<{
  modelValue: boolean
  config: LibraryConfig<T>
  options?: DynamicOptions
}>()

const emit = defineEmits<{
  'update:modelValue': [value: boolean]
  uploaded: []
}>()

const config = props.config
const specs = computed(() => Object.values(config.fields.metaSpecs(props.options ?? {})).flat())
const nameSpec = computed(() => specs.value.find(spec => spec.key === config.nameKey))
const multiKeys = new Set(config.multiKeys)
const form = reactive<FormValues>({})
// 大多数人先传文件、事后批量补标签，默认折叠表单避免小屏把底部上传按钮挤出视野。
const tagsOpen = ref(false)
const filledCount = computed(() =>
  specs.value.filter(spec => {
    const val = form[spec.key]
    return Array.isArray(val) ? val.length > 0 : Boolean(typeof val === 'string' && val.trim())
  }).length,
)

function emptyForm(): FormValues {
  return Object.fromEntries(specs.value.map(spec => [spec.key, multiKeys.has(spec.key) ? [] : '']))
}

const batch = useBatchUpload({
  upload: file => config.api.upload(file, uploadMetadata()),
  ready: formReady,
  onUploaded: () => emit('uploaded'),
  onAllDone: () => {
    markSaved()
    emit('update:modelValue', false)
  },
})
const uploading = batch.uploading

const visible = computed({
  get: () => props.modelValue,
  set: (value: boolean) => emit('update:modelValue', value),
})

watch(() => props.modelValue, open => {
  if (!open) return
  batch.reset()
  tagsOpen.value = false
  for (const key of Object.keys(form)) delete form[key]
  Object.assign(form, emptyForm())
}, { flush: 'sync', immediate: true })

const { markSaved, close: closeDialog, beforeClose } = useUnsavedForm(
  visible,
  () => ({ files: batch.unsavedKeys(), ...Object.fromEntries(Object.entries(form).map(([k, v]) => [k, Array.isArray(v) ? [...v] : v])) }),
  uploading,
)

function text(key: string): string {
  const value = form[key]
  return typeof value === 'string' ? value.trim() : ''
}

// 标签在发出那一刻读：失败后改了再重传，用的是新标签
function uploadMetadata(): Record<string, string> {
  const metadata: Record<string, string> = {}
  for (const spec of specs.value) {
    const value = form[spec.key]
    metadata[spec.key] = Array.isArray(value) ? joinPipeTags(value) : text(spec.key)
  }
  // 多个文件时不能一个名字套给所有文件：留空，服务端用各自的文件名
  if (batch.multiple.value) metadata[config.nameKey] = ''
  return metadata
}

function formReady(): boolean {
  const errors = config.fields.validate(form)
  delete errors[config.nameKey] // 名称可以空着，用文件名
  const first = Object.values(errors)[0]
  if (first) {
    tagsOpen.value = true
    ElMessage.warning(first)
    return false
  }
  return true
}

// 多选后名称框清空并禁用，免得以为填的名字会用上
watch(batch.multiple, multi => {
  if (multi) form[config.nameKey] = ''
})

function isName(key: string): boolean {
  return key === config.nameKey
}

// 表单标签去掉「（可多选）」「(≤100字)」这类和占位符、字数计数重复的说明，保留「(万元)」等单位，免得折行拥挤。
function labelFor(label: string): string {
  return label.replace(/[（(](?:可多选|≤\d+字)[）)]/g, '').trim()
}

function placeholderFor(key: string, label: string, kind: string, given?: string): string {
  if (isName(key)) return batch.multiple.value ? '多个文件时各用自己的文件名' : '留空默认使用上传文件名'
  if (key === config.typeKey) return '留空则归入未定义'
  if (given) return given
  if (kind === 'multi') return '可多选'
  return kind === 'input' || kind === 'textarea' ? `请输入${label.replace(/[（(].*$/, '')}` : '请选择'
}
</script>

<template>
  <el-dialog
    :model-value="modelValue"
    :title="`上传${config.title}文件`"
    width="740px"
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
        :title-label="nameSpec?.label ?? `${config.noun}名称`"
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
        label-width="124px"
        :disabled="uploading"
      >
        <el-row :gutter="12">
          <el-col
            v-for="spec in specs"
            :key="spec.key"
            :span="spec.span ? 24 : 12"
          >
            <el-form-item :label="labelFor(spec.label)">
              <el-select
                v-if="spec.kind === 'multi'"
                v-model="form[spec.key]"
                multiple
                filterable
                collapse-tags
                clearable
                :placeholder="placeholderFor(spec.key, spec.label, spec.kind, spec.placeholder)"
                class="w-full"
              >
                <el-option
                  v-for="opt in spec.options"
                  :key="opt"
                  :label="opt"
                  :value="opt"
                />
              </el-select>
              <el-select
                v-else-if="spec.kind === 'select'"
                v-model="form[spec.key]"
                filterable
                :allow-create="spec.allowCreate"
                :default-first-option="spec.allowCreate"
                clearable
                :placeholder="placeholderFor(spec.key, spec.label, spec.kind, spec.placeholder)"
                class="w-full"
              >
                <el-option
                  v-for="opt in spec.options"
                  :key="opt"
                  :label="opt"
                  :value="opt"
                />
              </el-select>
              <el-date-picker
                v-else-if="spec.kind === 'date'"
                v-model="form[spec.key]"
                type="date"
                value-format="YYYY-MM-DD"
                value-on-clear=""
                :placeholder="spec.placeholder || '选择日期'"
                class="w-full"
              />
              <el-input
                v-else-if="spec.kind === 'textarea'"
                v-model="form[spec.key]"
                type="textarea"
                :rows="spec.rows ?? 3"
                :maxlength="spec.maxlength"
                :show-word-limit="Boolean(spec.maxlength)"
                :placeholder="placeholderFor(spec.key, spec.label, spec.kind, spec.placeholder)"
              />
              <el-input
                v-else
                v-model="form[spec.key]"
                :maxlength="spec.maxlength"
                :disabled="isName(spec.key) && batch.multiple.value"
                :placeholder="placeholderFor(spec.key, spec.label, spec.kind, spec.placeholder)"
                clearable
              />
            </el-form-item>
          </el-col>
        </el-row>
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
.upload-dialog-body {
  max-height: calc(84vh - 150px);
  overflow-y: auto;
  padding-right: 4px;
}
.upload-tags-toggle { margin-top: 14px; }
.upload-tags-toggle__btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 10px;
  border: 1px dashed var(--zt-border-strong);
  border-radius: 8px;
  background: var(--zt-panel-muted, transparent);
  color: var(--zt-ink-700);
  font: inherit;
  font-size: 13px;
  cursor: pointer;
}
.upload-tags-toggle__btn:hover {
  border-color: var(--zt-blue-600);
  color: var(--zt-blue-600);
}
.upload-tags-toggle__arrow { font-size: 12px; width: 12px; text-align: center; }
.upload-tags-toggle__count {
  padding: 1px 7px;
  border-radius: 999px;
  background: var(--el-color-primary-light-9);
  color: var(--zt-blue-600);
  font-size: 12px;
  font-weight: 500;
}
.upload-tags-form { margin-top: 14px; }
.upload-tags-form :deep(.el-form-item) { margin-bottom: 12px; }
.upload-tags-form :deep(.el-form-item__label) {
  height: auto;
  min-height: 32px;
  line-height: 1.35;
  align-items: center;
}
.w-full { width: 100%; }
</style>
