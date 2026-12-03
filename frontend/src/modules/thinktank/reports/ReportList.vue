<script setup lang="ts">
import LibraryList from '../shared/LibraryList.vue'
import { REPORT_LIBRARY } from './library'
</script>

<template>
  <LibraryList :config="REPORT_LIBRARY" />
</template>
