<script setup>
const open = defineModel()
defineProps({ auditLog: Object })
</script>
<template>
  <el-dialog v-model="open" title="审计记录" width="680px" append-to-body>
    <el-descriptions v-if="auditLog" :column="2" border size="small">
      <el-descriptions-item label="审计编号">{{ auditLog.audit_id }}</el-descriptions-item>
      <el-descriptions-item label="操作对象">{{ auditLog.object_type }} · {{ auditLog.object_id }}</el-descriptions-item>
      <el-descriptions-item label="操作">{{ auditLog.summary }}</el-descriptions-item>
      <el-descriptions-item label="操作人">{{ auditLog.username }}</el-descriptions-item>
      <el-descriptions-item label="时间">{{ auditLog.created_at }}</el-descriptions-item>
      <el-descriptions-item label="原因">{{ auditLog.reason || '—' }}</el-descriptions-item>
      <el-descriptions-item label="请求编号" :span="2">{{ auditLog.request_id }}</el-descriptions-item>
      <el-descriptions-item label="审计序号">{{ auditLog.chain_seq }}</el-descriptions-item>
      <el-descriptions-item label="操作类型">{{ auditLog.action_type }}</el-descriptions-item>
      <el-descriptions-item v-if="auditLog.prev_hash" label="前序摘要" :span="2">{{ auditLog.prev_hash }}</el-descriptions-item>
      <el-descriptions-item v-if="auditLog.record_hash" label="本条摘要" :span="2">{{ auditLog.record_hash }}</el-descriptions-item>
    </el-descriptions>
    <div v-if="auditLog && 'before_json' in auditLog" class="compare">
      <div v-for="(name,key) in {before_json:'变更前内容',after_json:'变更后内容'}" :key="key">
        <h3>{{ name }}</h3><pre>{{ JSON.stringify(auditLog[key], null, 2) }}</pre>
      </div>
    </div>
  </el-dialog>
</template>
<style scoped>
.compare { display: grid; grid-template-columns: repeat(2,minmax(0,1fr)); gap: 12px; }
pre { white-space: pre-wrap; overflow-wrap: anywhere; background: #f5f7fa; padding: 12px; max-height: 40vh; overflow: auto; }
.el-descriptions { word-break: break-all; }
</style>
