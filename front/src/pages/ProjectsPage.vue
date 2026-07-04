<template>
  <div class="projects-page">
    <header class="projects-header">
      <div class="header-left">
        <h1>AgentView</h1>
        <span class="user-badge">{{ username }}</span>
      </div>
      <button class="logout-btn" @click="handleLogout">退出登录</button>
    </header>

    <div class="projects-content">
      <div class="content-header">
        <h2>我的项目</h2>
        <button class="create-btn" @click="showCreateInput = true" v-if="!showCreateInput">
          + 新建项目
        </button>
      </div>

      <div v-if="showCreateInput" class="create-form">
        <input
          v-model="newProjectName"
          type="text"
          placeholder="输入项目名称"
          @keyup.enter="handleCreate"
          @keyup.escape="cancelCreate"
          ref="createInput"
          maxlength="64"
        />
        <button class="confirm-btn" @click="handleCreate" :disabled="!newProjectName.trim()">创建</button>
        <button class="cancel-btn" @click="cancelCreate">取消</button>
      </div>

      <div v-if="loading" class="loading">加载中...</div>

      <div v-else-if="projects.length === 0" class="empty-state">
        <p>还没有项目，点击上方按钮创建第一个项目</p>
      </div>

      <div v-else class="project-list">
        <div
          v-for="project in projects"
          :key="project.id"
          class="project-card"
          @click="openProject(project.id)"
        >
          <div class="project-info">
            <h3>{{ project.name }}</h3>
            <span class="project-time">{{ formatDate(project.created_at) }}</span>
          </div>
          <button class="delete-btn" @click.stop="handleDelete(project.id)" title="删除项目">
            ✕
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted, nextTick } from 'vue'
import { useRouter } from 'vue-router'
import { projectsAPI } from '@/api'

const router = useRouter()
const username = ref(localStorage.getItem('agentview_username') || '')
const projects = ref<any[]>([])
const loading = ref(true)
const showCreateInput = ref(false)
const newProjectName = ref('')
const createInput = ref<HTMLInputElement>()

onMounted(async () => {
  await loadProjects()
})

async function loadProjects() {
  loading.value = true
  try {
    const res = await projectsAPI.list()
    projects.value = res.data
  } catch (err) {
    console.error('Failed to load projects:', err)
  } finally {
    loading.value = false
  }
}

async function handleCreate() {
  const name = newProjectName.value.trim()
  if (!name) return
  try {
    await projectsAPI.create(name)
    newProjectName.value = ''
    showCreateInput.value = false
    await loadProjects()
  } catch (err) {
    console.error('Failed to create project:', err)
  }
}

function cancelCreate() {
  newProjectName.value = ''
  showCreateInput.value = false
}

function openProject(id: number) {
  router.push(`/workspace/${id}`)
}

async function handleDelete(id: number) {
  if (!confirm('确定要删除这个项目吗？此操作不可撤销。')) return
  try {
    await projectsAPI.delete(id)
    await loadProjects()
  } catch (err) {
    console.error('Failed to delete project:', err)
  }
}

function handleLogout() {
  localStorage.removeItem('agentview_token')
  localStorage.removeItem('agentview_username')
  router.push('/login')
}

function formatDate(dateStr: string) {
  if (!dateStr) return ''
  const d = new Date(dateStr)
  return d.toLocaleDateString('zh-CN', { year: 'numeric', month: '2-digit', day: '2-digit' })
}
</script>

<style scoped>
.projects-page {
  min-height: 100vh;
  background: var(--bg-secondary);
}

.projects-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 24px;
  height: 56px;
  background: var(--bg-primary);
  border-bottom: 1px solid var(--border-color);
}

.header-left {
  display: flex;
  align-items: center;
  gap: 12px;
}

.header-left h1 {
  font-size: 20px;
  font-weight: 700;
  color: var(--color-primary);
}

.user-badge {
  font-size: 12px;
  padding: 2px 8px;
  background: var(--color-primary-light);
  color: var(--color-primary);
  border-radius: 12px;
}

.logout-btn {
  padding: 6px 16px;
  font-size: 13px;
  color: var(--text-secondary);
  background: var(--bg-tertiary);
  border-radius: var(--radius-sm);
  transition: all 0.2s;
}

.logout-btn:hover {
  background: var(--color-error);
  color: white;
}

.projects-content {
  max-width: 800px;
  margin: 0 auto;
  padding: 32px 24px;
}

.content-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 24px;
}

.content-header h2 {
  font-size: 22px;
  font-weight: 600;
}

.create-btn {
  padding: 8px 20px;
  font-size: 14px;
  font-weight: 500;
  background: var(--color-primary);
  color: white;
  border-radius: var(--radius-sm);
  transition: background 0.2s;
}

.create-btn:hover {
  background: var(--color-primary-hover);
}

.create-form {
  display: flex;
  gap: 8px;
  margin-bottom: 24px;
  padding: 16px;
  background: var(--bg-primary);
  border: 1px solid var(--border-color);
  border-radius: var(--radius-md);
}

.create-form input {
  flex: 1;
  padding: 8px 12px;
  border: 1px solid var(--border-color);
  border-radius: var(--radius-sm);
  font-size: 14px;
}

.create-form input:focus {
  border-color: var(--color-primary);
}

.confirm-btn {
  padding: 8px 16px;
  font-size: 13px;
  font-weight: 500;
  background: var(--color-primary);
  color: white;
  border-radius: var(--radius-sm);
}

.confirm-btn:disabled {
  opacity: 0.5;
}

.cancel-btn {
  padding: 8px 16px;
  font-size: 13px;
  color: var(--text-secondary);
  background: var(--bg-tertiary);
  border-radius: var(--radius-sm);
}

.loading {
  text-align: center;
  padding: 40px;
  color: var(--text-muted);
}

.empty-state {
  text-align: center;
  padding: 60px 20px;
  color: var(--text-muted);
  font-size: 15px;
}

.project-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.project-card {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 16px 20px;
  background: var(--bg-primary);
  border: 1px solid var(--border-color);
  border-radius: var(--radius-md);
  cursor: pointer;
  transition: all 0.2s;
}

.project-card:hover {
  border-color: var(--color-primary);
  box-shadow: var(--shadow-sm);
}

.project-info h3 {
  font-size: 15px;
  font-weight: 500;
  margin-bottom: 4px;
}

.project-time {
  font-size: 12px;
  color: var(--text-muted);
}

.delete-btn {
  padding: 4px 8px;
  font-size: 14px;
  color: var(--text-muted);
  background: transparent;
  border-radius: var(--radius-sm);
  transition: all 0.2s;
}

.delete-btn:hover {
  color: var(--color-error);
  background: #fef2f2;
}
</style>