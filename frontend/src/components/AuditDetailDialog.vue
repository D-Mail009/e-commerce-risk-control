<script setup>
const open = defineModel()
defineProps({ auditLog: Object })
</script>
<template>
  <el-dialog v-model="open" title="审计记录" width="560px" append-to-body>
    <el-descriptions v-if="auditLog" :column="1" border>
      <el-descriptions-item label="操作">{{ auditLog.summary }}</el-descriptions-item>
      <el-descriptions-item label="操作人">{{ auditLog.username }}</el-descriptions-item>
      <el-descriptions-item label="时间">{{ auditLog.created_at }}</el-descriptions-item>
      <el-descriptions-item label="原因">{{ auditLog.reason || '—' }}</el-descriptions-item>
      <el-descriptions-item label="请求编号">{{ auditLog.request_id }}</el-descriptions-item>
      <el-descriptions-item label="审计序号">{{ auditLog.chain_seq }}</el-descriptions-item>
    </el-descriptions>
    <template v-if="auditLog && 'before_json' in auditLog">
      <h3>变更前</h3><pre>{{ JSON.stringify(auditLog.before_json, null, 2) }}</pre>
      <h3>变更后</h3><pre>{{ JSON.stringify(auditLog.after_json, null, 2) }}</pre>
    </template>
  </el-dialog>
</template>
<style scoped>pre { white-space: pre-wrap; overflow-wrap: anywhere; }</style>
