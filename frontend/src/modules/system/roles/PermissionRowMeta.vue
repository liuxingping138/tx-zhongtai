<script setup lang="ts">
import { computed } from 'vue'
import { ArrowRight, Lock } from '@element-plus/icons-vue'

import {
  effectiveModuleLevel,
  lockReason,
  resourceKindTag,
  type ModuleEntry,
} from '@/permissions/catalog'
import { formatInheritedSummary, type PermissionDependencyHint } from '@/permissions/dependencies'
import type { GrantLevel } from '@/permissions/levels'
import { isDownloadEnabled, isLocked, isModuleChanged, levelOf, type Grants } from '@/permissions/matrix'

const SHORT_LEVEL_TEXT: Record<GrantLevel, string> = {
  NONE: '',
  READ: '仅查看',
  EXPORT: '可导出',
  MANAGE: '可管理',
  FULL: '导出+管理',
}

const props = defineProps<{
  module: ModuleEntry
  grants: Grants
  original: Grants
  roleCode?: string
  scopeBadge?: string
  inherited?: Grants
  dependencyHint?: PermissionDependencyHint
}>()

const emit = defineEmits<{
  openScope: [code: string]
  jumpDependency: [groupCode: string, moduleCode: string]
}>()

const currentLevel = computed(() => levelOf(props.grants, props.module.code))
const badgeLevel = computed(() => effectiveModuleLevel(props.module, currentLevel.value))
const downloadOn = computed(() => isDownloadEnabled(props.module, props.grants))
const locked = computed(() => isLocked(props.module, props.roleCode))
const changed = computed(() => isModuleChanged(props.module, props.grants, props.original))
const kindTag = computed(() => resourceKindTag(props.module.code))
const inheritedText = computed(() => formatInheritedSummary(props.module, props.inherited))
const isScopeWarn = computed(() =>
  Boolean(props.scopeBadge && (props.scopeBadge === '待选数据范围' || props.scopeBadge.includes(' 0/'))),
)
</script>

<template>
  <div class="perm-row__name">
    <span class="perm-row__label">{{ module.name }}</span>
    <span
      v-if="kindTag"
      class="perm-kind-tag"
      :class="`is-${kindTag.kind}`"
      :title="kindTag.title"
    >
      {{ kindTag.label }}
    </span>
    <span
      v-if="currentLevel !== 'NONE'"
      class="perm-level-pill"
      :class="`is-${badgeLevel.toLowerCase()}`"
    >
      {{ SHORT_LEVEL_TEXT[badgeLevel] }}
    </span>
    <span
      v-if="downloadOn"
      class="perm-level-pill is-download"
    >
      可下载
    </span>
    <span
      v-if="inheritedText"
      class="perm-inherited-pill"
      title="该账号通过启用角色已具备此能力，此处仅需补充额外权限，无需重复勾选"
    >
      {{ inheritedText }}
    </span>
    <el-tooltip
      v-if="locked"
      :content="lockReason(module.code, roleCode)"
      placement="top"
    >
      <el-icon
        class="perm-row__lock"
        aria-hidden="true"
      >
        <Lock />
      </el-icon>
    </el-tooltip>
    <span
      v-if="changed"
      class="perm-row__changed"
    >已修改</span>
    <button
      v-if="scopeBadge"
      type="button"
      class="perm-scope-chip"
      :class="{ 'is-all-warn': isScopeWarn }"
      :title="isScopeWarn ? '尚未选定文件类型或行业范围，点击前往「智库数据权限」正向勾选' : '点击前往「智库数据权限」调整数据范围'"
      @click="emit('openScope', module.code)"
    >
      <span>{{ scopeBadge }}</span>
      <el-icon :size="11">
        <ArrowRight />
      </el-icon>
    </button>
    <button
      v-if="dependencyHint"
      type="button"
      class="perm-dep-chip"
      :class="`is-${dependencyHint.severity}`"
      :title="dependencyHint.message"
      @click="emit('jumpDependency', dependencyHint.targetGroupCode, dependencyHint.targetCode)"
    >
      <span>{{ dependencyHint.badge }}</span>
      <el-icon :size="11">
        <ArrowRight />
      </el-icon>
    </button>
  </div>
</template>

<style scoped src="./permission-table.css"></style>
