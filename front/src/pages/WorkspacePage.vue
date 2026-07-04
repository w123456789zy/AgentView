<template>
  <div class="workspace">
    <!-- Header -->
    <header class="workspace-header">
      <div class="header-left">
        <button class="back-btn" @click="goBack" title="返回项目列表">
          ← 返回
        </button>
        <span class="project-name">{{ projectName }}</span>
      </div>
      <div class="header-right">
        <span v-if="devStatus === 'running'" class="status-badge running">● 预览运行中</span>
        <span v-else class="status-badge stopped">○ 预览未启动</span>
      </div>
    </header>

    <!-- Three-panel layout -->
    <div class="workspace-body" ref="bodyRef">
      <!-- Left: Chat Panel -->
      <div class="panel chat-panel" :style="{ width: panelWidths.chat + 'px' }">
        <div class="panel-header">
          <span>💬 对话</span>
        </div>
        <div class="panel-content chat-content">
          <ChatPanel
            :project-id="projectId"
            :on-file-changed="handleFileChanged"
            :on-preview-ready="handlePreviewReady"
          />
        </div>
      </div>

      <!-- Resizer 1 -->
      <div class="resizer" @mousedown="startResize('chat', $event)"></div>

      <!-- Center: File Tree + Editor/Preview tabs -->
      <div class="panel center-panel" :style="{ flex: 1 }">
        <div class="center-top">
          <!-- Left: File Tree -->
          <div class="panel file-tree-panel" :style="{ width: panelWidths.files + 'px' }">
            <div class="panel-header">
              <span>📁 文件</span>
              <div class="header-actions">
                <button class="header-btn" @click="handleNewFile" title="新建文件">📄</button>
                <button class="header-btn" @click="handleNewFolder" title="新建文件夹">📁</button>
                <button class="header-btn" @click="showUploadDialog = true" title="上传文件">📤</button>
                <button class="header-btn" @click="handleDownload" title="下载项目为ZIP">⬇️</button>
              </div>
            </div>
            <div class="panel-content file-tree-content">
              <FileTree
                ref="fileTreeRef"
                :project-id="projectId"
                :selected-path="selectedFile"
                @select="selectedFile = $event"
              />
            </div>
          </div>

          <!-- Resizer 2 -->
          <div class="resizer" @mousedown="startResize('files', $event)"></div>

          <!-- Main: Code Editor / Preview tabs -->
          <div class="panel editor-preview-panel" style="flex: 1">
            <div class="panel-header">
              <div class="tab-buttons">
                <button
                  class="tab-btn"
                  :class="{ active: mainTab === 'editor' }"
                  @click="mainTab = 'editor'"
                >
                  📝 代码
                </button>
                <button
                  class="tab-btn"
                  :class="{ active: mainTab === 'preview' }"
                  @click="mainTab = 'preview'"
                >
                  🌐 预览
                </button>
              </div>
              <span v-show="mainTab === 'editor'" class="editor-title">
                {{ selectedFile ? selectedFile.split('/').pop() : '代码编辑器' }}
              </span>
            </div>
            <div class="panel-content main-content">
              <!-- Code Editor Tab -->
              <div v-show="mainTab === 'editor'" class="tab-content editor-tab">
                <CodeEditor
                  ref="editorRef"
                  :project-id="projectId"
                  :file-path="selectedFile"
                />
              </div>
              <!-- Preview Tab -->
              <div v-show="mainTab === 'preview'" class="tab-content preview-tab">
                <PreviewFrame
                  :project-id="projectId"
                  :refresh-key="previewRefreshKey"
                  :static-path="staticPreviewPath"
                  @ask-ai-fix="handleAskAiFix"
                />
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- Upload Dialog -->
    <UploadDialog
      v-model="showUploadDialog"
      :project-id="projectId"
      @uploaded="handleUploadDone"
    />
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, onMounted, onUnmounted } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { projectsAPI, filesAPI } from '@/api'
import FileTree from '@/components/FileTree.vue'
import CodeEditor from '@/components/CodeEditor.vue'
import ChatPanel from '@/components/chat/ChatPanel.vue'
import PreviewFrame from '@/components/PreviewFrame.vue'
import UploadDialog from '@/components/UploadDialog.vue'

