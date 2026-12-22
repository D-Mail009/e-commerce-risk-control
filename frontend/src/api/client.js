import axios from 'axios'
import { ElMessage } from 'element-plus'
import { useAuthStore } from '../stores/authStore.js'
import router from '../router/index.js'

export class ApiError extends Error {
  constructor(code, message, data, requestId) {
    super(message)
    this.name = 'ApiError'
    this.code = code
    this.data = data
    this.requestId = requestId
  }
}

export const http = axios.create({ baseURL: '/api', timeout: 10000 })

http.interceptors.request.use(config => {
  const token = useAuthStore().token
  if (token && config.url !== '/auth/login') config.headers.Authorization = 'Bearer ' + token
  return config
})

function rejectResponse(response) {
  const body = response?.data
  const error = new ApiError(
    body?.code, body?.message || '服务异常，请稍后重试', body?.data,
    response?.headers?.['x-request-id'] || body?.request_id,
  )
  const auth = useAuthStore()
  const current = router.currentRoute.value
  if (response?.status === 401) {
    auth.clearSession()
    if (current.name && current.name !== 'Login') router.replace('/login')
  } else if (response?.status === 403) {
    router.replace('/403')
  }
  ElMessage.error(error.message)
  throw error
}

async function unpack(response) {
  if (response?.data instanceof Blob) {
    if (response.status === 200 && response.data.type.startsWith('text/csv')) return response.data
    try {
      response.data = JSON.parse(await response.data.text())
    } catch {
      return rejectResponse(response)
    }
  }
  if (response?.status === 200 && response.data?.code === 0) return response.data.data
  return rejectResponse(response)
}

http.interceptors.response.use(unpack, err => unpack(err.response))
