<script setup>
import { reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { Lock, User } from '@element-plus/icons-vue'
import { useAuthStore } from '../stores/authStore.js'

const auth = useAuthStore()
const formRef = ref()
const passwordInput = ref()
const form = reactive({ username: '', password: '' })
const submitting = ref(false)
const errorMsg = ref('')
const rules = {
  username: [{ required: true, whitespace: true, message: '请输入用户名', trigger: 'blur' }],
  password: [{ required: true, message: '请输入密码', trigger: 'blur' }],
}

async function handleSubmit() {
  if (submitting.value) return
  submitting.value = true
  errorMsg.value = ''
  try {
    if (!await formRef.value.validate().catch(() => false)) return
    await auth.login(form.username.trim(), form.password)
    ElMessage.success('登录成功')
  } catch (error) {
    errorMsg.value = ({
      30103: '该账号已被停用，请联系系统管理员',
      30104: '用户名或密码错误',
      10001: error.message,
    })[error.code] || '服务异常，请稍后重试'
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <main class="center-page login">
    <el-card class="login-card" shadow="always">
      <header>
        <el-icon class="mark" :size="26"><DocumentChecked /></el-icon>
        <h1>电商风险控制系统</h1>
        <p>内部风控平台</p>
      </header>
      <el-form ref="formRef" :model="form" :rules="rules" label-position="top" @submit.prevent="handleSubmit">
        <el-form-item prop="username">
          <el-input v-model="form.username" name="username" aria-label="用户名" placeholder="请输入用户名"
            :prefix-icon="User" size="large" autocomplete="username" maxlength="64"
            @keydown.enter.prevent="passwordInput.focus()" />
        </el-form-item>
        <el-form-item prop="password">
          <el-input ref="passwordInput" v-model="form.password" name="password" aria-label="密码"
            placeholder="请输入密码" type="password" show-password :prefix-icon="Lock" size="large"
            autocomplete="current-password" maxlength="128" />
        </el-form-item>
        <el-alert v-if="errorMsg" :title="errorMsg" type="error" :closable="false" show-icon />
        <el-button type="primary" size="large" native-type="submit" :disabled="submitting"
          :loading="submitting">登录</el-button>
      </el-form>
      <footer>仅限内部授权人员使用</footer>
    </el-card>
  </main>
</template>

<style scoped>
.login {
  background-color: #f5f7fa;
  background-image: linear-gradient(#e4e7ed88 1px, transparent 1px),
    linear-gradient(90deg, #e4e7ed88 1px, transparent 1px);
  background-size: 32px 32px;
}
.login-card { width: 400px; --el-card-padding: 32px; }
header, footer { text-align: center; }
header { margin-bottom: 24px; }
.mark {
  color: var(--el-color-primary);
  background: var(--el-color-primary-light-9);
  width: 48px; height: 48px; border-radius: 12px;
  margin-bottom: 12px;
}
header p { margin-top: 4px; color: var(--el-text-color-regular); }
.el-form-item { margin-bottom: 24px; }
.el-alert { margin-bottom: 16px; }
.el-button { width: 100%; }
footer { margin-top: 16px; font-size: 12px; line-height: 18px; color: var(--el-text-color-secondary); }
</style>
