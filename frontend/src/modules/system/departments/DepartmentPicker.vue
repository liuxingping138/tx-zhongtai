<script setup lang="ts">
import { computed } from 'vue'

import type { DepartmentOption } from '@/api/departments'
import { selectOptions } from './departmentTree'

/** 给人选一个部门：树形下拉，停用的部门置灰不可选；可清空表示未分配。 */
const props = defineProps<{ departments: DepartmentOption[]; disabled?: boolean }>()
const model = defineModel<string>({ required: true })

const options = computed(() => selectOptions(props.departments, { disableInactive: true }))
</script>

<template>
  <el-tree-select
    v-model="model"
    :data="options"
    check-strictly
    default-expand-all
    clearable
    filterable
    :render-after-expand="false"
    :disabled="disabled"
    placeholder="未分配"
    no-data-text="还没有部门，先到「部门管理」里建"
    class="department-picker"
    aria-label="部门"
  />
</template>

<style scoped>
.department-picker { width: 100%; }
</style>
