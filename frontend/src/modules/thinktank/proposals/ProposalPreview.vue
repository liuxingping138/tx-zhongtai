<script setup lang="ts">
import LibraryPreview from '../shared/LibraryPreview.vue'
import { PROPOSAL_LIBRARY } from './library'
</script>

<template>
  <LibraryPreview :config="PROPOSAL_LIBRARY" />
</template>
