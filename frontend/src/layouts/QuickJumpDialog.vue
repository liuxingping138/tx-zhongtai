<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { Right, Search } from '@element-plus/icons-vue'

import type { WorkspaceGroup } from './workspace'
import { filterQuickEntries, isComposing, type QuickEntry } from './navState'

const props = defineProps<{
  modelValue: boolean
  groups: readonly WorkspaceGroup[]
  activePath: string
  badges: Record<string, number>
}>()

const emit = defineEmits<{
  'update:modelValue': [value: boolean]
}>()

const router = useRouter()
const keyword = ref('')
const activeIndex = ref(0)
const inputRef = ref<HTMLInputElement | null>(null)
const listRef = ref<HTMLElement | null>(null)

const visible = computed({
  get: () => props.modelValue,
  set: value => emit('update:modelValue', value),
})

const matches = computed(() => filterQuickEntries(props.groups, keyword.value))

watch(matches, () => {
  activeIndex.value = 0
})

watch(visible, async (open) => {
  if (!open) return
  keyword.value = ''
  activeIndex.value = 0
  await nextTick()
  inputRef.value?.focus()
})

function scrollActiveIntoView() {
  void nextTick(() => {
    const el = listRef.value?.querySelector<HTMLElement>('[data-active="true"]')
    el?.scrollIntoView({ block: 'nearest' })
  })
}

function onKeydown(event: KeyboardEvent) {
  // 拼音输入法选字、按回车上屏时不能当成「直达」。Safari 上屏那一下 isComposing 已是 false，要再看 keyCode 229。
  if (isComposing(event)) return
  const total = matches.value.length
  if (!total) return
  if (event.key === 'ArrowDown') {
    event.preventDefault()
    activeIndex.value = (activeIndex.value + 1) % total
    scrollActiveIntoView()
  } else if (event.key === 'ArrowUp') {
    event.preventDefault()
    activeIndex.value = (activeIndex.value - 1 + total) % total
    scrollActiveIntoView()
  } else if (event.key === 'Enter') {
    event.preventDefault()
    const target = matches.value[activeIndex.value]
    if (target) select(target)
  }
}

function select(item: QuickEntry) {
  visible.value = false
  if (item.entry.path !== props.activePath) {
    void router.push({ path: item.entry.path })
  }
}

function scopeLabel(item: QuickEntry): string {
  return item.sectionTitle ? `${item.groupTitle} / ${item.sectionTitle}` : item.groupTitle
}
</script>

<template>
  <el-dialog
    v-model="visible"
    class="quick-jump-dialog"
    width="560px"
    top="12vh"
    :show-close="false"
    :append-to-body="true"
    destroy-on-close
    aria-label="查找业务模块"
  >
    <div
      class="qj-shell"
      @keydown="onKeydown"
    >
      <div class="qj-search">
        <el-icon
          class="qj-search__icon"
          aria-hidden="true"
        >
          <Search />
        </el-icon>
        <input
          ref="inputRef"
          v-model="keyword"
          type="text"
          class="qj-search__input"
          placeholder="输入模块名称或用途关键词（如：账单、白名单、场景、爬虫）…"
          aria-label="搜索业务模块"
          autocomplete="off"
        >
        <kbd class="qj-kbd">ESC</kbd>
      </div>

      <div
        ref="listRef"
        class="qj-list"
        role="listbox"
        aria-label="匹配的业务模块"
      >
        <div
          v-if="!matches.length"
          class="qj-empty"
        >
          没有找到包含「{{ keyword }}」的模块
        </div>
        <button
          v-for="(item, idx) in matches"
          :key="item.entry.path"
          type="button"
          role="option"
          class="qj-item"
          :class="{
            'is-selected': idx === activeIndex,
            'is-current': item.entry.path === activePath,
          }"
          :data-active="idx === activeIndex"
          :aria-selected="idx === activeIndex"
          @mouseenter="activeIndex = idx"
          @click="select(item)"
        >
          <span
            class="qj-item__icon"
            aria-hidden="true"
          >
            <el-icon><component :is="item.entry.icon" /></el-icon>
          </span>
          <span class="qj-item__body">
            <span class="qj-item__head">
              <strong class="qj-item__title">{{ item.entry.title }}</strong>
              <span class="qj-item__scope">{{ scopeLabel(item) }}</span>
              <span
                v-if="badges[item.entry.path]"
                class="qj-item__badge"
              >{{ badges[item.entry.path]?.toLocaleString() }}</span>
              <span
                v-if="item.entry.path === activePath"
                class="qj-item__current"
              >当前页</span>
            </span>
            <span class="qj-item__desc">{{ item.entry.description }}</span>
          </span>
          <el-icon
            class="qj-item__go"
            aria-hidden="true"
          >
            <Right />
          </el-icon>
        </button>
      </div>

      <div class="qj-foot">
        <span><kbd class="qj-kbd">↑</kbd><kbd class="qj-kbd">↓</kbd> 选择</span>
        <span><kbd class="qj-kbd">↵</kbd> 直达</span>
        <span class="qj-foot__count">共 {{ matches.length }} 个入口</span>
      </div>
    </div>
  </el-dialog>
