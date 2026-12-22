<script setup>
import { computed, defineAsyncComponent, nextTick, onMounted, ref } from 'vue'
import { listCaseAuditTrail } from '../api/cases.js'
import { business, dimensions, display, events, features } from '../workbench.js'
import CaseStatusTag from '../components/CaseStatusTag.vue'
import DecisionTag from '../components/DecisionTag.vue'
import AuditDetailDialog from '../components/AuditDetailDialog.vue'
import AuditTimeline from './AuditTimeline.vue'

const RelationGraph = defineAsyncComponent({ loader: () => import('./RelationGraph.vue'), delay: 0 })
const props = defineProps({ detail: { type: Object, required: true } })
const c = computed(() => props.detail.case)
const profile = computed(() => props.detail.user_profile)
const selected = ref(props.detail.events.length - 1)
const event = computed(() => props.detail.events[selected.value])
const table = ref()
const showSnapshot = ref(false)
const showGraph = ref(false)
const bigGraph = ref()
const drawer = ref(false)
const audit = ref({ list: [], page: 1, total: 0 })
const loading = ref(false)
const failed = ref(false)
const log = ref()
const logOpen = ref(false)
const anchor = ref('profile')
const pane = ref()
const open = ref(['profile'])
const listNames = { black: '黑名单', white: '白名单', grey: '灰名单' }
const hits = computed(() => Object.keys(listNames).flatMap(color =>
  (event.value.list_basis?.[color] || []).map(entry => ({ ...entry, color }))))
function jump(id) {
  if (id === 'profile') open.value = ['profile']
  const target = pane.value.querySelector('#' + id)
  pane.value.scrollTo({ top: target.offsetTop - 54, behavior: 'smooth' })
}
async function timeline(page = 1) {
  drawer.value = true
  failed.value = false
  loading.value = true
  try {
    audit.value = await listCaseAuditTrail(c.value.case_no, { page })
  } catch {
    failed.value = true
  } finally {
    loading.value = false
  }
}
onMounted(async () => {
  await nextTick()
  table.value?.setCurrentRow(event.value)
})
</script>