const router = useRouter()
const route = useRoute()
const projectId = Number(route.params.id)
const projectName = ref('加载中...')
const activeFile = ref('')
const selectedFile = ref<string | null>(null)
const devStatus = ref('stopped')
const previewRefreshKey = ref(0)
const staticPreviewPath = ref<string | null>(null)
const showUploadDialog = ref(false)
const mainTab = ref<'editor' | 'preview'>('editor')

const bodyRef = ref<HTMLElement>()
const fileTreeRef = ref<InstanceType<typeof FileTree>>()
const editorRef = ref<InstanceType<typeof CodeEditor>>()

// Panel widths
const panelWidths = reactive({
  chat: 360,
  files: 220,
  preview: 400,
})

// Resize state
let resizing: string | null = null

function startResize(panel: string, e: MouseEvent) {
  resizing = panel
  document.addEventListener('mousemove', onResize)
  document.addEventListener('mouseup', stopResize)
  e.preventDefault()
}

function onResize(e: MouseEvent) {
  if (!resizing || !bodyRef.value) return
  const rect = bodyRef.value.getBoundingClientRect()
  const minWidth = 200

  if (resizing === 'chat') {
    const w = e.clientX - rect.left
    panelWidths.chat = Math.max(minWidth, Math.min(w, 500))
  } else if (resizing === 'files') {
    const centerLeft = panelWidths.chat + 6
    const w = e.clientX - rect.left - centerLeft
    panelWidths.files = Math.max(150, Math.min(w, 400))
  } else if (resizing === 'preview') {
    const w = rect.right - e.clientX
    panelWidths.preview = Math.max(minWidth, Math.min(w, 600))
  }
}

function stopResize() {
  resizing = null
  document.removeEventListener('mousemove', onResize)
  document.removeEventListener('mouseup', stopResize)
}

function goBack() {
  router.push('/projects')
}

function handleAskAiFix() {
  console.log('AI fix requested for project', projectId)
}

function handleFileChanged(filePath: string) {
  console.log('[Workspace] File changed:', filePath)
  fileTreeRef.value?.refresh()
  if (selectedFile.value === filePath) {
    editorRef.value?.refresh()
  }
  previewRefreshKey.value++
}

function handlePreviewReady(data: { type: string; path?: string }) {
  if (data.type === 'static_html' && data.path) {
    staticPreviewPath.value = data.path
    // Auto-switch to preview tab
    mainTab.value = 'preview'
  } else if (data.type === 'dev_server') {
    staticPreviewPath.value = null
    // Auto-switch to preview tab
    mainTab.value = 'preview'
  }
}

function handleUploadDone() {
  fileTreeRef.value?.refresh()
}

function getDefaultDir(): string {
  if (selectedFile.value) {
    const parts = selectedFile.value.split('/')
    parts.pop()
    return parts.join('/')
  }
  return ''
}

async function handleNewFile() {
  const name = window.prompt('输入文件名：')
  if (!name || !name.trim()) return
  const dir = getDefaultDir()
  const filePath = dir ? `${dir}/${name.trim()}` : name.trim()
  try {
    await filesAPI.write(projectId, filePath, '')
    fileTreeRef.value?.refresh()
    selectedFile.value = filePath
  } catch (err: any) {
    alert(err?.response?.data?.detail || '创建文件失败')
  }
}

async function handleNewFolder() {
  const name = window.prompt('输入文件夹名：')
  if (!name || !name.trim()) return
  const dir = getDefaultDir()
  const folderPath = dir ? `${dir}/${name.trim()}` : name.trim()
  try {
    await filesAPI.mkdir(projectId, folderPath)
    fileTreeRef.value?.refresh()
  } catch (err: any) {
    alert(err?.response?.data?.detail || '创建文件夹失败')
  }
}

