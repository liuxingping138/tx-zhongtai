<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { InfoFilled } from '@element-plus/icons-vue'

import { LEVEL_TEXT, type ModuleEntry, type ModuleGroup } from '@/permissions/catalog'
import { levelWithin, type GrantLevel } from '@/permissions/levels'
import { levelOf, openedCount, type Grants } from '@/permissions/matrix'
import {
  applyDimensionAllMode,
  isDimensionAllMode,
  quickOpenThinktankLibrary,
  setDimensionLevel,
  setLibraryDimensionsLevel,
  type ThinktankLibraryScope,
} from '@/permissions/thinktankScopes'
import ThinktankDimCard from './ThinktankDimCard.vue'

const props = defineProps<{
  libraries: ThinktankLibraryScope[]
  modelValue: Grants
  original: Grants
  disabled: boolean
  initialLibCode?: string
  inherited?: Grants
}>()

const emit = defineEmits<{ 'update:modelValue': [value: Grants] }>()

const activeLibCode = ref('')
// 记录管理员手动切为「指定范围」的维度编码，避免点「指定范围」时因当前值恰好全等而跳回「全部范围」
const forcedCustom = reactive<Record<string, boolean>>({})

watch(
  [() => props.libraries, () => props.initialLibCode],
  ([libs, initialCode]) => {
    if (initialCode && libs.some(l => l.code === initialCode)) {
      activeLibCode.value = initialCode
      return
    }
    const first = libs[0]
    if (first && !libs.some(l => l.code === activeLibCode.value)) {
      activeLibCode.value = first.code
    }
  },
  { immediate: true },
)

const activeLib = computed(() => props.libraries.find(l => l.code === activeLibCode.value) ?? props.libraries[0] ?? null)
const activeMenuLevel = computed<GrantLevel>(() =>
  activeLib.value ? levelOf(props.modelValue, activeLib.value.code) : 'NONE',
)
const inheritedMenuLevel = computed<GrantLevel>(() =>
  activeLib.value && props.inherited ? levelOf(props.inherited, activeLib.value.code) : 'NONE',
)
const activeAllSelected = computed(() => {
  const lib = activeLib.value
  if (!lib || activeMenuLevel.value === 'NONE' || !lib.dimensions.length) return false
  return lib.dimensions.every(dim => isDimensionAllMode(dim, props.modelValue, activeMenuLevel.value))
})

const libMenuLevel = (code: string): GrantLevel => levelOf(props.modelValue, code)
const shortDimLabel = (name: string): string => name.replace(/范围$/, '').trim() || name

function dimMode(dim: ModuleGroup): 'ALL' | 'CUSTOM' {
  if (forcedCustom[dim.code]) return 'CUSTOM'
  return isDimensionAllMode(dim, props.modelValue, activeMenuLevel.value) ? 'ALL' : 'CUSTOM'
}

function setDimMode(dim: ModuleGroup, mode: 'ALL' | 'CUSTOM') {
  if (props.disabled) return
  if (mode === 'ALL') {
    forcedCustom[dim.code] = false
    emit('update:modelValue', applyDimensionAllMode(dim, props.modelValue, activeMenuLevel.value))
  } else {
    forcedCustom[dim.code] = true
  }
}

function quickOpenLibrary(level: Exclude<GrantLevel, 'NONE'>) {
  if (props.disabled || !activeLib.value) return
  for (const dim of activeLib.value.dimensions) {
    forcedCustom[dim.code] = true
  }
  emit('update:modelValue', quickOpenThinktankLibrary(activeLib.value, props.modelValue, level))
}

function allowAllScopes() {
  if (props.disabled || !activeLib.value || activeMenuLevel.value === 'NONE') return
  for (const dim of activeLib.value.dimensions) forcedCustom[dim.code] = false
  emit('update:modelValue', setLibraryDimensionsLevel(activeLib.value, props.modelValue, activeMenuLevel.value))
}

function clearAllScopes() {
  if (props.disabled || !activeLib.value || activeMenuLevel.value === 'NONE') return
  for (const dim of activeLib.value.dimensions) forcedCustom[dim.code] = true
  emit('update:modelValue', setLibraryDimensionsLevel(activeLib.value, props.modelValue, 'NONE'))
}

function onSetItem(item: ModuleEntry, level: GrantLevel) {
  if (props.disabled || !levelWithin(level, activeMenuLevel.value)) return
  if (level !== 'NONE' && !item.levels.includes(level)) return
  emit('update:modelValue', { ...props.modelValue, [item.code]: level })
}

function onBatchSet(dim: ModuleGroup, level: GrantLevel) {
  if (props.disabled || !levelWithin(level, activeMenuLevel.value)) return
  forcedCustom[dim.code] = true
  emit('update:modelValue', setDimensionLevel(dim, props.modelValue, level))
}
</script>

