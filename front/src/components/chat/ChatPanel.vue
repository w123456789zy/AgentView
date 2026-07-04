<template>
  <div class="chat-panel-inner">
    <MessageList
      :messages="messages"
      :is-streaming="isStreaming"
      :event-tick="eventTick"
      @tool-background="handleToolBackground"
    />
    <div class="chat-input-area">
      <textarea
        v-model="input"
        class="chat-input"
        placeholder="告诉 AI 你想做什么..."
        rows="2"
        @keydown.enter.exact.prevent="handleSend"
        :disabled="isStreaming"
      ></textarea>
      <button
        v-if="isStreaming"
        class="stop-btn"
        @click="handleStop"
        title="停止生成"
      >
        ⏹ 停止
      </button>
      <button
        v-else
        class="send-btn"
        @click="handleSend"
        :disabled="!input.trim() || isStreaming"
      >
        发送
      </button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { useChatStream } from '@/composables/useChatStream'
import { chatAPI } from '@/api'
import MessageList from './MessageList.vue'

const props = defineProps<{
  projectId: number
  onFileChanged?: (filePath: string) => void
  onPreviewReady?: (data: { type: string; path?: string }) => void
}>()

const { messages, isStreaming, eventTick, sendMessage, stopMessage, connectBackgroundEvents, loadHistory } = useChatStream({
  onFileChanged: props.onFileChanged,
  onPreviewReady: props.onPreviewReady,
})
const input = ref('')

onMounted(async () => {
  try {
    const res = await chatAPI.getHistory(props.projectId)
    if (res.data?.messages) {
      loadHistory(res.data.messages)
    }
  } catch (err) {
    console.error('Failed to load chat history:', err)
  }
})

async function handleSend() {
  const text = input.value.trim()
  if (!text || isStreaming.value) return
  input.value = ''
  await sendMessage(props.projectId, text)
}

function handleStop() {
  stopMessage()
}

async function handleToolBackground(toolCall: any) {
  try {
    // For terminal tools, also pass the session_id from arguments
    const sessionId = toolCall.arguments?.session_id || null
    await chatAPI.moveToBackground(props.projectId, toolCall.id, sessionId)
    // The API already stops the agent loop on backend.
    // Switch to the background-events SSE to receive tool_call_finish + model output.
    connectBackgroundEvents(props.projectId)
  } catch (err) {
    console.error('Failed to move to background:', err)
  }
}
</script>

<style scoped>
.chat-panel-inner {
  display: flex;
  flex-direction: column;
  height: 100%;
}

.chat-input-area {
  display: flex;
  gap: 8px;
  padding: 12px;
  border-top: 1px solid var(--border-color);
  background: var(--bg-primary);
}

.chat-input {
  flex: 1;
  padding: 8px 12px;
  border: 1px solid var(--border-color);
  border-radius: var(--radius-sm);
  font-size: 13px;
  resize: none;
  font-family: inherit;
}

.chat-input:focus {
  border-color: var(--color-primary);
}

.send-btn {
  padding: 8px 16px;
  background: var(--color-primary);
  color: white;
  font-size: 13px;
  font-weight: 500;
  border-radius: var(--radius-sm);
  transition: background 0.2s;
  white-space: nowrap;
}

.send-btn:hover:not(:disabled) {
  background: var(--color-primary-hover);
}

.send-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.stop-btn {
  padding: 8px 16px;
  background: var(--color-error);
  color: white;
  font-size: 13px;
  font-weight: 500;
  border-radius: var(--radius-sm);
  border: none;
  cursor: pointer;
  white-space: nowrap;
  transition: opacity 0.2s;
}

.stop-btn:hover {
  opacity: 0.9;
}
</style>
