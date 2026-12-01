<script setup lang="ts">
import { computed, ref } from 'vue'
import { Search } from '@element-plus/icons-vue'

import { LEVEL_TEXT, normalizeForModule, type ModuleEntry, type ModuleGroup } from '@/permissions/catalog'
import {
  CAP_EXPORT,
  CAP_MANAGE,
  CAP_READ,
  capLevel,
  levelBits,
  levelWithin,
  type GrantLevel,
} from '@/permissions/levels'
import { isChanged, levelOf, openedCount, type Grants } from '@/permissions/matrix'
import { countDimensionChanges } from '@/permissions/thinktankScopes'

/** 每项三个独立开关：查看、导出、管理各管一项能力，点导出和点管理互不取消。 */
const CAP_OPTIONS: { cap: number; key: 'read' | 'export' | 'manage'; short: string; label: string }[] = [
  { cap: CAP_READ, key: 'read', short: '查', label: '查看' },
  { cap: CAP_EXPORT, key: 'export', short: '导', label: '导出' },
  { cap: CAP_MANAGE, key: 'manage', short: '管', label: '管理' },
]

const BATCH_OPTIONS: { level: GrantLevel; batch: string }[] = [
  { level: 'NONE', batch: '清空' },
  { level: 'READ', batch: '仅查看' },
  { level: 'EXPORT', batch: '查看和导出' },
  { level: 'MANAGE', batch: '查看和管理' },
  { level: 'FULL', batch: '全部权限' },
]

const props = defineProps<{
  libraryName: string
  dimension: ModuleGroup
  menuLevel: GrantLevel
  mode: 'ALL' | 'CUSTOM'
  grants: Grants
  original: Grants
  inherited?: Grants
  disabled: boolean
}>()

const emit = defineEmits<{
  setMode: [mode: 'ALL' | 'CUSTOM']
  setItem: [item: ModuleEntry, level: GrantLevel]
  batchSet: [level: GrantLevel]
}>()

const keyword = ref('')
const onlyChanged = ref(false)

const shortLabel = computed(() => props.dimension.name.replace(/范围$/, '').trim() || props.dimension.name)
const opened = computed(() => openedCount(props.dimension, props.grants))
const changesCount = computed(() => countDimensionChanges(props.dimension, props.grants, props.original))
/** 批量按钮：菜单档位不具备的能力置灰；各项都不支持的档位（如范围项没有管理动作）不出现。 */
const batchOptions = computed(() =>
  BATCH_OPTIONS.filter(opt => opt.level === 'NONE' || props.dimension.modules.some(item => item.levels.includes(opt.level))),
)

const filteredItems = computed(() => {
  const query = keyword.value.trim().toLowerCase()
  return props.dimension.modules.filter(item => {
    if (query && !item.name.toLowerCase().includes(query)) return false
    if (onlyChanged.value && !isChanged(props.grants, props.original, item.code)) return false
    return true
  })
})

const itemSupportsCap = (item: ModuleEntry, cap: number): boolean =>
  cap === CAP_READ || item.levels.includes(cap === CAP_EXPORT ? 'EXPORT' : 'MANAGE')
const menuHasCap = (cap: number): boolean => (levelBits(props.menuLevel) & cap) === cap
const capOn = (item: ModuleEntry, cap: number): boolean => (levelBits(levelOf(props.grants, item.code)) & cap) === cap
const inheritedLevel = (code: string): GrantLevel => (props.inherited ? levelOf(props.inherited, code) : 'NONE')

function isBlocked(item: ModuleEntry, cap: number): boolean {
  return !menuHasCap(cap) || !itemSupportsCap(item, cap)
}

function capTitle(item: ModuleEntry, option: { cap: number; label: string }): string {
  if (!menuHasCap(option.cap)) {
    return `「${props.libraryName}」菜单没有${option.label}权限（当前${LEVEL_TEXT[props.menuLevel]}），先在菜单权限里勾上`
  }
  if (!itemSupportsCap(item, option.cap)) return `${item.name}不支持「${option.label}」`
  return `${item.name}：${capOn(item, option.cap) ? '取消' : '开通'}${option.label}`
}

/** 查看：取消即清空这一项；导出 / 管理：只开关自己，空着时自动补上查看。 */
function onToggleCap(item: ModuleEntry, cap: number) {
  if (props.disabled || isBlocked(item, cap)) return
  const bits = levelBits(levelOf(props.grants, item.code))
  let target: GrantLevel
  if (cap === CAP_READ) target = bits & CAP_READ ? 'NONE' : 'READ'
  else target = normalizeForModule(item, bits & cap ? bits & ~cap : bits | cap | CAP_READ)
  emit('setItem', item, capLevel(target, props.menuLevel))
}

function highestAllowed(item: ModuleEntry): GrantLevel {
  const candidates = item.levels.filter(lvl => lvl !== 'NONE' && levelWithin(lvl, props.menuLevel))
  return candidates.reduce<GrantLevel>((best, lvl) => (levelWithin(best, lvl) ? lvl : best), 'NONE')
}

function onQuickToggle(item: ModuleEntry) {
  if (props.disabled) return
  const current = levelOf(props.grants, item.code)
  const target = current === 'NONE' ? highestAllowed(item) : 'NONE'
  if (target !== current) emit('setItem', item, target)
}

function quickToggleTitle(item: ModuleEntry): string {
  const current = levelOf(props.grants, item.code)
  const roleLevel = inheritedLevel(item.code)
  const roleSuffix = roleLevel !== 'NONE' ? `（角色已有：${LEVEL_TEXT[roleLevel]}）` : ''
  if (props.disabled) return `${item.name}${roleSuffix}`
  if (current === 'NONE') return `${item.name}：点击快速设为「${LEVEL_TEXT[highestAllowed(item)]}」${roleSuffix}`
  return `${item.name}：点击快速关闭此项${roleSuffix}`
}