<template>
  <div class="tt-scope">
    <div
      v-if="!libraries.length"
      class="tt-scope__empty"
    >
      暂无可配置的智库子库数据权限
    </div>

    <template v-else>
      <div class="tt-overview">
        <div class="tt-overview__left">
          <div
            class="tt-overview__pills"
            role="tablist"
            aria-label="智库子库切换"
          >
            <button
              v-for="lib in libraries"
              :key="lib.code"
              type="button"
              role="tab"
              :aria-selected="lib.code === activeLib?.code"
              class="tt-lib-pill"
              :class="{ 'is-active': lib.code === activeLib?.code }"
              @click="activeLibCode = lib.code"
            >
              <span>{{ lib.name }}</span>
              <span
                class="tt-lib-pill__badge"
                :class="`is-${libMenuLevel(lib.code).toLowerCase()}`"
              >
                {{ LEVEL_TEXT[libMenuLevel(lib.code)] }}
              </span>
            </button>
          </div>
          <span
            v-if="activeLib && activeMenuLevel !== 'NONE'"
            class="tt-overview__counts"
          >
            <template
              v-for="(dim, idx) in activeLib.dimensions"
              :key="dim.code"
            >
              <span v-if="idx > 0">·</span>
              <span>
                {{ shortDimLabel(dim.name) }}
                <strong :class="{ 'is-zero': openedCount(dim, modelValue) === 0 }">{{ openedCount(dim, modelValue) }}/{{ dim.modules.length }}</strong>
              </span>
            </template>
          </span>
        </div>
        <div class="tt-overview__right">
          <button
            v-if="activeLib && activeMenuLevel !== 'NONE' && !disabled && !activeAllSelected"
            type="button"
            class="tt-overview-action"
            title="一键将当前子库全部文件类型与行业类型按菜单档位放行"
            @click="allowAllScopes"
          >
            一键全部放行
          </button>
          <button
            v-else-if="activeLib && activeMenuLevel !== 'NONE' && !disabled && activeAllSelected"
            type="button"
            class="tt-overview-action"
            title="清空两个维度改为正向勾选指定项"
            @click="clearAllScopes"
          >
            清空重选
          </button>
          <el-tooltip
            content="文档需同时满足所选文件类型与行业类型权限才可见；下载原文件与导出 Excel 在「菜单权限」页签各自独立配置"
            placement="top-end"
          >
            <span class="tt-overview__rule">
              <el-icon
                class="tt-overview__rule-icon"
                aria-hidden="true"
              >
                <InfoFilled />
              </el-icon>
              <span><strong>文件 × 行业取交集生效</strong></span>
            </span>
          </el-tooltip>
        </div>
      </div>

      <div
        v-if="activeLib && activeMenuLevel === 'NONE'"
        class="tt-scope__closed"
      >
        <p class="tt-scope__closed-title">
          尚未开通「{{ activeLib.name }}」菜单访问权限
        </p>
        <p class="tt-scope__closed-desc">
          数据范围权限建立在子库菜单权限之上。可在「菜单权限」按需勾选（查看 / 下载 / 导出 / 管理），或直接在此开通后正向勾选所需文件类型与行业：
        </p>
        <p
          v-if="inheritedMenuLevel !== 'NONE'"
          class="tt-scope__closed-inherited"
        >
          角色已继承「{{ LEVEL_TEXT[inheritedMenuLevel] }}」访问权限；若需单独追加其他分类范围，可先在下方开通菜单档位再勾选。
        </p>
        <div
          v-if="!disabled"
          class="tt-scope__quick-btns"
        >
          <el-button
            size="small"
            @click="quickOpenLibrary('READ')"
          >
            开通「仅查看」
          </el-button>
          <el-button
            size="small"
            @click="quickOpenLibrary('EXPORT')"
          >
            开通「查看和导出」
          </el-button>
          <el-button
            size="small"
            @click="quickOpenLibrary('MANAGE')"
          >
            开通「查看和管理」
          </el-button>
          <el-button
            size="small"
            type="primary"
            @click="quickOpenLibrary('FULL')"
          >
            开通「全部权限」
          </el-button>
        </div>
      </div>

      <div
        v-else-if="activeLib"
        class="tt-scope__dims"
      >
        <ThinktankDimCard
          v-for="dim in activeLib.dimensions"
          :key="dim.code"
          :library-name="activeLib.name"
          :dimension="dim"
          :menu-level="activeMenuLevel"
          :mode="dimMode(dim)"
          :grants="modelValue"
          :original="original"
          :inherited="inherited"
          :disabled="disabled"
          @set-mode="setDimMode(dim, $event)"
          @set-item="onSetItem"
          @batch-set="onBatchSet(dim, $event)"
        />
      </div>
    </template>
  </div>
</template>

<style scoped src="./thinktank-scope.css"></style>
