<template>
  <div class="message-list" ref="listRef">
    <div v-if="messages.length === 0" class="empty-chat">
      <p>👋 你好！我是 AgentView AI 助手</p>
      <p class="hint">告诉我你想构建什么，我会帮你完成</p>
    </div>

    <div
      v-for="msg in messages"
      :key="msg.id"
      :class="['message', msg.role]"
    >
      <!-- User message -->
      <div v-if="msg.role === 'user'" class="user-message">
        <div class="message-content">{{ msg.content }}</div>
      </div>

      <!-- Assistant message -->
      <div v-else class="assistant-message">
        <!-- Thinking section -->
        <details v-if="msg.thinking" class="thinking-section">
          <summary>💭 思考过程</summary>
          <div class="thinking-content">{{ msg.thinking }}</div>
        </details>

        <!-- Render blocks in chronological order -->
        <template v-if="msg.blocks && msg.blocks.length > 0">
          <template v-for="block in msg.blocks" :key="block.seq">
            <!-- Tool call block -->
            <div v-if="block.type === 'tool' && block.toolCall" class="tool-calls">
              <ToolCard :tool-call="block.toolCall" @background="tc => emit('tool-background', tc)" />
            </div>
            <!-- Text block -->
            <div v-else-if="block.type === 'text' && block.text" class="message-content markdown-body" v-html="renderMarkdown(block.text)"></div>
          </template>
        </template>

        <!-- Fallback: if no blocks, show content directly -->
        <div v-else-if="msg.content" class="message-content markdown-body" v-html="renderMarkdown(msg.content)"></div>
      </div>
    </div>

    <!-- Streaming indicator -->
    <div v-if="isStreaming" class="message assistant">
      <div class="assistant-message">
        <div class="streaming-indicator">
          <span class="dot"></span>
          <span class="dot"></span>
          <span class="dot"></span>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, watch, nextTick } from 'vue'
import { marked } from 'marked'
import type { ChatMessage, ToolCall } from '@/types/chat'
import ToolCard from './ToolCard.vue'

const props = defineProps<{
  messages: ChatMessage[]
  isStreaming: boolean
  eventTick?: number
}>()

const emit = defineEmits<{
  (e: 'tool-background', toolCall: ToolCall): void
}>()

const listRef = ref<HTMLElement>()

function renderMarkdown(text: string): string {
  if (!text) return ''
  return marked.parse(text) as string
}

// Auto-scroll to bottom on any update
watch(
  () => [
    props.messages.length,
    props.isStreaming,
    props.eventTick,
  ],
  async () => {
    await nextTick()
    if (listRef.value) {
      listRef.value.scrollTop = listRef.value.scrollHeight
    }
  },
  { deep: true }
)
</script>

<style scoped>
.message-list {
  flex: 1;
  overflow-y: auto;
  padding: 16px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.empty-chat {
  text-align: center;
  padding: 40px 20px;
  color: var(--text-muted);
}

.empty-chat .hint {
  font-size: 12px;
  margin-top: 8px;
  opacity: 0.7;
}

.message {
  display: flex;
}

.message.user {
  justify-content: flex-end;
}

.user-message {
  max-width: 80%;
  padding: 10px 14px;
  background: var(--color-primary);
  color: white;
  border-radius: 12px 12px 4px 12px;
  font-size: 14px;
  line-height: 1.5;
}

.assistant-message {
  max-width: 100%;
  width: 100%;
}

.thinking-section {
  margin-bottom: 8px;
  border: 1px solid var(--border-color);
  border-radius: var(--radius-sm);
  overflow: hidden;
}

.thinking-section summary {
  padding: 6px 12px;
  font-size: 12px;
  color: var(--text-muted);
  background: var(--bg-tertiary);
  cursor: pointer;
  user-select: none;
}

.thinking-content {
  padding: 8px 12px;
  font-size: 12px;
  color: var(--text-secondary);
  white-space: pre-wrap;
  max-height: 200px;
  overflow-y: auto;
}

.tool-calls {
  margin-bottom: 8px;
}

.message-content {
  font-size: 14px;
  line-height: 1.6;
  word-break: break-word;
}

.streaming-indicator {
  display: flex;
  gap: 4px;
  padding: 8px 0;
}

.dot {
  width: 6px;
  height: 6px;
  background: var(--text-muted);
  border-radius: 50%;
  animation: bounce 1.4s infinite ease-in-out both;
}

.dot:nth-child(1) { animation-delay: -0.32s; }
.dot:nth-child(2) { animation-delay: -0.16s; }

@keyframes bounce {
  0%, 80%, 100% { transform: scale(0); }
  40% { transform: scale(1); }
}
</style>
