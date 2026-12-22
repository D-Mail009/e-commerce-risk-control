<script setup>
import { onMounted, ref } from 'vue'
import { listAuditLogs, getAuditLog, verifyChain } from '../api/audit.js'
import { usePage } from '../composables/usePage.js'
import AuditDetailDialog from '../components/AuditDetailDialog.vue'
import ResultPage from '../components/ResultPage.vue'

const types = { reopen: '重开', reverse: '改判', biz_recover: '业务恢复', blacklist_remove: '黑名单移出',
  archive: '归档', rule_change: '规则变更', threshold_change: '阈值调整', manual_dispose: '人工处置', list_import: '名单导入' }
const { loading, data, failed, load, search } = usePage(listAuditLogs)
const filters = ref({})
const detail = ref()
const visible = ref(false)
const verifying = ref(false)
const result = ref()
function submit() {
  const { range, ...rest } = filters.value
  search({ ...rest, start_time: range?.[0], end_time: range?.[1] })
}
function reset() {
  filters.value = {}
  submit()
}
async function verify() {
  verifying.value = true
  result.value = null
  try { result.value = await verifyChain() }
  catch { /* 统一错误提示 */ }
  finally { verifying.value = false }
}
async function show(row) {
  try {
    detail.value = await getAuditLog(row.audit_id)
    visible.value = true
  } catch { /* 统一错误提示 */ }
}
onMounted(submit)
</script>
<template>
  <div class="console-page">
    <el-alert title="审计日志保留 1095 自然日，不可新增、编辑或删除" type="info" show-icon :closable="false" />
    <el-card shadow="never">
      <h2 class="panel-title">审计日志中心
        <el-button type="primary" plain :loading="verifying" @click="verify">校验哈希链</el-button>
      </h2>
      <el-alert v-if="result" :type="result.valid ? 'success' : 'error'" :closable="false" show-icon
        :title="result.message + ' · 已核验 ' + result.checked_count + ' 条' +
          (result.valid ? '' : ' · 首个异常序号 ' + result.first_bad_seq)" />
      <div class="filter-row">
        <el-select v-model="filters.action_type" placeholder="操作类型" clearable>
          <el-option v-for="(name,k) in types" :key="k" :label="name" :value="k" />
        </el-select>
        <el-input v-model="filters.operator" placeholder="操作人" maxlength="64" clearable @keyup.enter="submit" />
        <el-input v-model="filters.object_id" placeholder="对象编号" maxlength="64" clearable @keyup.enter="submit" />
        <el-date-picker v-model="filters.range" type="datetimerange" value-format="YYYY-MM-DD HH:mm:ss"
          :default-time="[new Date(2000,0,1),new Date(2000,0,1,23,59,59)]" start-placeholder="开始时间" end-placeholder="结束时间" />
        <el-button type="primary" @click="submit">查询</el-button><el-button @click="reset">重置</el-button>
      </div>
      <ResultPage :data="data" :failed="failed" :loading="loading" error="审计记录加载失败，请稍后重试"
        empty="暂无符合条件的审计记录" @page="load" @reset="reset">
        <el-table :data="data.list" stripe border>
          <el-table-column prop="audit_id" label="审计编号" width="96" />
          <el-table-column prop="created_at" label="操作时间" width="176" />
          <el-table-column prop="username" label="操作人" width="136" />
          <el-table-column label="操作类型" width="116"><template #default="{row}">{{ types[row.action_type] }}</template></el-table-column>
          <el-table-column prop="object_id" label="操作对象" show-overflow-tooltip min-width="140" />
          <el-table-column prop="summary" label="变更摘要" min-width="140" />
          <el-table-column label="操作" width="100"><template #default="{row}">
            <el-button link type="primary" @click="show(row)">查看详情</el-button>
          </template></el-table-column>
        </el-table>
      </ResultPage>
    </el-card>
    <AuditDetailDialog v-model="visible" :audit-log="detail" />
  </div>
</template>
<style scoped>.el-card .el-alert { margin-bottom: 16px; } .filter-row .el-input { width: 136px; }</style>
