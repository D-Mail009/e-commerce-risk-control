import { createRouter, createWebHistory } from 'vue-router'
import { useAuthStore } from '../stores/authStore.js'
import { menus, ruleEdit, guard } from './permissions.js'

export { getDefaultPathByRole } from './permissions.js'

const pages = import.meta.glob('../pages/*Page.vue')
const children = [...menus, ruleEdit].map(({ path, name, title, roles }) => ({
  path, name, component: pages[`../pages/${name}Page.vue`],
  meta: { title, requiresAuth: true, roles },
}))

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/login', name: 'Login', component: pages['../pages/LoginPage.vue'], meta: { title: '登录', requiresAuth: false } },
    { path: '/', name: 'Root', component: () => import('../layouts/MainLayout.vue'), meta: { title: '首页', requiresAuth: true }, children },
    { path: '/403', name: 'Forbidden', component: pages['../pages/ForbiddenPage.vue'], meta: { title: '无权限', requiresAuth: true } },
  ],
  scrollBehavior: () => ({ top: 0 }),
})

router.beforeEach(to => guard(to, useAuthStore()))
router.afterEach(to => { document.title = `${to.meta.title || '首页'} - 电商风控平台` })

export default router
