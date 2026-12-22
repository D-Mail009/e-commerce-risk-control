<script setup>
import { computed, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useAuthStore } from '../stores/authStore.js'
import { controls, dimensions } from '../workbench.js'
import * as api from '../api/cases.js'
import RiskLevelTag from '../components/RiskLevelTag.vue'
import DecisionTag from '../components/DecisionTag.vue'
import RecoveryResultPanel from './RecoveryResultPanel.vue'
import BlacklistConfirmModal from './BlacklistConfirmModal.vue'

const props = defineProps({ detail: Object, submitting: Boolean, promptConfirm: Boolean })
const emit = defineEmits(['submit'])
const auth = useAuthStore()
const c = computed(() => props.detail.case)
const summary = computed(() => props.detail.summary)
const permissions = computed(() => controls(c.value, auth.user?.user_id))
const pending = computed(() => props.detail.pending_blacklist_confirm)
const inProgress = computed(() => props.detail.recovery_batch?.status === 'in_progress')
const modal = ref('')
const remark = ref('')
const conclusion = ref('')
const reason = ref('')
const checked = ref([])
const showBlacklist = ref(props.promptConfirm)
const options = computed(() => permissions.value.reverse
  ? { manual_pass: '改判为放行', manual_reject: '维持拦截' }
  : { manual_pass: '放行', manual_reject: '拦截', manual_reject_blacklist: '拦截并拉黑' })
function send(method, body = {}) {
  if (props.submitting) return
  emit('submit', method, { ...body, round_no: c.value.current_round })
}
function ask(type) {
  remark.value = ''
  modal.value = type
}
function confirmAction() {
  if (modal.value === '重开复核') {
    if (remark.value.trim().length < 2) return ElMessage.warning('请填写至少 2 个字的重开原因')
    send(api.reopenCase, { reason: remark.value })
  } else if (modal.value === '释放回待审') {
    send(api.releaseCase, { release_reason: remark.value })
  } else send(api.archiveCase)
}
async function dispose() {
  if (!conclusion.value || reason.value.trim().length < 2) return ElMessage.warning('请选择结论并填写至少 2 个字的原因')
  const payload = { conclusion: conclusion.value, reason: reason.value }
  const lines = [options.value[conclusion.value] + ' · 本次处置将影响该案件下 ' + c.value.event_count + ' 条事件',
    conclusion.value === 'manual_pass' ? '将逐项检查并恢复关联业务。' : '对应业务将被拦截或维持拦截。']
  if (conclusion.value === 'manual_reject_blacklist') {
    const nodes = props.detail.graph.nodes.filter(n => checked.value.includes(n.node_id))
    if (!nodes.length) return ElMessage.warning('请至少选择一个拉黑主体')
    payload.blacklist_targets = nodes.map(n => ({ dimension: n.node_type === 'buyer' ? 'user' : n.node_type, value: n.value }))
    lines.push('将加入黑名单的主体', ...nodes.map(n => dimensions[n.node_type] + ' · ' + n.value))
  }
  try {
    await ElMessageBox.confirm(lines.join('\n'), '确认处置', {
      confirmButtonText: '确认提交', cancelButtonText: '返回核对', customClass: 'case-confirm',
    })
    send(permissions.value.reverse ? api.reverseCase : api.disposeCase, payload)
  } catch {
    // 返回表单继续核对。
  }
}
function resume() {
  const action = props.detail.actions.find(a => a.id === props.detail.recovery_batch.case_action_id)
  send(api.reverseCase, { conclusion: action.conclusion, reason: action.reason })
}
</script>

