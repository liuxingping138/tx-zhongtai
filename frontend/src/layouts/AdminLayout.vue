<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ArrowDown, ArrowRight, Expand, Fold, Moon, Search, Sunny, User } from '@element-plus/icons-vue'
import UserAccountMenu from '@/layouts/UserAccountMenu.vue'
import QuickJumpDialog from './QuickJumpDialog.vue'
import { useWorkspace } from './workspace'
import { useMenuBadges } from './menuBadges'
import {
  canOpenQuickJump,
  expandSectionFor,
  isComposing,
  readStorageBool,
  readStorageRecord,
  resolveDomainTarget,
  writeStorageBool,
  writeStorageRecord,
} from './navState'
import { useTheme } from '@/composables/useTheme'
import { useActivityTracker } from '@/composables/useActivityTracker'
import logoUrl from '@/assets/brand/telelands-logo.svg'
import '@/styles/workspace.css'

const RAIL_STORAGE_KEY = 'zt:nav:rail-collapsed'
const SECTIONS_STORAGE_KEY = 'zt:nav:collapsed-sections'
const LAST_PATHS_STORAGE_KEY = 'zt:nav:last-paths'

const { groups } = useWorkspace()
const { counts: badges } = useMenuBadges()
const { isDark, toggleTheme } = useTheme()
useActivityTracker()
const route = useRoute()
const activePath = computed(() => (typeof route.meta.menuPath === 'string' && route.meta.menuPath) || route.path)
const activeGroup = computed(() => groups.value.find(group => group.entries.some(entry => entry.path === activePath.value)))
// 平台概览与个人设置是独立全宽仪表盘页，不展示左侧子菜单栏，释放横向展示空间。
const showSidebar = computed(() => route.name !== 'profile' && activeGroup.value?.key !== 'overview')
// 403 等不在任何菜单下的页面继续展示第一个可用分组，避免空白侧栏。
const sidebarGroup = computed(() => activeGroup.value ?? groups.value[0])
const firstModulePath = computed(() => groups.value[0]?.entries[0]?.path || '/no-modules')

const railCollapsed = ref(readStorageBool(RAIL_STORAGE_KEY, false))
const collapsed = ref<Record<string, boolean>>(readStorageRecord<boolean>(SECTIONS_STORAGE_KEY))
const lastPaths = ref<Record<string, string>>(readStorageRecord<string>(LAST_PATHS_STORAGE_KEY))
const quickJumpOpen = ref(false)
const quickJumpBtnRef = ref<HTMLButtonElement | null>(null)
const isMac = typeof navigator !== 'undefined' && /mac|iphone|ipad/i.test(navigator.platform || navigator.userAgent)
const shortcutHint = isMac ? '⌘K' : 'Ctrl K'

function toggleRail() {
  railCollapsed.value = !railCollapsed.value
  writeStorageBool(RAIL_STORAGE_KEY, railCollapsed.value)
}

function toggleSection(id: string) {
  collapsed.value = { ...collapsed.value, [id]: !collapsed.value[id] }
  writeStorageRecord(SECTIONS_STORAGE_KEY, collapsed.value)
}

watch([activePath, activeGroup], ([path, group]) => {
  if (!group || !path) return
  if (!group.entries.some(entry => entry.path === path)) return
  if (lastPaths.value[group.key] === path) return
  lastPaths.value = { ...lastPaths.value, [group.key]: path }
  writeStorageRecord(LAST_PATHS_STORAGE_KEY, lastPaths.value)
}, { immediate: true })

// 记住的折叠状态可能把当前页所在的分组收起来了（比如从「查找模块」直接跳进去）：展开它，侧栏上才看得到当前页。
watch([activePath, sidebarGroup], ([path, group]) => {
  const next = expandSectionFor(collapsed.value, group, path)
  if (!next) return
  collapsed.value = next
  writeStorageRecord(SECTIONS_STORAGE_KEY, next)
}, { immediate: true })

watch(quickJumpOpen, (open, wasOpen) => {
  if (!open && wasOpen) {
    void nextTick(() => quickJumpBtnRef.value?.focus())
  }
})

