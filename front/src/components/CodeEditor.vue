<template>
  <div class="code-editor">
    <div v-if="!filePath" class="editor-empty">
      <p>选择一个文件以查看代码</p>
    </div>
    <div v-else-if="loading" class="editor-message">
      <p>加载中...</p>
    </div>
    <div v-else-if="errorMsg" class="editor-message error">
      <p>{{ errorMsg }}</p>
    </div>
    <div v-else class="editor-monaco">
      <vue-monaco-editor
        v-model:value="fileContent"
        :theme="'vs'"
        :options="MONACO_OPTIONS"
        :language="language"
      />
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, watch, computed } from 'vue'
import { filesAPI } from '@/api'
import { VueMonacoEditor } from '@guolao/vue-monaco-editor'

const props = defineProps<{
  projectId: number
  filePath: string | null
}>()

const loading = ref(false)
const fileContent = ref('')
const errorMsg = ref('')

const language = computed(() => {
  const ext = props.filePath?.split('.').pop()?.toLowerCase()
  const map: Record<string, string> = {
    ts: 'typescript',
    tsx: 'typescript',
    js: 'javascript',
    jsx: 'javascript',
    vue: 'html',
    html: 'html',
    css: 'css',
    scss: 'scss',
    json: 'json',
    md: 'markdown',
    py: 'python',
    rs: 'rust',
    go: 'go',
    java: 'java',
    yml: 'yaml',
    yaml: 'yaml',
    xml: 'xml',
    sql: 'sql',
    sh: 'shell',
    bash: 'shell',
    dockerfile: 'dockerfile',
  }
  return map[ext || ''] || 'plaintext'
})

const MONACO_OPTIONS = {
  minimap: { enabled: false },
  lineNumbers: 'on',
  scrollBeyondLastLine: false,
  fontSize: 13,
  fontFamily: "'JetBrains Mono', 'Fira Code', monospace",
  automaticLayout: true,
  readOnly: true,
  wordWrap: 'on',
  tabSize: 2,
  renderWhitespace: 'selection',
  bracketPairColorization: { enabled: true },
  padding: { top: 8 },
}

watch(() => props.filePath, async (newPath) => {
  errorMsg.value = ''
  if (!newPath) {
    fileContent.value = ''
    return
  }
  loading.value = true
  try {
    const res = await filesAPI.read(props.projectId, newPath)
    fileContent.value = res.data.content ?? '(empty)'
  } catch (err: any) {
    errorMsg.value = err?.response?.data?.detail || err?.message || '读取文件失败'
  } finally {
    loading.value = false
  }
})

defineExpose({
  refresh: async () => {
    if (props.filePath) {
      try {
        const res = await filesAPI.read(props.projectId, props.filePath)
        fileContent.value = res.data.content ?? '(empty)'
      } catch (err: any) {
        errorMsg.value = err?.response?.data?.detail || err?.message || '刷新失败'
      }
    }
  }
})
</script>

<style scoped>
.code-editor {
  height: 100%;
  overflow: hidden;
}

.editor-empty,
.editor-message {
  display: flex;
  align-items: center;
  justify-content: center;
  height: 100%;
  font-size: 14px;
  color: var(--text-muted);
}

.editor-message.error {
  color: #e74c3c;
}

.editor-monaco {
  height: 100%;
}
</style>
