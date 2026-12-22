<script setup>
import { onMounted, ref } from 'vue'
import { listAccounts, getSystemParams } from '../api/system.js'
import { roleNames } from '../router/permissions.js'
import { events } from '../workbench.js'

const accounts = ref()
const params = ref()
const failed = ref(false)
const loading = ref(true)
async function load(page = 1) {
  loading.value = true
  failed.value = false
  try {
    const result = await Promise.all([listAccounts({ page }), getSystemParams()])
    accounts.value = result[0]
    params.value = result[1]
  } catch {
    failed.value = true
  } finally {
    loading.value = false
  }
}
onMounted(() => load())
</script>
<template>
  <div class="console-page">
    <el-alert title="当前页面仅供系统管理员只读查看，不支持账号启停或参数修改" type="info" show-icon :closable="false" />
    <el-skeleton v-if="loading" :rows="4" animated />
    <el-alert v-else-if="failed" title="配置信息加载失败，请稍后重试" type="error" :closable="false">
      <el-button link @click="load()">重试</el-button>
    </el-alert>
    <template v-else>
      <el-card shadow="never">
        <h2 class="panel-title">预置账号列表</h2>
        <el-table :data="accounts.list" empty-text="暂无预置账号" border stripe>
          <el-table-column prop="username" label="用户名" />
          <el-table-column prop="display_name" label="显示姓名" />
          <el-table-column label="角色"><template #default="{row}">{{ roleNames[row.role] }}</template></el-table-column>
          <el-table-column label="状态"><template #default="{row}">
            <el-tag :type="row.status === 'active' ? 'success' : 'info'">{{ row.status === 'active' ? '启用' : '停用' }}</el-tag>
          </template></el-table-column>
        </el-table>
        <el-pagination v-if="accounts.total > accounts.page_size" :page-size="accounts.page_size" :total="accounts.total"
          :current-page="accounts.page" @current-change="load" />
      </el-card>
      <h2>系统运行参数（只读）</h2>
      <el-row :gutter="16">
        <el-col v-for="[label,value,unit] in [
          ['响应时限',params.response_time_budget_ms / 1000,'秒'],['特征窗口时长',params.feature_windows.join(' / '),''],
          ['合并窗口',params.merge_window_minutes / 60,'小时'],['灰名单默认有效期',params.grey_default_days,'自然日'],
          ['图谱上限',params.graph_node_limit,'节点'],['审计留存',params.audit_retention_days,'自然日']
        ]" :key="label" :span="8">
          <el-card shadow="never">
            <el-statistic v-if="typeof value === 'number'" :title="label" :value="value" :suffix="unit" group-separator="" />
            <div v-else class="el-statistic">
              <div class="el-statistic__head">{{ label }}</div>
              <div class="el-statistic__content">{{ value }}</div>
            </div>
          </el-card>
        </el-col>
        <el-col :span="8"><el-card shadow="never">
          <h2>兜底策略</h2>
          <p>降级放行 · {{ params.fallback_policy.fail_open_events.map(k => events[k]).join('、') }}</p>
          <p>转人审 · {{ params.fallback_policy.fail_closed_events.map(k => events[k]).join('、') }}</p>
        </el-card></el-col>
      </el-row>
    </template>
  </div>
</template>
<style scoped>.el-col { margin-bottom: 16px; } p { margin-top: 8px; }</style>
