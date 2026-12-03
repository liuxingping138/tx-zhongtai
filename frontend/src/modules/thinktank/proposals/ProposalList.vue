<script setup lang="ts">
import LibraryList from '../shared/LibraryList.vue'
import { PROPOSAL_LIBRARY } from './library'
</script>

<template>
  <LibraryList :config="PROPOSAL_LIBRARY" />
</template>
