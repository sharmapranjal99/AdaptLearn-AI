import axios from 'axios'

const TOKEN_KEY = 'adaptlearn_token'

export const tokenStore = {
  get: () => { try { return localStorage.getItem(TOKEN_KEY) } catch { return null } },
  set: (t) => { try { localStorage.setItem(TOKEN_KEY, t) } catch { /* storage unavailable */ } },
  clear: () => { try { localStorage.removeItem(TOKEN_KEY) } catch { /* storage unavailable */ } },
}

// Local dev: '/api' goes through the Vite proxy. Production (e.g. Vercel + Render): set VITE_API_URL at build
// time to the backend origin, e.g. https://your-backend.onrender.com
const API_ORIGIN = (import.meta.env.VITE_API_URL || '').replace(/\/+$/, '')
export const api = axios.create({ baseURL: `${API_ORIGIN}/api`, timeout: 180000 })

api.interceptors.request.use((config) => {
  const t = tokenStore.get()
  if (t) config.headers.Authorization = `Bearer ${t}`
  return config
})

api.interceptors.response.use(
  (r) => r,
  (error) => {
    if (error.response?.status === 401 && !error.config?.url?.includes('/auth/')) {
      tokenStore.clear()
      if (!window.location.pathname.startsWith('/login')) window.location.assign('/login?expired=1')
    }
    return Promise.reject(error)
  },
)

/** Turns any API error into a human-readable message (backend uses {error:{code,message,details}}). */
export function errorMessage(err) {
  const data = err?.response?.data
  if (data?.error) {
    const fieldErrors = data.error.details?.errors
    if (fieldErrors?.length) return fieldErrors.map((e) => `${e.field ? e.field + ': ' : ''}${e.message}`).join('; ')
    return data.error.message
  }
  if (data?.detail) return typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail)
  if (err?.code === 'ECONNABORTED') return 'The request timed out. The AI may be busy - please try again.'
  if (!err?.response) {
    // The browser reports CORS rejections and unreachable hosts identically (no response).
    return API_ORIGIN
      ? `Cannot reach the server at ${API_ORIGIN}. If it was idle it may be waking up (wait ~1 minute and retry); ` +
        'otherwise the backend is not allowing this website (check CORS_ORIGINS on the server).'
      : 'Cannot reach the server. Is the backend running on port 8000?'
  }
  // A 5xx without the backend's JSON error body did not come from the API itself: a dev proxy or
  // gateway could not reach it (backend stopped, crashed on startup, or wrong port).
  const status = err.response.status
  if (status >= 500) {
    return `The backend API is not responding (HTTP ${status}). Make sure it is running: ` +
      'in the backend folder run ".\\.venv\\Scripts\\Activate.ps1; uvicorn app.main:app --reload --port 8000".'
  }
  return err.message || 'Something went wrong'
}

export const isAiUnavailable = (err) => err?.response?.data?.error?.code === 'ai_unavailable'

// Thin endpoint helpers -----------------------------------------------------
const get = (url, params) => api.get(url, { params }).then((r) => r.data)
const post = (url, body) => api.post(url, body).then((r) => r.data)
const put = (url, body) => api.put(url, body).then((r) => r.data)
const del = (url) => api.delete(url).then((r) => r.data)

