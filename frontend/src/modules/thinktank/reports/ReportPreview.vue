<script setup lang="ts">
import LibraryPreview from '../shared/LibraryPreview.vue'
import { REPORT_LIBRARY } from './library'
</script>

<template>
  <LibraryPreview :config="REPORT_LIBRARY" />
</template>
