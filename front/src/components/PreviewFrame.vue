<template>
  <div class="preview-frame">
    <!-- Static HTML preview -->
    <div v-if="mode === 'static'" class="preview-static">
      <div class="static-notice">
        <span class="static-dot"></span>
        <span>静态 HTML 预览</span>
      </div>
      <iframe
        ref="staticIframeRef"
        :src="staticUrl"
        class="preview-iframe"
        @load="onStaticLoad"
      ></iframe>
    </div>

    <!-- Dev server preview -->
    <template v-else-if="mode === 'dev'">
      <!-- Loading -->
      <div v-if="loading" class="preview-loading">
        <div class="spinner"></div>
        <p>正在加载预览...</p>
      </div>

      <!-- Error -->
      <div v-else-if="error" class="preview-error">
        <div class="error-icon">⚠️</div>
        <p>预览加载失败</p>
        <p class="error-detail">{{ error }}</p>
        <button class="retry-btn" @click="reloadPreview">重新加载</button>
        <button class="fix-btn" @click="$emit('askAiFix')">让 AI 修复</button>
      </div>

      <!-- Preview iframe -->
      <iframe
        v-show="devRunning && !loading && !error"
        ref="iframeRef"
        :src="previewUrl"
        class="preview-iframe"
        @load="onIframeLoad"
        @error="onIframeError"
      ></iframe>
    </template>

    <!-- Not started -->
    <div v-else class="preview-placeholder">
      <div class="placeholder-icon">🌐</div>
      <p>预览未启动</p>
      <p class="hint">让 AI 帮你启动预览</p>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch, onMounted, onUnmounted } from 'vue'
import { devAPI } from '@/api'

const props = defineProps<{
  projectId: number
  refreshKey?: number
  staticPath?: string | null
}>()

defineEmits<{
  askAiFix: []
}>()

const iframeRef = ref<HTMLIFrameElement>()
const staticIframeRef = ref<HTMLIFrameElement>()
const devRunning = ref(false)
const loading = ref(false)
const error = ref('')
const devPort = ref<number | null>(null)
const mode = ref<'none' | 'static' | 'dev'>('none')

const previewUrl = computed(() => {
  if (!devPort.value) return ''
  return `/preview/${props.projectId}/`
})

const staticUrl = computed(() => {
  if (!props.staticPath) return ''
  return `/preview/static/${encodeURIComponent(props.staticPath)}?project_id=${props.projectId}`
})

let pollTimer: ReturnType<typeof setInterval> | null = null

async function checkStatus() {
  if (mode.value === 'static') return
  try {
    const res = await devAPI.getStatus(props.projectId)
    devRunning.value = res.data.running
    if (res.data.port) {
      devPort.value = res.data.port
    }
    if (res.data.running) {
      loading.value = false
    }
  } catch (err) {
    console.error('Failed to check dev status:', err)
  }
}

function reloadPreview() {
  error.value = ''
  loading.value = true
  if (iframeRef.value) {
    iframeRef.value.src = previewUrl.value
  }
}

function onIframeLoad() {
  loading.value = false
  error.value = ''
}

function onIframeError() {
  loading.value = false
  error.value = '无法连接到开发服务器'
}

function onStaticLoad() {
  console.log('[PreviewFrame] Static HTML loaded:', staticUrl.value)
}

// Poll for dev server status
onMounted(() => {
  checkStatus()
  pollTimer = setInterval(checkStatus, 3000)
})

onUnmounted(() => {
  if (pollTimer) {
    clearInterval(pollTimer)
  }
})

// Watch static path changes
watch(() => props.staticPath, (newPath) => {
  if (newPath) {
    mode.value = 'static'
  } else {
    mode.value = devRunning.value ? 'dev' : 'none'
  }
})

// Watch dev server status
watch(() => devRunning.value, (running) => {
  if (mode.value !== 'static') {
    mode.value = running ? 'dev' : 'none'
  }
})

// Watch for refresh events
watch(() => props.refreshKey, () => {
  if (mode.value === 'dev' && devRunning.value && iframeRef.value) {
    reloadPreview()
  } else if (mode.value === 'static' && staticIframeRef.value) {
    staticIframeRef.value.src = staticUrl.value
  }
})

defineExpose({ checkStatus })
</script>

<style scoped>
.preview-frame {
  height: 100%;
  position: relative;
  display: flex;
  flex-direction: column;
}

.preview-static {
  height: 100%;
  display: flex;
  flex-direction: column;
}

.static-notice {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 12px;
  background: #dcfce7;
  color: #16a34a;
  font-size: 12px;
  flex-shrink: 0;
}

.static-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #16a34a;
}

.preview-placeholder,
.preview-loading,
.preview-error {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  height: 100%;
  gap: 8px;
  color: var(--text-muted);
  font-size: 14px;
  padding: 20px;
  text-align: center;
}

.placeholder-icon {
  font-size: 40px;
  margin-bottom: 8px;
}

.hint {
  font-size: 12px;
  opacity: 0.7;
}

.spinner {
  width: 32px;
  height: 32px;
  border: 3px solid var(--border-color);
  border-top-color: var(--color-primary);
  border-radius: 50%;
  animation: spin 0.8s linear infinite;
}

@keyframes spin {
  to { transform: rotate(360deg); }
}

.error-icon {
  font-size: 32px;
}

.error-detail {
  font-size: 12px;
  max-width: 300px;
  word-break: break-all;
}

.retry-btn,
.fix-btn {
  padding: 6px 16px;
  font-size: 13px;
  border-radius: var(--radius-sm);
  margin-top: 4px;
  transition: all 0.2s;
}

.retry-btn {
  background: var(--bg-tertiary);
  color: var(--text-primary);
}

.retry-btn:hover {
  background: var(--border-color);
}

.fix-btn {
  background: var(--color-primary);
  color: white;
}

.fix-btn:hover {
  background: var(--color-primary-hover);
}

.preview-iframe {
  flex: 1;
  width: 100%;
  border: none;
  background: white;
}
</style>
