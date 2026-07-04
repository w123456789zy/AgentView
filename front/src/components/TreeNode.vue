<template>
  <div class="tree-node">
    <div
      :class="['node-item', { selected: selectedPath === node.path }]"
      :style="{ paddingLeft: level * 16 + 8 + 'px' }"
      @click="handleClick"
    >
      <span v-if="node.type === 'directory'" class="arrow" @click.stop="toggle">
        {{ expanded ? '▾' : '▸' }}
      </span>
      <span v-else class="arrow-spacer"></span>
      <span class="icon">{{ node.type === 'directory' ? '📁' : '📄' }}</span>
      <span class="name">{{ node.name }}</span>
    </div>

    <div v-if="node.type === 'directory' && expanded && node.children">
      <TreeNode
        v-for="child in node.children"
        :key="child.path"
        :node="child"
        :level="level + 1"
        :selected-path="selectedPath"
        @select="(path: string) => emit('select', path)"
      />
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'

const props = defineProps<{
  node: any
  level: number
  selectedPath?: string
}>()

const emit = defineEmits<{
  select: [path: string]
}>()

const expanded = ref(props.level < 1)

function toggle() {
  expanded.value = !expanded.value
}

function handleClick() {
  if (props.node.type === 'file') {
    emit('select', props.node.path)
  } else {
    toggle()
  }
}
</script>

<style scoped>
.node-item {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 4px 8px;
  cursor: pointer;
  font-size: 13px;
  transition: background 0.1s;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.node-item:hover {
  background: var(--bg-tertiary);
}

.node-item.selected {
  background: var(--color-primary-light);
  color: var(--color-primary);
}

.arrow {
  width: 14px;
  font-size: 10px;
  color: var(--text-muted);
  flex-shrink: 0;
}

.arrow-spacer {
  width: 14px;
  flex-shrink: 0;
}

.icon {
  font-size: 13px;
  flex-shrink: 0;
}

.name {
  overflow: hidden;
  text-overflow: ellipsis;
}
</style>