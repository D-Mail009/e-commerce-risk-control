import { defineStore } from 'pinia'
import { useDashboardStore } from './dashboardStore.js'
import * as authApi from '../api/auth.js'
import router from '../router/index.js'
import { getDefaultPathByRole } from '../router/permissions.js'

export const useAuthStore = defineStore('auth', {
  state: () => ({ token: localStorage.getItem('risk_token') || '', user: null }),
  getters: {
    role: state => state.user?.role || '',
    isLoggedIn: state => Boolean(state.token),
  },
  actions: {
    async login(username, password) {
      const { token, user } = await authApi.login({ username, password })
      localStorage.setItem('risk_token', token)
      this.token = token
      this.user = user
      await router.replace(getDefaultPathByRole(this.role))
    },
    async fetchMe() {
      try {
        this.user = await authApi.getMe()
      } catch {
        // 首次导航由守卫处理重定向，避免同时发起两次导航。
        this.clearSession()
        if (router.currentRoute.value.name) await router.replace('/login')
      }
    },
    async logout() {
      try {
        await authApi.logout()
      } finally {
        this.clearSession()
        await router.replace('/login')
      }
    },
    clearSession() {
      useDashboardStore().$reset()
      this.token = ''
      this.user = null
      localStorage.removeItem('risk_token')
    },
  },
})
