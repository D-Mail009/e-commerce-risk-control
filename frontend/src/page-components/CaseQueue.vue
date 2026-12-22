<script setup>
import { onMounted, reactive, ref } from 'vue'
import { useRoute } from 'vue-router'
import { listCases } from '../api/cases.js'
import { CASE_STATUS_MAP, events, queueParams, RISK_LEVEL_MAP } from '../workbench.js'
import CaseStatusTag from '../components/CaseStatusTag.vue'
import RiskLevelTag from '../components/RiskLevelTag.vue'

defineProps({ active: String, disabled: Boolean })
const emit = defineEmits(['select'])
const initial = () => ({ quick: '', keyword: '', states: ['pending_review', 'reviewing', 'resolved'],
  range: [], event: '', level: '', source: '' })
const filters = reactive(initial())
const route = useRoute()
if (route.query.view === 'pending') filters.quick = 'pending'
if (typeof route.query.caseId === 'string' && route.query.caseId) {
  filters.quick = 'all'
  filters.keyword = route.query.caseId
}
const data = ref({ list: [], counts: {}, total: 0, page: 1 })
const loading = ref(true)
const failure = ref(false)
const views = { pending: '待审队列', my_reviewing: '我审核中', resolved_auto_reject: '已处置（自动拦截）', all: '全部（含已归档）' }
let version = 0
let lastPage = 1
async function load(page = 1) {
  const id = ++version
  lastPage = page
  failure.value = false
  loading.value = true
  try {
    const result = await listCases(queueParams(filters, page))
    if (version !== id) return
    if (page > 1 && result.list.length === 0) return load(Math.max(1, Math.ceil(result.total / 20)))
    data.value = result
  } catch {
    if (id === version) failure.value = true
  } finally {
    if (id === version) loading.value = false
  }
}
function reset() {
  Object.assign(filters, initial())
  load()
}
onMounted(() => load())
defineExpose({ refresh: () => load(lastPage) })
</script>

<template>
  <section class="queue">
    <div class="line"><h2>案件队列</h2><el-button link type="primary" @click="load(data.page)">刷新</el-button></div>
    <el-radio-group v-model="filters.quick" size="small" @change="load()">
      <el-radio-button v-for="(label,key) in views" :key="key" :value="key">{{ label }}</el-radio-button>
    </el-radio-group>
    <div class="fields">
      <el-input v-model="filters.keyword" placeholder="案件编号 / 用户编号" clearable maxlength="32" @keyup.enter="load()" />
      <el-select v-model="filters.states" placeholder="案件状态" multiple collapse-tags clearable @change="filters.quick = ''">
        <el-option v-for="([name], key) in CASE_STATUS_MAP" :key="key" :value="key" :label="name">
          {{ name }}（{{ data.counts[key] || 0 }}）
        </el-option>
      </el-select>
      <el-select v-model="filters.source" placeholder="案件来源" clearable>
        <el-option label="系统自动拦截" value="system_auto_reject" /><el-option label="系统转人审" value="system_review" />
      </el-select>
      <el-select v-model="filters.level" placeholder="风险等级" clearable>
        <el-option v-for="([name],key) in RISK_LEVEL_MAP" :key="key" :label="name" :value="key" />
      </el-select>
      <el-select v-model="filters.event" placeholder="事件类型" clearable>
        <el-option v-for="(name,key) in events" :key="key" :label="name" :value="key" />
      </el-select>
      <el-date-picker v-model="filters.range" type="daterange" value-format="YYYY-MM-DD" range-separator="至"
        start-placeholder="触发开始日期" end-placeholder="结束日期" />
      <el-button type="primary" @click="load()">查询</el-button><el-button @click="reset">重置</el-button>
    </div>
    <el-skeleton v-if="loading" :rows="6" animated />
    <el-alert v-else-if="failure" type="error" title="案件列表加载失败" :closable="false">
      <el-button link @click="load(lastPage)">重试</el-button>
    </el-alert>
    <el-empty v-else-if="!data.list.length" :image-size="72" description="暂无符合筛选条件的案件">
      <el-button @click="reset">重置筛选</el-button>
    </el-empty>
    <template v-else>
      <button v-for="c in data.list" :key="c.case_no" class="ticket" :aria-pressed="active === c.case_no"
        :disabled="disabled" @click="emit('select', c.case_no)">
        <span class="line"><strong>{{ c.case_no }}</strong><RiskLevelTag :level="c.risk_level" /></span>
        <span class="line">{{ events[c.event_type] }}
          <el-tag effect="plain" size="small">{{ c.source === 'system_review' ? '系统转人审' : '自动拦截' }}</el-tag>
          <el-tag type="info" size="small">{{ c.event_count }} 条</el-tag><CaseStatusTag :status="c.status" />
        </span>
        <span class="line quiet">{{ c.last_event_time }} <span>{{ c.claimed_by_name }}</span></span>
      </button>
      <footer>共 {{ data.total }} 个案件 · 第 {{ data.page }} / {{ Math.ceil(data.total / 20) }} 页
        <el-pagination size="small" :page-size="20" :pager-count="5" layout="prev, pager, next"
          :current-page="data.page" :total="data.total" @current-change="load" />
      </footer>
    </template>
  </section>
</template>

<style scoped>
.queue { padding: 12px; }
.fields, .el-radio-group { display: grid; grid-template-columns: repeat(2,minmax(0,1fr)); gap: 8px; margin: 12px 0; }
.fields .el-input, .fields :deep(.el-date-editor) { grid-column: 1/-1; width: 100%; }
.fields .el-button { margin: 0; }
.el-radio-group :deep(.el-radio-button__inner) { width: 100%; border: 1px solid #dcdfe6; border-radius: 4px; padding: 7px 0; }
.ticket { display: grid; gap: 6px; background: white; padding: 10px; width: 100%; color: inherit; border: 1px solid #e4e7ed;
  border-radius: 8px; margin-bottom: 8px; text-align: left; cursor: pointer; }
.ticket:hover, .ticket[aria-pressed=true] { border-color: #409eff; background: #ecf5ff; }
strong { font: 600 13px Consolas, monospace; overflow-wrap: anywhere; }
footer { text-align: center; font-size: 12px; color: #606266; }
.el-pagination { justify-content: center; }
</style>