<template>
  <section class="actions">
    <div class="line"><h2>研判与处置</h2><span class="quiet">第 {{ c.current_round }} 轮</span></div>
    <el-descriptions :column="1" border size="small" label-width="104">
      <el-descriptions-item label="原风险评分"><b class="score">{{ summary.original_risk_score ?? '未计算' }}</b></el-descriptions-item>
      <el-descriptions-item label="原风险等级"><RiskLevelTag :level="summary.original_risk_level" /></el-descriptions-item>
      <el-descriptions-item label="原审核结论"><DecisionTag v-if="c.original_conclusion" :decision="c.original_conclusion" /><span v-else>—</span></el-descriptions-item>
      <el-descriptions-item label="当前最终结论"><DecisionTag v-if="c.final_conclusion" :decision="c.final_conclusion" /><span v-else>—</span></el-descriptions-item>
      <el-descriptions-item label="最近重开人">{{ c.last_reopen_by_name || '—' }}</el-descriptions-item>
      <el-descriptions-item label="最近重开原因">{{ c.last_reopen_reason || '—' }}</el-descriptions-item>
    </el-descriptions>
    <el-alert v-if="permissions.locked" type="info" :closable="false" :title="'当前由 ' + c.claimed_by_name + ' 审核中'" />
    <el-alert v-if="permissions.claim && c.last_reopen_by === auth.user.user_id" type="warning" :closable="false"
      title="重开案件需由其他审核员复核" />
    <template v-if="c.status === 'archived'">
      <el-tag type="info">已归档（终态）</el-tag>
      <p class="quiet">{{ c.archived_at }} · {{ c.archived_by_name }}</p>
    </template>
    <RecoveryResultPanel :batches="detail.recovery_batch ? [detail.recovery_batch] : []" />
    <el-button v-if="inProgress && c.last_reopen_by !== auth.user.user_id" type="primary" :loading="submitting" @click="resume">继续业务恢复</el-button>
    <p v-else-if="inProgress">请由其他审核员继续业务恢复。</p>
    <template v-if="pending">
      <el-button type="warning" plain :disabled="submitting" @click="showBlacklist = true">处理黑名单确认</el-button>
      <BlacklistConfirmModal v-model="showBlacklist" :case-no="c.case_no" :confirm-batch="pending" :submitting="submitting"
        @submit="payload => emit('submit', api.confirmBlacklist, payload)" />
    </template>
    <template v-if="permissions.release">
      <el-button :disabled="submitting" @click="ask('释放回待审')">释放回待审</el-button>
      <h3>{{ permissions.reverse ? '复核结论' : '处置结论' }}</h3>
      <el-radio-group v-model="conclusion">
        <el-radio v-for="(name,key) in options" :key="key" :value="key">{{ name }}</el-radio>
      </el-radio-group>
      <template v-if="conclusion === 'manual_reject_blacklist'">
        <h3>加入黑名单的主体</h3>
        <el-checkbox-group v-model="checked">
          <el-checkbox v-for="node in detail.graph.nodes" :key="node.node_id" :value="node.node_id">
            {{ node.is_center ? '主账号' : dimensions[node.node_type] }} · {{ node.value }}
          </el-checkbox>
        </el-checkbox-group>
      </template>
      <h3>{{ permissions.reverse ? '改判原因' : conclusion === 'manual_reject_blacklist' ? '处置及加入原因' : '处置原因' }}</h3>
      <el-input v-model="reason" type="textarea" maxlength="200" show-word-limit :rows="4" placeholder="必填，2–200 字" />
    </template>
    <footer v-if="c.status !== 'archived'">
      <el-button v-if="permissions.claim || permissions.locked" type="primary" :loading="submitting"
        :disabled="permissions.locked" @click="send(api.claimCase)">开始审核</el-button>
      <el-button v-if="permissions.dispose || permissions.reverse" type="primary" :loading="submitting"
        @click="dispose">{{ permissions.reverse ? '提交复核' : '提交处置' }}</el-button>
      <el-button v-if="permissions.reopen" type="warning" :disabled="submitting" @click="ask('重开复核')">重开复核</el-button>
      <el-button v-if="permissions.archive" :disabled="!!pending || inProgress || submitting" @click="ask('归档')">归档</el-button>
    </footer>
    <el-dialog :model-value="!!modal" :title="modal" :width="modal === '重开复核' ? '480px' : '420px'"
      @close="modal = ''">
      <p v-if="modal === '归档'">归档后为终态，不可再重开复核</p>
      <template v-else>
        <p v-if="modal === '重开复核'">重开后将重新进入待审队列，由其他审核员复核。</p>
        <el-input v-model="remark" type="textarea" :rows="4" :maxlength="modal === '重开复核' ? 255 : 200"
          show-word-limit :placeholder="modal === '重开复核' ? '重开原因（必填）' : '释放原因（选填）'" />
      </template>
      <template #footer>
        <el-button :disabled="submitting" @click="modal = ''">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="confirmAction">
          {{ modal === '释放回待审' ? '确认释放' : modal === '归档' ? '确认归档' : '确认重开' }}
        </el-button>
      </template>
    </el-dialog>
  </section>
</template>

<style scoped>
.actions { overflow-wrap: anywhere; }
.actions > * + * { margin: 14px 0 0; }
.score { font-size: 20px; }
.el-radio { margin-right: 12px; }
.el-checkbox { display: flex; height: auto; padding: 4px; white-space: normal; margin: 0; }
footer { position: sticky; bottom: -16px; padding: 12px 0; background: white; border-top: 1px solid #e4e7ed; z-index: 3; }
</style>