function batchTitle(level: GrantLevel, batch: string): string {
  if (!levelWithin(level, props.menuLevel)) return `超出子库菜单档位（${LEVEL_TEXT[props.menuLevel]}）`
  return `将${props.dimension.name}全部项设为${batch}`
}
</script>

<template>
  <section class="tt-dim-card">
    <header class="tt-dim-card__head">
      <div class="tt-dim-card__info">
        <h3 class="tt-dim-card__title">
          {{ libraryName }} · {{ dimension.name }}
        </h3>
        <span class="tt-dim-card__meta">
          <template v-if="mode === 'ALL'">
            全部 {{ dimension.modules.length }} 项（跟随{{ LEVEL_TEXT[menuLevel] }}）
          </template>
          <template v-else>
            {{ opened }} / {{ dimension.modules.length }} 项
          </template>
        </span>
        <span
          v-if="changesCount > 0"
          class="tt-dim-card__dirty-pill"
        >
          已改 {{ changesCount }}
        </span>
      </div>

      <div
        class="tt-dim-card__switch"
        role="radiogroup"
        :aria-label="`${dimension.name}授权模式`"
      >
        <button
          type="button"
          class="tt-mode-btn"
          :class="{ 'is-active': mode === 'ALL' }"
          :disabled="disabled"
          title="跟随子库菜单档位放行全部项"
          @click="emit('setMode', 'ALL')"
        >
          全部范围
        </button>
        <button
          type="button"
          class="tt-mode-btn"
          :class="{ 'is-active': mode === 'CUSTOM' }"
          :disabled="disabled"
          title="按分类单独设置档位"
          @click="emit('setMode', 'CUSTOM')"
        >
          指定范围
        </button>
      </div>
    </header>

    <div
      v-if="mode === 'ALL'"
      class="tt-dim-card__all-body"
    >
      <p class="tt-dim-card__all-hint">
        当前不限制此维度，全部 {{ dimension.modules.length }} 个分类统一按「{{ libraryName }}」菜单档位（<b>{{ LEVEL_TEXT[menuLevel] }}</b>）放行；需要按分类限权时点右侧「指定范围」。
      </p>
      <div class="tt-dim-card__tags">
        <span
          v-for="item in dimension.modules"
          :key="item.code"
          class="tt-dim-tag"
        >
          <span
            class="tt-dim-tag__dot"
            aria-hidden="true"
          />
          {{ item.name }}
        </span>
      </div>
    </div>

    <div
      v-else
      class="tt-dim-card__custom-body"
    >
      <div class="tt-custom-bar">
        <div class="tt-custom-bar__left">
          <el-input
            v-model="keyword"
            clearable
            size="small"
            :placeholder="`搜索${shortLabel}`"
            :aria-label="`搜索${shortLabel}`"
            class="tt-dim-search"
          >
            <template #prefix>
              <el-icon><Search /></el-icon>
            </template>
          </el-input>
          <button
            v-if="changesCount > 0"
            type="button"
            class="tt-dirty-toggle"
            :class="{ 'is-active': onlyChanged }"
            @click="onlyChanged = !onlyChanged"
          >
            仅看已改 ({{ changesCount }})
          </button>
        </div>
        <div class="tt-batch-bar">
          <span>批量：</span>
          <button
            v-for="opt in batchOptions"
            :key="opt.level"
            type="button"
            class="tt-batch-btn"
            :disabled="disabled || !levelWithin(opt.level, menuLevel)"
            :title="batchTitle(opt.level, opt.batch)"
            @click="emit('batchSet', opt.level)"
          >
            {{ opt.batch }}
          </button>
        </div>
      </div>

      <div class="tt-grid">
        <p
          v-if="!filteredItems.length"
          class="tt-grid__empty"
        >
          没有匹配的分类项
        </p>
        <div
          v-for="item in filteredItems"
          :key="item.code"
          class="tt-item-card"
          :class="[
            `is-${levelOf(grants, item.code).toLowerCase()}`,
            { 'is-changed': isChanged(grants, original, item.code) },
          ]"
        >
          <button
            type="button"
            class="tt-item-card__name"
            :disabled="disabled"
            :title="quickToggleTitle(item)"
            @click="onQuickToggle(item)"
          >
            <span
              v-if="isChanged(grants, original, item.code)"
              class="tt-item-card__dot"
              title="已修改"
            />
            <span class="tt-item-card__text">{{ item.name }}</span>
            <span
              v-if="inheritedLevel(item.code) !== 'NONE'"
              class="tt-item-card__inherited"
              :title="`角色已继承：${LEVEL_TEXT[inheritedLevel(item.code)]}`"
            >角色</span>
          </button>
          <div
            class="tt-seg"
            role="group"
            :aria-label="`${item.name}权限`"
          >
            <button
              v-for="opt in CAP_OPTIONS"
              :key="opt.key"
              type="button"
              :aria-pressed="capOn(item, opt.cap)"
              :aria-label="`${item.name} ${opt.label}`"
              class="tt-seg__btn"
              :class="[`is-${opt.key}`, { 'is-active': capOn(item, opt.cap) }]"
              :disabled="disabled || isBlocked(item, opt.cap)"
              :title="capTitle(item, opt)"
              @click="onToggleCap(item, opt.cap)"
            >
              {{ opt.short }}
            </button>
          </div>
        </div>
      </div>
    </div>
  </section>
</template>

<style scoped src="./thinktank-scope.css"></style>