async function handleDownload() {
  try {
    const res = await projectsAPI.download(projectId)
    const blob = new Blob([res.data], { type: 'application/zip' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `project_${projectId}.zip`
    document.body.appendChild(a)
    a.click()
    document.body.removeChild(a)
    URL.revokeObjectURL(url)
  } catch (err: any) {
    alert(err?.response?.data?.detail || '下载失败')
  }
}

onMounted(async () => {
  try {
    const res = await projectsAPI.list()
    const project = res.data.find((p: any) => p.id === projectId)
    if (project) {
      projectName.value = project.name
    }
  } catch (err) {
    console.error('Failed to load project:', err)
  }
})

onUnmounted(() => {
  document.removeEventListener('mousemove', onResize)
  document.removeEventListener('mouseup', stopResize)
})
</script>

<style scoped>
.workspace {
  display: flex;
  flex-direction: column;
  height: 100vh;
  overflow: hidden;
}

.workspace-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 12px;
  height: var(--header-height);
  background: var(--bg-primary);
  border-bottom: 1px solid var(--border-color);
  flex-shrink: 0;
  z-index: 10;
}

.header-left {
  display: flex;
  align-items: center;
  gap: 12px;
}

.back-btn {
  padding: 4px 12px;
  font-size: 13px;
  color: var(--text-secondary);
  background: var(--bg-tertiary);
  border-radius: var(--radius-sm);
  transition: all 0.2s;
}

.back-btn:hover {
  background: var(--border-color);
}

.project-name {
  font-size: 14px;
  font-weight: 600;
}

.status-badge {
  font-size: 12px;
  padding: 3px 10px;
  border-radius: 12px;
}

.status-badge.running {
  background: #dcfce7;
  color: #16a34a;
}

.status-badge.stopped {
  background: var(--bg-tertiary);
  color: var(--text-muted);
}

.workspace-body {
  display: flex;
  flex: 1;
  overflow: hidden;
}

.panel {
  display: flex;
  flex-direction: column;
  background: var(--bg-primary);
  overflow: hidden;
}

.panel-header {
  display: flex;
  align-items: center;
  padding: 0 12px;
  height: 36px;
  font-size: 12px;
  font-weight: 600;
  color: var(--text-secondary);
  background: var(--bg-tertiary);
  border-bottom: 1px solid var(--border-color);
  flex-shrink: 0;
}

.panel-content {
  flex: 1;
  overflow: auto;
  min-height: 0;
}

.editor-content {
  overflow: hidden !important;
  position: relative;
}

.chat-panel {
  border-right: 1px solid var(--border-color);
}

.preview-panel {
  border-left: 1px solid var(--border-color);
}

.center-panel {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-width: 300px;
  overflow: hidden;
}

.center-top {
  display: flex;
  flex: 1;
  overflow: hidden;
}

.file-tree-panel {
  border-right: 1px solid var(--border-color);
}

.editor-panel {
  overflow: hidden;
}

.editor-preview-panel {
  overflow: hidden;
}

.main-content {
  position: relative;
  overflow: hidden;
}

.editor-tab,
.preview-tab {
  position: absolute;
  inset: 0;
  overflow: hidden;
}

.resizer {
  width: 5px;
  cursor: col-resize;
  background: transparent;
  transition: background 0.2s;
  flex-shrink: 0;
  z-index: 5;
}

.resizer:hover {
  background: var(--color-primary);
}

.chat-placeholder,
.file-tree-placeholder,
.editor-placeholder,
.preview-placeholder {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  height: 100%;
  color: var(--text-muted);
  font-size: 14px;
  gap: 8px;
}

.hint {
  font-size: 12px;
  color: var(--text-muted);
  opacity: 0.7;
}

.header-actions {
  margin-left: auto;
  display: flex;
  gap: 2px;
}

.header-btn {
  padding: 2px 6px;
  font-size: 13px;
  color: var(--text-muted);
  background: transparent;
  border-radius: 3px;
  transition: all 0.15s;
  line-height: 1;
}

.header-btn:hover {
  background: var(--border-color);
  color: var(--text-primary);
}

/* Tab buttons */
.tab-buttons {
  display: flex;
  gap: 2px;
}

.tab-btn {
  padding: 4px 12px;
  font-size: 12px;
  font-weight: 500;
  color: var(--text-muted);
  background: transparent;
  border: none;
  border-radius: 4px;
  cursor: pointer;
  transition: all 0.15s;
}

.tab-btn:hover {
  background: var(--border-color);
  color: var(--text-primary);
}

.tab-btn.active {
  background: var(--color-primary);
  color: white;
}

/* Tab content */
.tab-content {
  height: 100%;
  overflow: auto;
}

.tab-content.preview-tab {
  overflow: hidden;
}

.editor-title {
  margin-left: auto;
  font-size: 12px;
  color: var(--text-muted);
  font-weight: normal;
}
</style>