</template>

<style>
.quick-jump-dialog.el-dialog {
  padding: 0;
  border-radius: 14px;
  border: 1px solid var(--zt-border);
  background: var(--zt-panel);
  box-shadow: var(--zt-popper-shadow);
  overflow: hidden;
}
.quick-jump-dialog .el-dialog__header {
  display: none;
}
.quick-jump-dialog .el-dialog__body {
  padding: 0;
}
</style>

<style scoped>
.qj-shell {
  display: flex;
  flex-direction: column;
}
.qj-search {
  display: flex;
  align-items: center;
  gap: 10px;
  height: 52px;
  padding: 0 16px;
  border-bottom: 1px solid var(--zt-border);
}
.qj-search__icon {
  flex: none;
  font-size: 17px;
  color: var(--zt-blue-600);
}
.qj-search__input {
  flex: 1;
  min-width: 0;
  height: 36px;
  border: 0;
  outline: 0;
  background: transparent;
  color: var(--zt-ink-900);
  font: inherit;
  font-size: 14px;
}
.qj-search__input::placeholder {
  color: var(--zt-ink-400);
}
.qj-kbd {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 20px;
  height: 20px;
  padding: 0 5px;
  border: 1px solid var(--zt-border-strong);
  border-radius: 5px;
  background: var(--zt-surface-subtle);
  color: var(--zt-ink-500);
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 11px;
  line-height: 1;
}
.qj-list {
  max-height: 380px;
  overflow-y: auto;
  padding: 8px;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.qj-empty {
  padding: 36px 16px;
  text-align: center;
  font-size: 13px;
  color: var(--zt-ink-500);
}
.qj-item {
  display: flex;
  align-items: center;
  gap: 12px;
  width: 100%;
  padding: 9px 12px;
  border: 1px solid transparent;
  border-radius: 10px;
  background: transparent;
  text-align: left;
  cursor: pointer;
  transition: background-color 0.12s ease, border-color 0.12s ease;
}
.qj-item.is-selected {
  background: var(--el-color-primary-light-9);
  border-color: var(--el-color-primary-light-7);
}
.qj-item__icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: none;
  width: 32px;
  height: 32px;
  border-radius: 8px;
  background: var(--zt-surface-subtle);
  border: 1px solid var(--zt-border);
  color: var(--zt-ink-700);
  font-size: 16px;
}
.qj-item.is-selected .qj-item__icon {
  background: var(--zt-panel);
  border-color: var(--el-color-primary-light-5);
  color: var(--zt-blue-600);
}
.qj-item__body {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.qj-item__head {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.qj-item__title {
  font-size: 13.5px;
  font-weight: 600;
  color: var(--zt-ink-900);
  white-space: nowrap;
}
.qj-item__scope {
  font-size: 11.5px;
  color: var(--zt-ink-500);
  white-space: nowrap;
}
.qj-item__badge {
  padding: 0 6px;
  border-radius: 999px;
  background: var(--zt-warning-soft);
  border: 1px solid var(--zt-warning-border);
  color: var(--zt-warning-text);
  font-size: 11px;
  font-weight: 600;
  line-height: 17px;
  font-variant-numeric: tabular-nums;
}
.qj-item__current {
  padding: 0 6px;
  border-radius: 999px;
  background: var(--el-color-primary-light-9);
  border: 1px solid var(--el-color-primary-light-7);
  color: var(--zt-blue-600);
  font-size: 11px;
  font-weight: 600;
  line-height: 17px;
}
.qj-item__desc {
  font-size: 12px;
  color: var(--zt-ink-500);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.qj-item__go {
  flex: none;
  font-size: 14px;
  color: var(--zt-blue-600);
  opacity: 0;
  transition: opacity 0.12s ease;
}
.qj-item.is-selected .qj-item__go {
  opacity: 1;
}
.qj-foot {
  display: flex;
  align-items: center;
  gap: 16px;
  padding: 9px 16px;
  border-top: 1px solid var(--zt-divider);
  background: var(--zt-surface-subtle);
  font-size: 12px;
  color: var(--zt-ink-500);
}
.qj-foot span {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.qj-foot__count {
  margin-left: auto;
  font-variant-numeric: tabular-nums;
}
</style>