<template>
  <section ref="pane" class="evidence">
    <div class="line">
      <strong>{{ c.case_no }}</strong><CaseStatusTag :status="c.status" />
      <span class="quiet">原结论 <DecisionTag v-if="c.original_conclusion" :decision="c.original_conclusion" /><span v-else>—</span></span>
    </div>
    <div class="line links">
      <el-button link type="primary" @click="timeline()">查看案件审计轨迹</el-button>
      <el-button link type="primary" @click="showSnapshot = true">查看当时规则快照</el-button>
    </div>
    <nav>
      <el-radio-group v-model="anchor" size="small" @change="jump">
        <el-radio-button value="profile">用户画像</el-radio-button>
        <el-radio-button value="events">事件证据</el-radio-button>
        <el-radio-button value="graph">关联图谱</el-radio-button>
      </el-radio-group>
    </nav>
    <el-alert v-if="detail.summary.is_reopened && event.version_diff_warning" type="warning" show-icon
      :closable="false" title="本案件按原判定时刻的规则版本判定">
      <el-button link type="primary" @click="showSnapshot = true">查看当时规则快照</el-button>
    </el-alert>
    <el-collapse id="profile" v-model="open">
      <el-collapse-item name="profile" title="用户画像">
        <el-descriptions :column="2" border size="small">
          <el-descriptions-item label="用户编号">{{ profile.buyer_no }}</el-descriptions-item>
          <el-descriptions-item label="手机号">{{ profile.phone_masked }}</el-descriptions-item>
          <el-descriptions-item label="注册时间">{{ profile.reg_time }}</el-descriptions-item>
          <el-descriptions-item label="注册 IP">{{ profile.reg_ip }}</el-descriptions-item>
          <el-descriptions-item label="注册设备" :span="2">{{ profile.register_device_no }}</el-descriptions-item>
          <el-descriptions-item label="近 1h 事件">{{ profile.recent_event_cnt_1h }}</el-descriptions-item>
          <el-descriptions-item label="近 1h 拦截">{{ profile.recent_reject_cnt_1h }}</el-descriptions-item>
          <el-descriptions-item label="风险标签" :span="2">
            <el-tag v-for="tag in profile.risk_tags" :key="tag" type="warning" size="small">{{ tag }}</el-tag>
            <span v-if="!profile.risk_tags.length">—</span>
          </el-descriptions-item>
        </el-descriptions>
      </el-collapse-item>
    </el-collapse>
    <div id="events" class="line heading">
      <h2>事件证据</h2><span class="quiet">当前查看：{{ event.event_no }}（第 {{ selected + 1 }} / {{ detail.events.length }} 条）</span>
    </div>
    <el-table ref="table" :data="detail.events" size="small" border highlight-current-row max-height="230"
      @row-click="row => selected = detail.events.indexOf(row)">
      <el-table-column label="事件编号" prop="event_no" show-overflow-tooltip />
      <el-table-column label="时间" width="76"><template #default="{ row }">{{ row.event_time.slice(-8) }}</template></el-table-column>
      <el-table-column label="风险分值" width="72"><template #default="{ row }">{{ row.risk_score ?? '未计算' }}</template></el-table-column>
      <el-table-column label="决策动作" width="88"><template #default="{ row }"><DecisionTag :decision="row.decision" /></template></el-table-column>
    </el-table>
    <h3>{{ events[event.event_type] }} · {{ event.event_time }}</h3>
    <el-descriptions :column="2" border size="small">
      <el-descriptions-item label="单据编号">{{ event.biz_no || '—' }}</el-descriptions-item>
      <el-descriptions-item label="标的金额">{{ event.subject_amount }} 元</el-descriptions-item>
      <el-descriptions-item label="业务侧状态">{{ business[event.biz_doc?.status || event.biz_status] || '—' }}</el-descriptions-item>
      <el-descriptions-item label="当前决策">{{ {pass:'放行',review:'人审',reject:'拦截'}[event.current_decision] }}</el-descriptions-item>
      <el-descriptions-item label="操作设备">{{ event.device_no }}</el-descriptions-item>
      <el-descriptions-item label="操作 IP">{{ event.ip }}</el-descriptions-item>
    </el-descriptions>
    <h3>判定依据</h3>
    <el-alert v-if="!event.feature_snapshot" type="warning" :closable="false"
      :title="'未计算 · 判定' + (event.fault_type === 'timeout' ? '超时' : '异常') + '，转人审'" />
    <template v-else>
      <p class="quiet">{{ event.judged_at }} · 人审 ≥ {{ event.thresholds.review }} · 拦截 ≥ {{ event.thresholds.reject }}</p>
      <p class="quiet">规则版本 {{ event.rule_snapshot.map(r => r.rule_code + ' v' + r.version).join('、') || '—' }}</p>
      <div class="comparison">
        <div>
          <b>特征快照</b>
          <div v-for="(value,key) in event.feature_snapshot" :key="key" class="line" :title="key">
            {{ features[key] || key }} <b>{{ display(value) }}</b>
          </div>
        </div>
        <div>
          <b>命中依据</b>
          <p v-if="!hits.length && !event.hit_rules.length">无命中</p>
          <p v-for="hit in hits" :key="hit.list_entry_id">{{ listNames[hit.color] }} · {{ dimensions[hit.dimension] }} {{ hit.value }}</p>
          <p v-if="event.list_basis.short_circuit">{{ listNames[event.list_basis.short_circuit] }}优先判定</p>
          <p v-if="event.list_basis.grey_score">灰名单 +{{ event.list_basis.grey_score }}</p>
          <article v-for="rule in event.hit_rules" :key="rule.rule_version_id">
            <b>{{ rule.rule_code }} · +{{ rule.score }} 分</b><p>{{ rule.rule_name }}</p>
            <div v-for="group in rule.matched_groups" :key="group.group_no">
              <p v-for="(cond,i) in group.conditions" :key="i">{{ features[cond.feature] }} {{ display(cond.actual_value) }} {{ cond.op }} {{ display(cond.compare_value) }}</p>
            </div>
          </article>
        </div>
      </div>
    </template>
    <div id="graph" class="line heading">
      <h2>一跳关联图谱</h2><el-button link type="primary" @click="showGraph = true">放大查看</el-button>
    </div>
    <el-alert v-if="detail.graph.truncated" title="关联节点过多，仅展示前 20 个" type="warning" show-icon :closable="false" />
    <el-empty v-if="detail.graph.nodes.length < 2" description="该用户暂无关联实体" />
    <Suspense v-else>
      <RelationGraph :graph="detail.graph" />
      <template #fallback><el-skeleton animated /></template>
    </Suspense>
    <el-dialog v-model="showGraph" title="一跳关联图谱" width="85vw" top="5vh" destroy-on-close @opened="bigGraph?.resize()">
      <RelationGraph ref="bigGraph" large :graph="detail.graph" />
    </el-dialog>
    <el-dialog v-model="showSnapshot" title="判定时刻规则快照" width="640px">
      <b>{{ event.event_no }} · {{ event.judged_at }}</b>
      <p v-if="!event.thresholds">未计算 · {{ event.fault_type === 'timeout' ? '超时' : '异常' }}</p>
      <p v-else>人审 ≥ {{ event.thresholds.review }} 分，拦截 ≥ {{ event.thresholds.reject }} 分</p>
      <article v-for="r in event.rule_snapshot" :key="r.rule_version_id">
        <b>{{ r.rule_code }} v{{ r.version }} · {{ r.rule_name }} · {{ r.score }} 分</b>
        <el-tag v-if="event.hit_rules.some(hit => hit.rule_version_id === r.rule_version_id)" size="small">命中</el-tag>
        <p v-for="(group,i) in r.conditions.groups" :key="i">{{ i ? '或 ' : '' }}{{ group.conditions.map(cond =>
          features[cond.feature] + ' ' + cond.op + ' ' + display(cond.value)).join(' 且 ') }}</p>
      </article>
    </el-dialog>
    <el-drawer v-model="drawer" size="520px" title="案件审计轨迹">
      <el-button v-if="failed" @click="timeline()">重新加载审计记录</el-button>
      <AuditTimeline v-else :items="audit.list" :total="audit.total" :page="audit.page" :loading="loading"
        @page-change="timeline" @select-item="item => { log = item; logOpen = true }" />
    </el-drawer>
    <AuditDetailDialog v-model="logOpen" :audit-log="log" />
  </section>
</template>

<style scoped>
.evidence { position: relative; overflow-wrap: anywhere; }
.links { margin-top: 10px; }
nav { background: white; position: sticky; top: -16px; z-index: 5; padding: 12px 0; }
.heading { margin: 20px 0 10px; }
.evidence :deep(.el-table__row) { cursor: pointer; }
.comparison { display: grid; grid-template-columns: 1fr 1fr; border: 1px solid #e4e7ed; margin-top: 8px; font-size: 12px; }
.comparison > div { padding: 10px; }
.comparison > div:first-child { background: #f5f7fa; }
.comparison .line { border-bottom: 1px solid #e4e7ed; padding: 3px 0; }
article { padding: 10px 0; border-bottom: 1px solid #ebeef5; }
</style>
