<script setup>
import { onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { events, features, display } from '../workbench.js'
import { defaults, isBoolean } from '../policy.js'
import { runSimulation, listSamples } from '../api/simulate.js'
import { usePage } from '../composables/usePage.js'
import ResultPage from '../components/ResultPage.vue'
import SimulationSteps from '../page-components/SimulationSteps.vue'

const basic = ref({})
const kind = ref('coupon_receive')
const mode = ref('manual')
const manual = ref(defaults())
const sample = ref()
const result = ref()
const picker = ref(false)
const running = ref(false)
const error = ref('')
const fault = ref(false)
const reason = ref('timeout')
const filters = ref({})
const { data, failed, loading, search, load } = usePage(listSamples)
const businessLabel = { order_create: '订单编号', order_pay: '订单编号', after_sale_apply: '售后编号', coupon_receive: '领券编号' }
const amounts = { coupon_receive: '券面额', order_create: '订单金额', order_pay: '支付金额', after_sale_apply: '退款金额' }
let version = 0
watch([basic, kind, mode, manual, sample, fault, reason], () => {
  version++
  result.value = null
  error.value = ''
}, { deep: true, flush: 'sync' })
function reset() {
  basic.value = {}
  manual.value = defaults()
  sample.value = null
  kind.value = 'coupon_receive'
  mode.value = 'manual'
  fault.value = false
  reason.value = 'timeout'
}
function select(row) {
  sample.value = row
  if (kind.value !== row.event_type) basic.value = {}
  kind.value = row.event_type
  picker.value = false
}
async function run() {
  if (running.value) return
  const snapshot = mode.value === 'snapshot'
  const values = snapshot ? sample.value?.features : manual.value
  if (!values || Object.values(values).some(v => v == null)) return ElMessage.warning('请完整填写特征或选择样本')
  const id = version
  running.value = true
  error.value = ''
  result.value = null
  try {
    const output = await runSimulation({ event_type: kind.value, event_basic: basic.value, features: values,
      sample_event_no: snapshot ? sample.value.sample_event_no : null, simulate_fault: fault.value ? reason.value : null })
    if (id === version) result.value = output
  } catch (e) {
    if (id === version) error.value = e.message
  } finally {
    running.value = false
  }
}
onMounted(() => search())
</script>
<template>
  <div class="console-page">
    <el-alert type="info" show-icon :closable="false" title="隔离仿真 · 只读当前生效规则、阈值和名单，不写事件流水、不建案、不计入大盘或审计" />
    <div class="simulation">
      <el-card shadow="never">
        <h2 class="panel-title">事件基本信息<el-button link type="primary" @click="reset">重置</el-button></h2>
        <el-form label-position="top" class="inputs">
          <el-form-item label="事件类型">
            <el-select v-model="kind" :disabled="mode === 'snapshot'" @change="basic = {}">
              <el-option v-for="(label,k) in events" :key="k" :value="k" :label="label" />
            </el-select>
          </el-form-item>
          <el-form-item label="涉事用户编号"><el-input v-model.trim="basic.user_id" maxlength="32" placeholder="可选，匹配账号名单" /></el-form-item>
          <el-form-item label="操作 IP"><el-input v-model.trim="basic.ip" placeholder="可选" maxlength="45" /></el-form-item>
          <el-form-item label="设备指纹"><el-input v-model.trim="basic.device_id" placeholder="可选" maxlength="64" /></el-form-item>
          <el-form-item v-if="businessLabel[kind]" :label="businessLabel[kind]"><el-input v-model.trim="basic.biz_no" placeholder="可选" maxlength="40" /></el-form-item>
          <el-form-item v-if="amounts[kind]" :label="amounts[kind] + '（元）'"><el-input-number v-model="basic.amount" :min="0" :precision="2" placeholder="仅展示" /></el-form-item>
        </el-form>
        <h2>特征值</h2>
        <el-radio-group v-model="mode" @change="picker = mode === 'snapshot'">
          <el-radio value="manual">手动填写特征值</el-radio><el-radio value="snapshot">引用历史样本快照</el-radio>
        </el-radio-group>
        <p v-if="mode === 'snapshot'">
          <el-button type="primary" link @click="picker = true">选择历史样本</el-button> {{ sample?.sample_event_no }}
        </p>
        <div v-for="(label,key) in features" :key="key" class="feature" :title="key">
          {{ label }}
          <b v-if="mode === 'snapshot'">{{ display(sample?.features[key]) }}</b>
          <el-switch v-else-if="isBoolean(key)" v-model="manual[key]" active-text="是" inactive-text="否" />
          <el-input-number v-else v-model="manual[key]" :min="0" :precision="key === 'same_phone_refund_rate_24h' ? 2 : 0" size="small" />
        </div>
        <div class="run">
          <el-switch v-model="fault" active-text="模拟异常" />
          <el-select v-if="fault" v-model="reason" style="width:122px">
            <el-option value="timeout" label="超时" /><el-option value="exception" label="计算异常" />
          </el-select>
          <el-button type="primary" :loading="running" @click="run">运行仿真检测</el-button>
        </div>
      </el-card>
      <el-card shadow="never" class="simulation-result">
        <h2 class="panel-title">判定链路</h2>
        <el-alert v-if="error" type="error" :title="'仿真执行失败 · ' + error" :closable="false">
          <el-button link @click="run">重试</el-button>
        </el-alert>
        <SimulationSteps v-else-if="running || result" :running="running" :result="result" />
        <el-empty v-else description="填写参数后点击运行仿真检测" />
      </el-card>
    </div>
    <el-dialog v-model="picker" width="760px" title="引用历史样本快照">
      <div class="filter-row">
        <el-select v-model="filters.event_type" placeholder="事件类型" clearable>
          <el-option v-for="(label,k) in events" :key="k" :value="k" :label="label" />
        </el-select>
        <el-input v-model="filters.keyword" placeholder="事件编号 / 用户编号" clearable maxlength="64" @keyup.enter="search(filters)" />
        <el-button type="primary" @click="search(filters)">查询</el-button>
      </div>
      <ResultPage :data="data" :loading="loading" :failed="failed" empty="暂无历史样本" @page="load" @reset="filters = {}; search()">
        <el-table :data="data.list" max-height="360" border>
          <el-table-column prop="sample_event_no" label="事件编号" />
          <el-table-column label="类型" width="110"><template #default="{row}">{{ events[row.event_type] }}</template></el-table-column>
          <el-table-column prop="event_time" label="事件时间" width="180" />
          <el-table-column prop="risk_score" label="原评分" width="84" />
          <el-table-column label="操作" width="80"><template #default="{row}">
            <el-button link type="primary" @click="select(row)">引用</el-button>
          </template></el-table-column>
        </el-table>
      </ResultPage>
    </el-dialog>
  </div>
</template>
<style scoped>
.simulation { display: grid; grid-template-columns: 45fr 55fr; gap: 16px; align-items: start; }
.inputs { display: grid; grid-template-columns: repeat(2,minmax(0,1fr)); column-gap: 16px; }
.inputs .el-input-number { width: 100%; }
.feature, .run { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
.feature { padding: 5px 0; min-height: 36px; border-bottom: 1px solid #ebeef5; }
.run { margin-top: 16px; }
</style>
