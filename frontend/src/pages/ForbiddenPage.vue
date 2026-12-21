<script setup>
import { useRouter } from 'vue-router'
import { useAuthStore } from '../stores/authStore.js'
import { getDefaultPathByRole } from '../router/permissions.js'

const auth = useAuthStore()
const router = useRouter()
function handleGoHome() {
  router.replace(getDefaultPathByRole(auth.role))
}
</script>

<template>
  <main class="center-page">
    <el-result icon="warning" title="暂无访问权限" sub-title="您当前角色无权访问该页面，请联系系统管理员">
      <template #extra>
        <el-button type="primary" @click="handleGoHome">返回首页</el-button>
      </template>
    </el-result>
  </main>
</template>
