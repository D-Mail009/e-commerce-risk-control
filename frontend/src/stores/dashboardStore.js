import { defineStore } from 'pinia'

export const useDashboardStore = defineStore('dashboard', {
  state: () => ({ activeTab: 'overview', refreshInterval: 0, lastUpdatedAt: '' }),
  actions: {
    setRefreshInterval(sec) { this.refreshInterval = sec },
    setActiveTab(tab) { this.activeTab = tab },
    markUpdated(time) { this.lastUpdatedAt = time },
  },
})
