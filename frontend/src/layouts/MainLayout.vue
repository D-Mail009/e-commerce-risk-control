<script setup>
import { ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useAuthStore } from '../stores/authStore.js'
import { usePermission } from '../composables/usePermission.js'
import { menus, roleNames } from '../router/permissions.js'

const route = useRoute()
const auth = useAuthStore()
const { canSee } = usePermission()
const isCollapse = ref(false)
const loggingOut = ref(false)

watch(() => route.path, path => {
  if (path === '/workbench' && window.innerWidth >= 1280 && window.innerWidth < 1440) {
    isCollapse.value = true
  }
}, { immediate: true })

async function handleLogout() {
  if (loggingOut.value) return
  loggingOut.value = true
  try {
    await auth.logout()
  } catch {
    // 请求错误由统一拦截器提示，store 已清理本地会话。
  } finally {
    loggingOut.value = false
  }
}
</script>

<template>
  <el-container class="layout" direction="vertical">
    <el-header height="56px">
      <el-icon color="#409EFF" :size="24"><DocumentChecked /></el-icon>
      <h1>电商风险控制系统</h1>
      <el-button link :aria-label="isCollapse ? '展开菜单' : '折叠菜单'" @click="isCollapse = !isCollapse">
        <el-icon :size="20"><Expand v-if="isCollapse" /><Fold v-else /></el-icon>
      </el-button>
      <span class="title">{{ route.meta.title }}</span>
      <el-icon :size="18"><UserFilled /></el-icon>
      <span>{{ auth.user?.display_name }}（{{ auth.user?.username }}）</span>
      <el-tag>{{ roleNames[auth.role] }}</el-tag>
      <el-button link type="primary" :loading="loggingOut" @click="handleLogout">退出登录</el-button>
    </el-header>
    <el-container>
      <el-aside :width="isCollapse ? '64px' : '220px'">
        <el-menu router background-color="#FFFFFF" :collapse="isCollapse"
          :default-active="route.name === 'RuleEdit' ? '/strategy' : route.path">
          <template v-for="item in menus" :key="item.name">
            <el-menu-item v-if="canSee(item.name)" :index="item.path">
              <el-icon><component :is="item.icon" /></el-icon>
              <template #title>{{ item.label }}</template>
            </el-menu-item>
          </template>
        </el-menu>
      </el-aside>
      <el-main><router-view /></el-main>
    </el-container>
  </el-container>
</template>

<style scoped>
.layout { min-height: 100vh; }
.el-header {
  display: flex; align-items: center; gap: 12px; padding: 0 24px;
  background: white; border-bottom: 1px solid #e4e7ed;
}
.title { margin-right: auto; color: #606266; }
.el-aside { background: white; transition: width .3s; overflow-x: hidden; }
.el-menu { border-right: 0; padding-top: 8px; }
.el-main { padding: 16px; background: #f5f7fa; }
</style>
