<template>
  <Teleport to="body">
    <div v-if="modelValue" class="upload-overlay" @click.self="handleClose">
      <div class="upload-dialog">
        <div class="dialog-header">
          <span>📤 上传文件</span>
          <button class="close-btn" @click="handleClose">✕</button>
        </div>

        <div class="dialog-body">
          <!-- Target folder -->
          <div class="form-group">
            <label>目标文件夹</label>
            <select v-model="targetFolder" class="folder-select">
              <option value="">根目录 (/)</option>
              <option v-for="d in directories" :key="d.path" :value="d.path">
                {{ d.label }}
              </option>
            </select>
          </div>

          <!-- File picker -->
          <div class="form-group">
            <label>选择文件</label>
            <div class="file-input-wrapper">
              <input
                ref="fileInputRef"
                type="file"
                multiple
                @change="onFilesChange"
                class="file-input"
              />
            </div>
          </div>

          <!-- Selected files -->
          <div v-if="selectedFiles.length" class="selected-files">
            <div class="files-label">已选择 {{ selectedFiles.length }} 个文件：</div>
            <ul>
              <li v-for="(f, i) in selectedFiles" :key="i">
                📄 {{ f.name }}
                <span class="file-size">({{ formatSize(f.size) }})</span>
              </li>
            </ul>
          </div>

          <!-- Error -->
          <div v-if="error" class="upload-error">{{ error }}</div>
        </div>

        <div class="dialog-footer">
          <button class="btn-cancel" @click="handleClose" :disabled="uploading">取消</button>
          <button
            class="btn-upload"
            @click="handleUpload"
            :disabled="uploading || !selectedFiles.length"
          >
            {{ uploading ? '上传中...' : '上传' }}
          </button>
        </div>
      </div>
    </div>
  </Teleport>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue'
import { filesAPI } from '@/api'

const props = defineProps<{
  projectId: number
  modelValue: boolean
}>()

const emit = defineEmits<{
  'update:modelValue': [value: boolean]
  uploaded: []
}>()

const fileInputRef = ref<HTMLInputElement>()
const targetFolder = ref('')
const selectedFiles = ref<File[]>([])
const uploading = ref(false)
const error = ref('')
const directories = ref<{ path: string; label: string }[]>([])

function extractDirectories(nodes: any[], prefix: string = ''): { path: string; label: string }[] {
  const dirs: { path: string; label: string }[] = []
  for (const node of nodes) {
    if (node.type === 'directory') {
      const fullPath = prefix ? `${prefix}/${node.name}` : node.name
      dirs.push({ path: fullPath, label: fullPath })
      if (node.children) {
        dirs.push(...extractDirectories(node.children, fullPath))
      }
    }
  }
  return dirs
}

watch(() => props.modelValue, async (visible) => {
  if (visible) {
    // Reset state
    targetFolder.value = ''
    selectedFiles.value = []
    error.value = ''
    // Load directories for the dropdown
    try {
      const res = await filesAPI.getTree(props.projectId)
      directories.value = extractDirectories(res.data.tree || [])
    } catch {
      directories.value = []
    }
  }
})

function onFilesChange(e: Event) {
  const input = e.target as HTMLInputElement
  if (input.files) {
    selectedFiles.value = Array.from(input.files)
  }
}

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

async function handleUpload() {
  if (!selectedFiles.value.length) return

  uploading.value = true
  error.value = ''

  try {
    await Promise.all(
      selectedFiles.value.map(file =>
        filesAPI.upload(props.projectId, targetFolder.value, file)
      )
    )
    emit('uploaded')
    handleClose()
  } catch (err: any) {
    error.value = err?.response?.data?.detail || '上传失败，请重试'
  } finally {
    uploading.value = false
  }
}

function handleClose() {
  emit('update:modelValue', false)
}
</script>

<style scoped>
.upload-overlay {
  position: fixed;
  inset: 0;
  background: rgba(0, 0, 0, 0.4);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 1000;
}

.upload-dialog {
  background: var(--bg-primary);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-lg);
  width: 420px;
  max-width: 90vw;
  max-height: 80vh;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.dialog-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 14px 16px;
  border-bottom: 1px solid var(--border-color);
  font-size: 14px;
  font-weight: 600;
}

.close-btn {
  width: 24px;
  height: 24px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 14px;
  color: var(--text-muted);
  border-radius: 4px;
  transition: all 0.15s;
}

.close-btn:hover {
  background: var(--bg-tertiary);
  color: var(--text-primary);
}

.dialog-body {
  padding: 16px;
  overflow-y: auto;
  flex: 1;
}

.form-group {
  margin-bottom: 14px;
}

.form-group label {
  display: block;
  font-size: 12px;
  font-weight: 600;
  color: var(--text-secondary);
  margin-bottom: 6px;
}

.folder-select {
  width: 100%;
  padding: 7px 10px;
  border: 1px solid var(--border-color);
  border-radius: var(--radius-sm);
  font-size: 13px;
  background: var(--bg-primary);
  color: var(--text-primary);
  outline: none;
}

.folder-select:focus {
  border-color: var(--color-primary);
}

.file-input-wrapper {
  border: 1px dashed var(--border-color);
  border-radius: var(--radius-sm);
  padding: 8px 12px;
  transition: border-color 0.15s;
}

.file-input-wrapper:hover {
  border-color: var(--color-primary);
}

.file-input {
  font-size: 13px;
  width: 100%;
}

.selected-files {
  margin-top: 8px;
}

.files-label {
  font-size: 12px;
  color: var(--text-secondary);
  margin-bottom: 4px;
}

.selected-files ul {
  list-style: none;
  padding: 0;
  margin: 0;
  max-height: 120px;
  overflow-y: auto;
}

.selected-files li {
  font-size: 12px;
  padding: 3px 0;
  color: var(--text-primary);
}

.file-size {
  color: var(--text-muted);
  font-size: 11px;
}

.upload-error {
  margin-top: 10px;
  padding: 8px 12px;
  background: #fef2f2;
  color: #dc2626;
  font-size: 12px;
  border-radius: var(--radius-sm);
}

.dialog-footer {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  padding: 12px 16px;
  border-top: 1px solid var(--border-color);
}

.btn-cancel {
  padding: 6px 16px;
  font-size: 13px;
  color: var(--text-secondary);
  background: var(--bg-tertiary);
  border-radius: var(--radius-sm);
  transition: background 0.15s;
}

.btn-cancel:hover:not(:disabled) {
  background: var(--border-color);
}

.btn-cancel:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.btn-upload {
  padding: 6px 16px;
  font-size: 13px;
  font-weight: 500;
  color: white;
  background: var(--color-primary);
  border-radius: var(--radius-sm);
  transition: background 0.15s;
}

.btn-upload:hover:not(:disabled) {
  background: var(--color-primary-hover);
}

.btn-upload:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
</style>