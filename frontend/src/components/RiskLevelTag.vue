<script setup>
import { RISK_LEVEL_MAP } from '../workbench.js'
defineProps({ level: { type: String, required: true } })
</script>

<template>
  <el-tag size="small" :type="RISK_LEVEL_MAP[level]?.[1] || 'info'">{{ RISK_LEVEL_MAP[level]?.[0] || level }}</el-tag>
</template>
