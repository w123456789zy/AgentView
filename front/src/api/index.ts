import axios from 'axios'

const api = axios.create({
  baseURL: '/',
  withCredentials: true,
})

// Request interceptor - attach token
api.interceptors.request.use((config) => {
  const token = localStorage.getItem('agentview_token')
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

// Response interceptor - handle auth errors
api.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error.response?.status === 401) {
      localStorage.removeItem('agentview_token')
      window.location.href = '/login'
    }
    return Promise.reject(error)
  }
)

// Auth API
export const authAPI = {
  register: (username: string, password: string) =>
    api.post('/auth/register', { username, password }),
  login: (username: string, password: string) =>
    api.post('/auth/login', { username, password }),
}

// Projects API
export const projectsAPI = {
  list: () => api.get('/projects'),
  create: (name: string) => api.post('/projects', { name }),
  delete: (id: number) => api.delete(`/projects/${id}`),
  open: (id: number) => api.post(`/projects/${id}/open`),
  download: (id: number) =>
    api.get(`/projects/${id}/download`, { responseType: 'blob' }),
}

// Files API
export const filesAPI = {
  getTree: (projectId: number) =>
    api.get('/files/tree', { params: { project_id: projectId } }),
  read: (projectId: number, path: string) =>
    api.get('/files/read', { params: { project_id: projectId, path } }),
  write: (projectId: number, path: string, content: string) =>
    api.post('/files/write', { project_id: projectId, path, content }),
  edit: (projectId: number, path: string, oldString: string, newString: string) =>
    api.post('/files/edit', { project_id: projectId, path, old_string: oldString, new_string: newString }),
  upload: (projectId: number, folder: string, file: File) => {
    const formData = new FormData()
    formData.append('project_id', String(projectId))
    formData.append('folder', folder)
    formData.append('file', file)
    return api.post('/files/upload', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },
  mkdir: (projectId: number, path: string) =>
    api.post('/files/mkdir', null, { params: { project_id: projectId, path } }),
}

// Chat API
export const chatAPI = {
  getHistory: (projectId: number) =>
    api.get('/chat/history', { params: { project_id: projectId } }),
  reset: (projectId: number) =>
    api.post('/chat/reset', { project_id: projectId }),
  stop: (projectId: number) =>
    api.post('/chat/stop', { project_id: projectId }),
  moveToBackground: (projectId: number, toolCallId: string, sessionId?: string | null) =>
    api.post(`/chat/tool/${toolCallId}/background`, { project_id: projectId, session_id: sessionId }),
}

// Dev/Preview API
export const devAPI = {
  getStatus: (projectId: number) =>
    api.get('/dev/status', { params: { project_id: projectId } }),
}

export default api