<script setup>
import { CASE_STATUS_MAP } from '../workbench.js'
defineProps({ status: { type: String, required: true } })
</script>

<template>
  <el-tag size="small" :type="CASE_STATUS_MAP[status]?.[1] || 'info'">{{ CASE_STATUS_MAP[status]?.[0] || status }}</el-tag>
</template>
