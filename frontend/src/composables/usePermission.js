import { computed } from 'vue'
import { useAuthStore } from '../stores/authStore.js'
import { menus } from '../router/permissions.js'

export function usePermission() {
  const auth = useAuthStore()
  const hasRole = target => Array.isArray(target) ? target.includes(auth.role) : target === auth.role
  const canSee = menuKey => hasRole(menus.find(menu => menu.name === menuKey)?.roles ?? [])
  return {
    hasRole, canSee,
    isReviewer: computed(() => hasRole('reviewer')),
    isStrategist: computed(() => hasRole('strategist')),
    isAdmin: computed(() => hasRole('admin')),
  }
}