export const Auth = {
  login: (b) => post('/auth/login', b),
  register: (b) => post('/auth/register', b),
  me: () => get('/auth/me'),
}
export const Subjects = {
  list: (scope = 'all') => get('/subjects', { scope }),
  get: (id) => get(`/subjects/${id}`),
  create: (b) => post('/subjects', b),
  update: (id, b) => put(`/subjects/${id}`, b),
  archive: (id) => del(`/subjects/${id}`),
  generateDescription: (b) => post('/subjects/generate-description', b),
  enroll: (id) => post(`/subjects/${id}/enroll`),
  unenroll: (id) => post(`/subjects/${id}/unenroll`),
  roster: (id) => get(`/subjects/${id}/students`),
  enrollStudent: (id, email) => post(`/subjects/${id}/students`, { email }),
  removeStudent: (id, studentId) => del(`/subjects/${id}/students/${studentId}`),
}
export const Students = {
  profile: (subject_id) => get('/students/profile', subject_id ? { subject_id } : undefined),
  updateProfile: (b) => put('/students/profile', b),
  dashboard: () => get('/students/dashboard'),
  progress: (subject_id) => get('/students/progress', subject_id ? { subject_id } : undefined),
  progressReport: (b) => post('/students/progress-report', b),
  progressReportPeriods: (subject_id) => get('/students/progress-report/periods', subject_id ? { subject_id } : undefined),
}
export const Assessments = {
  generate: (b) => post('/assessments/generate', b),
  submit: (b) => post('/assessments/submit', b),
  history: (student_id) => get('/assessments/history', student_id ? { student_id } : undefined),
  get: (id) => get(`/assessments/${id}`),
}
export const Curriculum = {
  generate: (b) => post('/curriculum/generate', b),
  current: (subject_id, student_id) => get('/curriculum/current', { subject_id, ...(student_id ? { student_id } : {}) }),
  update: (b) => put('/curriculum/update', b),
}
export const Assignments = {
  generate: (b) => post('/assignments/generate', b),
  list: (subject_id) => get('/assignments', subject_id ? { subject_id } : undefined),
  get: (id) => get(`/assignments/${id}`),
  submit: (b) => post('/assignments/submit', b),
  review: (id, b) => put(`/assignments/${id}/review`, b),
  submissions: (id) => get(`/assignments/${id}/submissions`),
}
export const AI = {
  explain: (b) => post('/ai/explain', b),
  ask: (b) => post('/ai/ask', b),
  profileAnalysis: (b) => post('/ai/profile-analysis', b),
}
export const Documents = {
  list: (subject_id) => get('/documents', subject_id ? { subject_id } : undefined),
  upload: (form) => api.post('/documents/upload', form).then((r) => r.data),
  remove: (id) => del(`/documents/${id}`),
}
export const RL = {
  recommend: (b) => post('/rl/recommend', b),
  feedback: (b) => post('/rl/feedback', b),
  history: (student_id) => get('/rl/history', student_id ? { student_id } : undefined),
  stats: () => get('/rl/policy-stats'),
  actions: () => get('/rl/actions'),
}
export const Activities = {
  list: () => get('/activities'),
  get: (id) => get(`/activities/${id}`),
  content: (id) => post(`/activities/${id}/content`),
  baseline: (id) => post(`/activities/${id}/baseline`),
  submitBaseline: (id, answers) => post(`/activities/${id}/baseline/submit`, { answers }),
  skipBaseline: (id) => post(`/activities/${id}/baseline/skip`),
}
export const Conversation = {
  start: (b) => post('/conversational/sessions', b),
  list: (params) => get('/conversational/sessions', params),
  get: (id) => get(`/conversational/sessions/${id}`),
  reply: (id, b) => post(`/conversational/sessions/${id}/reply`, b),
  finish: (id, abandon = false) => api.post(`/conversational/sessions/${id}/finish`, null, { params: { abandon } }).then((r) => r.data),
}
export const Academic = {
  list: (params) => get('/academic-records', params),
  create: (b) => post('/academic-records', b),
  remove: (id) => del(`/academic-records/${id}`),
}
export const Teacher = {
  dashboard: () => get('/teacher/dashboard'),
  students: (subject_id) => get('/teacher/students', subject_id ? { subject_id } : undefined),
  student: (id) => get(`/teacher/students/${id}`),
  feedback: (b) => post('/teacher/feedback', b),
  approveRoadmap: (studentId, b) => put(`/teacher/roadmap/${studentId}/approve`, b),
  insights: (subject_id) => get('/teacher/insights', subject_id ? { subject_id } : undefined),
}
export const Feedback = { list: () => get('/feedback') }
export const Admin = {
  dashboard: () => get('/admin/dashboard'),
  users: (params) => get('/admin/users', params),
  updateUser: (id, b) => put(`/admin/users/${id}`, b),
  aiUsage: () => get('/admin/ai-usage'),
  activity: () => get('/admin/activity'),
}
export const Notifications = {
  list: () => get('/notifications'),
  read: (id) => post(`/notifications/${id}/read`),
  readAll: () => post('/notifications/read-all'),
}