function onGlobalKeydown(event: KeyboardEvent) {
  if (!(event.metaKey || event.ctrlKey) || event.key.toLowerCase() !== 'k' || isComposing(event)) return
  if (quickJumpOpen.value) {
    event.preventDefault()
    quickJumpOpen.value = false
    return
  }
  // 编辑弹窗开着、光标在多行文本里时不抢这个快捷键，也不拦浏览器自己的
  if (!canOpenQuickJump(event.target)) return
  event.preventDefault()
  quickJumpOpen.value = true
}

onMounted(() => window.addEventListener('keydown', onGlobalKeydown))
onBeforeUnmount(() => window.removeEventListener('keydown', onGlobalKeydown))
</script>

<template>
  <div class="workspace-shell">
    <a
      class="workspace-skip"
      href="#workspace-main"
    >跳到内容</a>
    <header class="workspace-masthead">
      <router-link
        :to="{ path: firstModulePath }"
        class="workspace-brand"
        aria-label="腾信睿德，进入业务模块"
      >
        <img
          :src="logoUrl"
          alt="腾信睿德"
          width="300"
          height="83"
        >
      </router-link>
      <span class="workspace-platform-name">鲲宇数智</span>
      <span
        class="workspace-brand-sep"
        aria-hidden="true"
      />
      <nav
        class="workspace-domains"
        aria-label="一级模块"
      >
        <router-link
          v-for="group in groups"
          :key="group.key"
          :to="{ path: resolveDomainTarget(group, activeGroup?.key, lastPaths) }"
          :class="{ 'is-active': activeGroup?.key === group.key }"
          :aria-current="activeGroup?.key === group.key ? 'true' : undefined"
        >
          <el-icon
            class="domain-icon"
            aria-hidden="true"
          >
            <component :is="group.icon" />
          </el-icon>
          <span>{{ group.title }}</span>
        </router-link>
      </nav>
      <div class="workspace-masthead-actions">
        <button
          ref="quickJumpBtnRef"
          type="button"
          class="quick-jump-btn"
          :title="`查找业务模块 (${shortcutHint})`"
          :aria-label="`查找业务模块 (${shortcutHint})`"
          @click="quickJumpOpen = true"
        >
          <el-icon
            :size="15"
            aria-hidden="true"
          >
            <Search />
          </el-icon>
          <span class="quick-jump-btn__label">查找模块</span>
          <kbd class="quick-jump-btn__kbd">{{ shortcutHint }}</kbd>
        </button>
        <button
          type="button"
          class="theme-toggle-btn"
          :title="isDark ? '切换到浅色模式' : '切换到深色模式'"
          :aria-label="isDark ? '切换到浅色模式' : '切换到深色模式'"
          @click="toggleTheme"
        >
          <el-icon :size="16">
            <Sunny v-if="isDark" />
            <Moon v-else />
          </el-icon>
        </button>
        <UserAccountMenu tone="header" />
      </div>
    </header>
    <div class="workspace-body">
      <aside
        v-if="showSidebar"
        class="workspace-rail"
        :class="{ 'is-collapsed': railCollapsed }"
        :aria-label="(sidebarGroup?.title || '工作空间') + '子模块'"
      >
        <div
          v-if="!railCollapsed && sidebarGroup"
          class="workspace-rail__head"
        >
          {{ sidebarGroup.title }}
        </div>
        <nav
          class="workspace-module-nav"
          aria-label="子模块导航"
        >
          <template v-if="railCollapsed && sidebarGroup">
            <el-tooltip
              v-for="entry in sidebarGroup.entries"
              :key="entry.path"
              :content="badges[entry.path] ? `${entry.title}（待审 ${badges[entry.path]?.toLocaleString()}）` : entry.title"
              placement="right"
              :show-after="160"
            >
              <router-link
                :to="{ path: entry.path }"
                class="workspace-nav-icon-link"
                :class="{ 'is-active': activePath === entry.path }"
                :aria-label="entry.title"
                :aria-current="activePath === entry.path ? 'page' : undefined"
              >
                <el-icon aria-hidden="true">
                  <component :is="entry.icon" />
                </el-icon>
                <span
                  v-if="badges[entry.path]"
                  class="workspace-badge-dot"
                  aria-hidden="true"
                />
              </router-link>
            </el-tooltip>
          </template>
          <template v-else-if="sidebarGroup?.sections?.length">
            <router-link
              v-for="entry in sidebarGroup.directEntries ?? []"
              :key="entry.path"
              :to="{ path: entry.path }"
              :class="{ 'is-active': activePath === entry.path }"
              :aria-current="activePath === entry.path ? 'page' : undefined"
            >
              <el-icon aria-hidden="true">
                <component :is="entry.icon" />
              </el-icon>
              <span>{{ entry.title }}</span>
              <span
                v-if="badges[entry.path]"
                class="workspace-badge"
                :title="`待审 ${badges[entry.path]} 个`"
              >
                <span class="sr-only">待审</span>{{ badges[entry.path]?.toLocaleString() }}
              </span>
            </router-link>
            <div
              v-for="sec in sidebarGroup.sections"
              :key="sec.id"
              class="workspace-section"
            >
              <button
                type="button"
                class="workspace-section-title"
                :aria-expanded="!collapsed[sec.id]"
                @click="toggleSection(sec.id)"
              >
                <el-icon aria-hidden="true">
                  <ArrowRight v-if="collapsed[sec.id]" />
                  <ArrowDown v-else />
                </el-icon>
                <span>{{ sec.title }}</span>
              </button>
              <div
                v-show="!collapsed[sec.id]"
                class="workspace-section-items"
              >
                <router-link
                  v-for="entry in sec.entries"
                  :key="entry.path"
                  :to="{ path: entry.path }"
                  :class="{ 'is-active': activePath === entry.path }"
                  :aria-current="activePath === entry.path ? 'page' : undefined"
                >
                  <el-icon aria-hidden="true">
                    <component :is="entry.icon" />
                  </el-icon>
                  <span>{{ entry.title }}</span>
                  <span
                    v-if="badges[entry.path]"
                    class="workspace-badge"
                    :title="`待审 ${badges[entry.path]} 个`"
                  >
                    <span class="sr-only">待审</span>{{ badges[entry.path]?.toLocaleString() }}
                  </span>
                </router-link>
                <div
                  v-if="sec.entries.length === 0"
                  class="workspace-section-empty"
                >
                  {{ sec.emptyHint || '暂无模块' }}
                </div>
              </div>
            </div>
          </template>
          <template v-else-if="sidebarGroup">
            <router-link
              v-for="entry in sidebarGroup.entries"
              :key="entry.path"
              :to="{ path: entry.path }"
              :class="{ 'is-active': activePath === entry.path }"
              :aria-current="activePath === entry.path ? 'page' : undefined"
            >
              <el-icon aria-hidden="true">
                <component :is="entry.icon" />
              </el-icon>
              <span>{{ entry.title }}</span>
              <span
                v-if="badges[entry.path]"
                class="workspace-badge"
                :title="`待审 ${badges[entry.path]} 个`"
              >
                <span class="sr-only">待审</span>{{ badges[entry.path]?.toLocaleString() }}
              </span>
            </router-link>
          </template>
          <template v-else>
            <router-link
              :to="{ name: 'profile' }"
              :class="{ 'is-active': route.name === 'profile' }"
              :aria-current="route.name === 'profile' ? 'page' : undefined"
            >
              <el-icon><User /></el-icon><span>个人设置</span>
            </router-link>
          </template>
        </nav>
        <div class="workspace-rail__footer">
          <el-tooltip
            :content="railCollapsed ? '展开侧栏' : '收起侧栏'"
            placement="right"
            :disabled="!railCollapsed"
            :show-after="160"
          >
            <button
              type="button"
              class="workspace-rail__toggle"
              :aria-expanded="!railCollapsed"
              :aria-label="railCollapsed ? '展开侧栏' : '收起侧栏'"
              @click="toggleRail"
            >
              <el-icon aria-hidden="true">
                <Expand v-if="railCollapsed" />
                <Fold v-else />
              </el-icon>
              <span v-if="!railCollapsed">收起侧栏</span>
            </button>
          </el-tooltip>
        </div>
      </aside>
      <main
        id="workspace-main"
        class="workspace-main"
        tabindex="-1"
      >
        <router-view v-slot="{ Component }">
          <transition
            name="page-fade"
            mode="out-in"
          >
            <component :is="Component" />
          </transition>
        </router-view>
      </main>
    </div>
    <QuickJumpDialog
      v-model="quickJumpOpen"
      :groups="groups"
      :active-path="activePath"
      :badges="badges"
    />
  </div>
</template>
