<script setup>
import { onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { events } from '../workbench.js'
import { blankChange, validChange } from '../policy.js'
import { listRules, getThresholds, updateThresholds, toggleRule } from '../api/rules.js'
import { usePage } from '../composables/usePage.js'
import ChangeFields from '../page-components/ChangeFields.vue'
import ResultPage from '../components/ResultPage.vue'
import VersionConflict from '../page-components/VersionConflict.vue'
import ListLibrary from '../page-components/ListLibrary.vue'

const tab = ref('rules')
const filters = ref({})
const limits = ref()
const limitsError = ref(false)
const conflict = ref()
const modal = ref(false)
const target = ref()
const saving = ref(false)
const change = ref(blankChange())
const { data, loading, failed, search, load, refresh } = usePage(listRules)
async function fetchLimits() {
  limitsError.value = false
  try { limits.value = await getThresholds() }
  catch { limitsError.value = true }
}
onMounted(() => {
  fetchLimits()
  search()
})
function reset() {
  filters.value = {}
  search()
}
function edit(rule = null) {
  target.value = rule
  change.value = rule ? blankChange() : { ...limits.value, ...blankChange() }
  modal.value = true
  return false
}
async function reload() {
  modal.value = false
  await fetchLimits()
  if (!limitsError.value) edit()
}
async function submit() {
  if (saving.value) return
  const row = target.value
  const { review_threshold, reject_threshold, change_reason, verify_method, version } = change.value
  if (!row && !(Number.isInteger(review_threshold) && Number.isInteger(reject_threshold) &&
    review_threshold > 0 && review_threshold < reject_threshold && reject_threshold < 100)) {
    return ElMessage.warning('阈值须满足 0 < 人审阈值 < 拦截阈值 < 100')
  }
  if (!validChange(change.value)) return ElMessage.warning('请填写至少 5 字的变更原因并选择验证方式')
  saving.value = true
  try {
    if (row) {
      await toggleRule(row.rule_id, { enabled: !row.enabled, change_reason, verify_method })
      await refresh()
    } else {
      limits.value = await updateThresholds({ review_threshold, reject_threshold, version, change_reason, verify_method })
    }
    ElMessage.success('变更已生效')
    modal.value = false
  } catch (e) {
    if (e.code === 40006) conflict.value = e.data
  } finally {
    saving.value = false
  }
}
</script>
<template>
  <div class="console-page">
    <el-card shadow="never">
      <el-tabs v-model="tab">
        <el-tab-pane name="rules" label="规则集">
          <el-alert v-if="limitsError" type="error" title="阈值加载失败" :closable="false"><el-button link @click="fetchLimits">重试</el-button></el-alert>
          <div v-else-if="limits" class="thresholds">
            <h2>全局判定阈值</h2>
            <el-statistic title="人审阈值" :value="limits.review_threshold" :value-style="{color:'#e6a23c'}" />
            <el-statistic title="拦截阈值" :value="limits.reject_threshold" :value-style="{color:'#f56c6c'}" />
            <span class="caption">V{{ limits.version }} · {{ limits.updated_at }}</span>
            <el-button type="primary" plain @click="edit()">编辑阈值</el-button>
          </div>
          <div class="filter-row">
            <el-input v-model="filters.keyword" maxlength="64" placeholder="规则编码 / 名称" clearable @keyup.enter="search(filters)" />
            <el-select v-model="filters.event_type" placeholder="适用事件" clearable>
              <el-option v-for="(name,key) in {all:'通用规则',...events}" :key="key" :label="name" :value="key" />
            </el-select>
            <el-select v-model="filters.enabled" placeholder="启停状态" clearable>
              <el-option label="启用" :value="1" /><el-option label="停用" :value="0" />
            </el-select>
            <el-button type="primary" @click="search(filters)">查询</el-button>
            <el-button @click="reset">重置</el-button>
            <el-button class="push" type="primary" @click="$router.push('/strategy/rule/edit')">新增规则</el-button>
          </div>
          <ResultPage :data="data" :loading="loading" :failed="failed" @page="load" @reset="reset">
            <el-table :data="data.list" stripe border>
              <el-table-column prop="rule_code" label="规则编码" min-width="142" />
              <el-table-column prop="rule_name" label="规则名称" min-width="164" />
              <el-table-column label="适用事件" width="116"><template #default="{row}">{{ events[row.event_type] || '全部事件' }}</template></el-table-column>
              <el-table-column prop="score" label="分值" width="72" />
              <el-table-column prop="version" label="版本" width="72" />
              <el-table-column prop="updated_at" label="更新时间" width="180" />
              <el-table-column label="启停" width="86"><template #default="{row}">
                <el-switch :model-value="row.enabled" :before-change="() => edit(row)" />
              </template></el-table-column>
              <el-table-column label="操作" width="80"><template #default="{row}">
                <el-button link type="primary" @click="$router.push('/strategy/rule/edit/' + row.rule_code)">编辑</el-button>
              </template></el-table-column>
            </el-table>
          </ResultPage>
        </el-tab-pane>
        <el-tab-pane name="lists" label="多维名单库" lazy><ListLibrary /></el-tab-pane>
      </el-tabs>
    </el-card>
    <el-dialog v-model="modal" :title="target ? (target.enabled ? '停用规则' : '启用规则') : '编辑阈值'" width="520px" destroy-on-close>
      <el-form label-position="top">
        <h3 v-if="target">{{ target.rule_code }} · {{ target.rule_name }}</h3>
        <div v-else class="filter-row">
          <el-form-item label="人审阈值"><el-input-number v-model="change.review_threshold" :min="1" :max="98" :precision="0" /></el-form-item>
          <el-form-item label="拦截阈值"><el-input-number v-model="change.reject_threshold" :min="2" :max="99" :precision="0" /></el-form-item>
        </div>
        <ChangeFields v-model:reason="change.change_reason" v-model:method="change.verify_method" />
      </el-form>
      <template #footer><el-button @click="modal = false">取消</el-button><el-button type="primary" :loading="saving" @click="submit">确认变更</el-button></template>
    </el-dialog>
    <VersionConflict v-model="conflict" target="阈值" @reload="reload" />
  </div>
</template>
<style scoped>
.thresholds { display: flex; align-items: center; gap: 36px; padding: 16px 24px; margin-bottom: 20px;
  background: #f5f7fa; border-radius: 8px; }
.thresholds .el-button { margin-left: auto; }
</style>
