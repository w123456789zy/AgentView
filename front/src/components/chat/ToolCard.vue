<template>
  <div :class="['tool-card', toolCall.status]">
    <div class="tool-header">
      <span class="tool-icon">{{ icon }}</span>
      <span class="tool-name">{{ toolCall.name }}</span>
      <button
        v-if="canRunInBackground && toolCall.status === 'running'"
        class="bg-btn"
        @click.stop="handleBgRun"
        title="后台运行"
      >
        ⏩ 后台运行
      </button>
      <span class="tool-status">{{ statusText }}</span>
    </div>

    <div v-if="toolCall.arguments && Object.keys(toolCall.arguments).length > 0" class="tool-args">
      <div v-for="(value, key) in displayArgs" :key="key" class="arg-item">
        <span class="arg-key">{{ key }}:</span>
        <code class="arg-value">{{ truncate(String(value), 100) }}</code>
      </div>
    </div>

    <div v-if="toolCall.result" class="tool-result">
      <pre>{{ truncate(toolCall.result, 500) }}</pre>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import type { ToolCall } from '@/types/chat'

const props = defineProps<{
  toolCall: ToolCall
}>()

const emit = defineEmits<{
  (e: 'background', toolCall: ToolCall): void
}>()

const canRunInBackground = computed(() => {
  return props.toolCall.name === 'run_shell' || props.toolCall.name === 'check_terminal' || props.toolCall.name === 'AgentViewCheckTerminal'
})

const icon = computed(() => {
  const icons: Record<string, string> = {
    list_files: '📂',
    read_file: '📖',
    write_file: '✏️',
    edit_file: '🔧',
    run_shell: '💻',
    start_terminal: '▶️',
    check_terminal: '🔍',
    send_terminal_input: '⌨️',
    start_dev_server: '🚀',
    preview_static_html: '🌐',
    search_memory: '🧠',
    add_memory: '📝',
  }
  return icons[props.toolCall.name] || '🔨'
})

const statusText = computed(() => {
  const texts: Record<string, string> = {
    pending: '等待中',
    running: '执行中...',
    success: '✓ 完成',
    error: '✗ 失败',
    stopped: '⏹ 已停止',
  }
  return texts[props.toolCall.status] || ''
})

const displayArgs = computed(() => {
  const args = { ...props.toolCall.arguments }
  if (args.content && typeof args.content === 'string') {
    args.content = args.content.substring(0, 50) + '...'
  }
  return args
})

function truncate(text: string, maxLen: number): string {
  if (!text) return ''
  return text.length > maxLen ? text.substring(0, maxLen) + '...' : text
}

function handleBgRun() {
  emit('background', props.toolCall)
}
</script>

<style scoped>
.tool-card {
  border: 1px solid var(--border-color);
  border-radius: var(--radius-sm);
  overflow: hidden;
  font-size: 12px;
}

.tool-card.running {
  border-color: var(--color-info);
}

.tool-card.success {
  border-color: var(--color-success);
}

.tool-card.error {
  border-color: var(--color-error);
}

.tool-card.stopped {
  border-color: var(--text-muted);
  opacity: 0.8;
}

.tool-header {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 6px 10px;
  background: var(--bg-tertiary);
}

.tool-icon {
  font-size: 14px;
}

.tool-name {
  font-weight: 600;
  flex: 1;
}

.tool-status {
  font-size: 11px;
  color: var(--text-muted);
  flex-shrink: 0;
}

.bg-btn {
  font-size: 11px;
  padding: 2px 8px;
  background: var(--color-info);
  color: white;
  border: none;
  border-radius: 4px;
  cursor: pointer;
  flex-shrink: 0;
  transition: opacity 0.2s;
}

.bg-btn:hover {
  opacity: 0.9;
}

.tool-args {
  padding: 6px 10px;
}

.arg-item {
  display: flex;
  gap: 4px;
  margin-bottom: 2px;
}

.arg-key {
  color: var(--text-muted);
  flex-shrink: 0;
}

.arg-value {
  color: var(--text-primary);
  font-size: 11px;
  word-break: break-all;
}

.tool-result {
  padding: 6px 10px;
  background: var(--bg-secondary);
  border-top: 1px solid var(--border-light);
  max-height: 150px;
  overflow-y: auto;
}

.tool-result pre {
  font-size: 11px;
  white-space: pre-wrap;
  word-break: break-all;
  margin: 0;
}
</style>