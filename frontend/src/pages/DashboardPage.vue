<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { useDashboardStore } from '../stores/dashboardStore.js'
import { usePolling } from '../composables/usePolling.js'
import { usePermission } from '../composables/usePermission.js'
import { getOverview, getDegrade } from '../api/dashboard.js'
import { events } from '../workbench.js'
import OverviewPanel from '../page-components/OverviewPanel.vue'
import KpiCard from '../page-components/KpiCard.vue'

const store = useDashboardStore()
const { isReviewer } = usePermission()
const range = ref('today')
const overview = ref()
const degrade = ref()
const filters = ref({})
const query = ref({ page: 1, page_size: 20, sort_order: 'desc' })
const loading = ref(false)
const failed = ref(false)
const business = computed(() => store.activeTab === 'overview')
const current = computed(() => business.value ? overview.value : degrade.value)
const key = computed(() => JSON.stringify([store.activeTab, range.value, query.value]))
const lastTime = ref({})
async function fetchTab() {
  const request = key.value
  loading.value = true
  try {
    const result = business.value ? await getOverview({ time_range: range.value })
      : await getDegrade({ ...query.value, time_range: range.value })
    if (request !== key.value) return
    if (business.value) overview.value = result
    else degrade.value = result
    const stamp = result.generated_at || new Date().toLocaleString('sv-SE', { timeZone: 'Asia/Shanghai' })
    lastTime.value[store.activeTab] = stamp
    store.markUpdated(stamp)
    failed.value = false
  } catch {
    if (request === key.value) failed.value = true
  } finally {
    loading.value = false
  }
}
const { start, triggerNow } = usePolling(fetchTab, {
  intervalMs: computed(() => store.refreshInterval * 1000), enabled: computed(() => store.refreshInterval > 0),
})
watch(() => store.activeTab, start)
watch(range, () => { query.value.page = 1 })
watch(key, () => {
  failed.value = false
  triggerNow()
})
onMounted(() => triggerNow())
function search(reset = false) {
  if (reset) filters.value = {}
  const params = Object.fromEntries(Object.entries(filters.value).filter(([,v]) => v))
  const last = key.value
  query.value = { page: 1, page_size: query.value.page_size, sort_order: reset ? 'desc' : query.value.sort_order, ...params }
  if (last === key.value) triggerNow()
}
function sort({ order }) {
  query.value = { ...query.value, page: 1, sort_order: order === 'ascending' ? 'asc' : 'desc' }
}
</script>

<template>
  <div class="console-page dashboard">
    <header>
      <el-tabs v-model="store.activeTab">
        <el-tab-pane label="业务态势" name="overview" /><el-tab-pane label="降级监控" name="degrade" />
      </el-tabs>
      <el-radio-group v-model="range" size="small">
        <el-radio-button value="today">今日</el-radio-button><el-radio-button value="7d">近 7 天</el-radio-button>
        <el-radio-button value="30d">近 30 天</el-radio-button>
      </el-radio-group>
      <span class="caption">上次刷新 {{ lastTime[store.activeTab] || '—' }}</span>
      <el-select v-model="store.refreshInterval" size="small" style="width:130px">
        <el-option v-for="sec in [0,5,10,30]" :key="sec" :value="sec" :label="sec ? sec + ' 秒自动刷新' : '关闭自动刷新'" />
      </el-select>
      <el-button size="small" type="primary" :loading="loading" icon="Refresh" @click="triggerNow()">手动刷新</el-button>
    </header>
    <el-alert v-if="failed" type="error" :closable="false" title="数据加载失败，请稍后重试">
      <span v-if="current">仍显示上次成功获取的数据。</span>
      <el-button link @click="triggerNow()">重试</el-button>
    </el-alert>
    <el-skeleton v-if="!current && !failed" :rows="4" animated />
    <OverviewPanel v-if="business && overview" :data="overview" />
    <template v-else-if="!business && degrade">
      <KpiCard title="降级放行次数" :value="degrade.degrade_pass_count" color="#e6a23c"
        caption="仅统计真实事件流，不含仿真页" style="width:320px" />
      <el-card shadow="never">
        <h2 class="panel-title">异常与兜底明细</h2>
        <div class="filter-row">
          <el-input v-model="filters.event_no" clearable maxlength="32" placeholder="精确输入事件编号" @keyup.enter="search()" />
          <el-select v-model="filters.event_type" placeholder="事件类型" clearable>
            <el-option v-for="(name,k) in events" :key="k" :label="name" :value="k" />
          </el-select>
          <el-select v-model="filters.fault_type" placeholder="异常原因" clearable>
            <el-option label="超时" value="timeout" /><el-option label="异常" value="exception" />
          </el-select>
          <el-select v-model="filters.fallback_action" placeholder="兜底动作" clearable>
            <el-option label="降级放行" value="fail_open" /><el-option label="转人审" value="fail_closed" />
          </el-select>
          <el-button type="primary" @click="search()">查询</el-button><el-button @click="search(true)">重置</el-button>
        </div>
        <el-table :data="degrade.list" stripe border empty-text="当前时间范围内暂无数据" @sort-change="sort"
          :default-sort="{prop:'event_time',order:query.sort_order === 'asc' ? 'ascending' : 'descending'}">
          <el-table-column label="事件编号" prop="event_no" min-width="180" />
          <el-table-column label="发生时间" prop="event_time" width="185" sortable="custom" :sort-orders="['descending','ascending']" />
          <el-table-column label="事件类型" width="120"><template #default="{row}">{{ events[row.event_type] }}</template></el-table-column>
          <el-table-column label="异常原因" width="100"><template #default="{row}">
            <el-tag type="danger">{{ row.fault_type === 'timeout' ? '超时' : '异常' }}</el-tag>
          </template></el-table-column>
          <el-table-column label="兜底动作" width="112"><template #default="{row}">
            <el-tag type="warning">{{ row.degraded ? '降级放行' : '转人审' }}</el-tag>
          </template></el-table-column>
          <el-table-column label="关联案件" min-width="208"><template #default="{row}">
            <el-button v-if="row.case_no && isReviewer" link type="primary"
              @click="$router.push({path:'/workbench',query:{caseId:row.case_no}})">{{ row.case_no }}</el-button>
            <span v-else>{{ row.case_no || '—' }}</span>
          </template></el-table-column>
        </el-table>
        <el-pagination v-model:current-page="query.page" v-model:page-size="query.page_size"
          :page-sizes="[10,20,50,100]" :total="degrade.total" layout="total, sizes, prev, pager, next, jumper" />
      </el-card>
    </template>
  </div>
</template>
<style scoped>
header { display: flex; align-items: center; gap: 16px; background: white; height: 48px; padding: 0 16px; border-radius: 8px; }
header .el-tabs { margin-right: auto; }
header :deep(.el-tabs__header) { margin: 0; }
header :deep(.el-tabs__nav-wrap::after) { display: none; }
</style>
