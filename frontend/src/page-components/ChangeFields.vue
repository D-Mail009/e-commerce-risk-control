<script setup>
import { methods } from '../policy.js'
const reason = defineModel('reason')
const method = defineModel('method')
</script>
<template>
  <el-form-item label="变更原因" required>
    <el-input v-model="reason" type="textarea" :rows="3" maxlength="200" placeholder="请填写 5–200 字的变更原因" show-word-limit />
  </el-form-item>
  <el-form-item label="验证方式" required>
    <el-radio-group v-model="method">
      <el-radio v-for="(label,key) in methods" :key="key" :value="key">{{ label }}</el-radio>
    </el-radio-group>
  </el-form-item>
</template>
