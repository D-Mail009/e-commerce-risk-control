<script setup>
import { DECISION_MAP } from '../workbench.js'
defineProps({ decision: { type: String, required: true } })
</script>

<template>
  <el-tag size="small" :type="DECISION_MAP[decision]?.[1] || 'info'">{{ DECISION_MAP[decision]?.[0] || decision }}</el-tag>
</template>
