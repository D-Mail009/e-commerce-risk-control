<script setup>
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import { usePermission } from '../composables/usePermission.js'
import { events, RISK_LEVEL_MAP } from '../workbench.js'
import KpiCard from './KpiCard.vue'
import DecisionTag from '../components/DecisionTag.vue'
import ChartCard from '../components/ChartCard.vue'

const props = defineProps({ data: { type: Object, required: true } })
const router = useRouter()
const { isReviewer } = usePermission()
const m = computed(() => props.data.metrics)
const note = '按当前已拦截事件的订单/支付/退款金额及券面额实时估算，不含待审，非实际资金损失减少'
const trend = computed(() => {
  const series = props.data.trend.buckets
  return {
    tooltip: { trigger: 'axis', renderMode: 'richText' }, legend: { bottom: 0 },
    grid: { left: 48, top: 40, right: 56, bottom: 58, containLabel: true },
    xAxis: { type: 'category', data: series.map(r => r.label) },
    yAxis: [{ type: 'value', name: '事件量（条）', minInterval: 1 }, { type: 'value', name: '拦截率（%）', min: 0, max: 100 }],
    series: [
      { type: 'bar', name: '事件量', data: series.map(r => r.event_count), color: '#409eff', barMaxWidth: 32 },
      { type: 'line', name: '拦截率', data: series.map(r => r.intercept_rate), color: '#f56c6c', yAxisIndex: 1, smooth: true },
    ],
  }
})
const ring = computed(() => ({
  title: { text: String(m.value.event_count), subtext: '事件总数', top: '36%', left: 'center', textAlign: 'center' },
  legend: { bottom: 0 }, tooltip: { trigger: 'item', formatter: '{b}　{c} 条（{d}%）', renderMode: 'richText' },
  series: [{ type: 'pie', radius: ['52%','74%'], center: ['50%','45%'], label: { show: false },
    data: ['low','medium','high'].map((key,i) => ({ name: RISK_LEVEL_MAP[key][0],
      value: props.data.risk_level_distribution[key], itemStyle: { color: ['#67c23a','#e6a23c','#f56c6c'][i] } })) }],
}))
const ranking = computed(() => {
  const rows = props.data.rule_top10
  return {
    grid: { left: 16, right: 122, top: 4, bottom: 0, containLabel: true },
    xAxis: { type: 'value', minInterval: 1 },
    yAxis: { type: 'category', inverse: true, data: rows.map(r => r.rule_code), axisLabel: { width: 110, overflow: 'truncate' } },
    tooltip: { renderMode: 'richText', formatter: p => rows[p.dataIndex].rule_name + ' · ' + p.value + ' 次' },
    series: [{ type: 'bar', barWidth: 14, color: '#409eff', data: rows.map(r => r.hit_count),
      label: { show: true, position: 'right', formatter: p => p.value + ' 次 · ' + rows[p.dataIndex].reject_share + '%' } }],
  }
})
</script>
<template>
  <div class="kpis">
    <KpiCard title="实时事件请求量" :value="m.event_count" />
    <KpiCard title="实时拦截率" :value="m.intercept_rate" :precision="2" suffix="%" :hint="data.simulation_disclaimer" />
    <KpiCard title="待审案件数" :value="m.pending_case_count" :clickable="isReviewer" color="#e6a23c"
      @select="router.push('/workbench?view=pending')" />
    <KpiCard title="系统自动拦截数" :value="m.auto_reject_count" color="#f56c6c" />
    <KpiCard title="预估挽回资损" :value="Number(m.estimated_recovered_amount)" :precision="2" suffix="元"
      :hint="note" :caption="note" />
  </div>
  <el-row :gutter="16">
    <el-col :span="16"><ChartCard title="事件量与拦截率趋势" :option="trend" height="300px" :empty="!m.event_count" /></el-col>
    <el-col :span="8"><ChartCard title="风险等级分布" :option="ring" height="300px" :empty="!m.event_count" /></el-col>
  </el-row>
  <el-row :gutter="16">
    <el-col :span="12">
      <ChartCard title="规则命中排行 TOP 10" :option="ranking" height="248px" :empty="!data.rule_top10.length">
        <template #extra><span class="caption">命中次数 · 占拦截比</span></template>
      </ChartCard>
    </el-col>
    <el-col :span="12">
      <el-card shadow="never">
        <h2 class="panel-title">实时事件<span class="caption">最新 20 条</span></h2>
        <el-table :data="data.recent_events" stripe height="248" size="small" empty-text="当前时间范围内暂无数据">
          <el-table-column label="事件时间" width="84"><template #default="{row}">{{ row.event_time.slice(-8) }}</template></el-table-column>
          <el-table-column label="事件类型" width="96"><template #default="{row}"><el-tag size="small">{{ events[row.event_type] }}</el-tag></template></el-table-column>
          <el-table-column label="用户编号" prop="buyer_no" min-width="110" show-overflow-tooltip />
          <el-table-column label="风险分值" width="70" align="right"><template #default="{row}">{{ row.risk_score ?? '—' }}</template></el-table-column>
          <el-table-column label="决策结果" width="92" align="center"><template #default="{row}">
            <el-tag v-if="row.degraded" type="warning" size="small" style="border-style:dashed">降级放行</el-tag>
            <DecisionTag v-else :decision="row.decision" />
          </template></el-table-column>
        </el-table>
      </el-card>
    </el-col>
  </el-row>
</template>
<style scoped>.kpis { display: grid; grid-template-columns: repeat(5,minmax(0,1fr)); gap: 16px; }</style>
