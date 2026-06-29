<script setup lang="ts">
import type { Citation } from '../api/ask'

defineProps<{
  citations: Citation[]
}>()
</script>

<template>
  <div v-if="citations.length > 0" class="citation-list">
    <h3 class="citation-title">引用来源</h3>
    <ul class="citation-items">
      <li
        v-for="(citation, index) in citations"
        :key="citation.doc_id || index"
        class="citation-item"
      >
        <div class="citation-header">
          <span class="citation-doc-title">{{ citation.title }}</span>
          <code class="citation-doc-id">{{ citation.doc_id }}</code>
        </div>
        <div class="citation-source">{{ citation.source_path }}</div>
        <blockquote class="citation-quote">{{ citation.quote }}</blockquote>
      </li>
    </ul>
  </div>
</template>
