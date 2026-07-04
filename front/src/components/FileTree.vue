<template>
  <div class="file-tree">
    <div class="tree-header">
      <span class="tree-title">文件</span>
    </div>
    <div v-if="loading" class="tree-loading">加载中...</div>
    <div v-else-if="tree.length === 0" class="tree-empty">暂无文件</div>
    <div v-else class="tree-list">
      <TreeNode
        v-for="node in tree"
        :key="node.path"
        :node="node"
        :level="0"
        :selected-path="selectedPath"
        @select="$emit('select', $event)"
      />
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted, watch } from 'vue'
import { filesAPI } from '@/api'
import TreeNode from './TreeNode.vue'

const props = defineProps<{
  projectId: number
  selectedPath?: string
}>()

defineEmits<{
  select: [path: string]
}>()

const tree = ref<any[]>([])
const loading = ref(true)

async function loadTree() {
  loading.value = true
  try {
    const res = await filesAPI.getTree(props.projectId)
    tree.value = res.data.tree || []
  } catch (err) {
    console.error('Failed to load file tree:', err)
  } finally {
    loading.value = false
  }
}


onMounted(loadTree)

watch(() => props.projectId, loadTree)

defineExpose({ refresh: loadTree })
</script>

<style scoped>
.file-tree {
  height: 100%;
  overflow-y: auto;
  padding: 4px 0;
}

.tree-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 12px;
  border-bottom: 1px solid var(--border-color);
}

.tree-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--text-primary);
}

.tree-loading,
.tree-empty {
  padding: 16px;
  text-align: center;
  color: var(--text-muted);
  font-size: 13px;
}
</style>