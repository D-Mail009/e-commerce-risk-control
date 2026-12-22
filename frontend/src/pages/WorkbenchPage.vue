<script setup>
import { onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { getCaseDetail, reverseCase } from '../api/cases.js'
import CaseQueue from '../page-components/CaseQueue.vue'
import CaseEvidence from '../page-components/CaseEvidence.vue'
import CaseActions from '../page-components/CaseActions.vue'

const queue = ref()
const route = useRoute()
onMounted(() => {
  if (typeof route.query.caseId === 'string' && route.query.caseId) load(route.query.caseId)
})
const selected = ref('')
const detail = ref()
const loading = ref(false)
const failed = ref(false)
const submitting = ref(false)
const promptConfirm = ref(false)
let revision = 0
async function load(no, prompt = false) {
  const request = ++revision
  selected.value = no
  loading.value = true
  failed.value = false
  detail.value = null
  promptConfirm.value = prompt
  try {
    const data = await getCaseDetail(no)
    if (request === revision) detail.value = data
  } catch {
    if (request === revision) failed.value = true
  } finally {
    if (request === revision) loading.value = false
  }
}

async function submit(method, payload) {
  if (submitting.value) return
  submitting.value = true
  const no = selected.value
  try {
    const result = await method(no, payload)
    const pending = method === reverseCase && result.blacklist_confirm?.blacklist_confirm_status === 'pending'
    await Promise.all([load(no, pending), queue.value?.refresh()])
    const errors = result.biz_restore?.filter(i => i.result === 'failed') || []
    if (errors.length) {
      ElMessageBox.alert(errors.map(i => i.object_no + ' · ' + i.reason).join('\n'), '处置成功，以下对象未恢复',
        { customClass: 'case-confirm' }).catch(() => {})
    } else if (result.blacklist) {
      const { added, reactivated, skipped_already_active: skipped } = result.blacklist
      ElMessage.success('黑名单新增 ' + added.length + ' 项，重新激活 ' + reactivated.length + ' 项，跳过 ' + skipped.length + ' 项')
    } else ElMessage.success('操作成功')
  } catch (e) {
    // 冲突、提交回执丢失或恢复中断时只重读状态，绝不自动重复写。
    if (!e.code || e.code >= 30000) await Promise.all([load(no), queue.value?.refresh()])
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <div class="workbench">
    <CaseQueue ref="queue" :active="selected" :disabled="submitting" @select="load" />
    <template v-if="detail">
      <CaseEvidence :detail="detail" />
      <CaseActions :detail="detail" :submitting="submitting" :prompt-confirm="promptConfirm" @submit="submit" />
    </template>
    <template v-else>
      <section>
        <el-skeleton v-if="loading" :rows="6" animated />
        <el-alert v-else-if="failed" title="案件详情加载失败" type="error" :closable="false">
          <el-button link @click="load(selected)">重试</el-button>
        </el-alert>
        <el-empty v-else description="请从左侧选择一个案件" />
      </section>
      <section><h2>研判与处置</h2><el-skeleton v-if="loading" :rows="6" animated /><el-empty v-else description="尚未选择案件" /></section>
    </template>
  </div>
</template>

<style>
.workbench { display: grid; grid-template-columns: minmax(300px,26fr) minmax(480px,46fr) minmax(300px,28fr);
  height: calc(100vh - 88px); overflow-x: auto; gap: 12px; }
.workbench > section { min-width: 0; overflow-y: auto; background: white; border-radius: 8px;
  border: 1px solid #e4e7ed; padding: 16px; }
.workbench > .queue { padding: 12px; }
.workbench h2 { font-size: 16px; font-weight: 600; }
.workbench h3 { font-size: 14px; font-weight: 600; margin: 16px 0 8px; }
.workbench .line { display: flex; align-items: center; justify-content: space-between; gap: 4px; }
.workbench .quiet { color: #606266; font-size: 12px; }
.workbench .el-descriptions__cell { overflow-wrap: anywhere; word-break: break-all; }
.workbench .el-descriptions__label { white-space: nowrap; }
.case-confirm { width: 480px; }
.case-confirm .el-message-box__message { white-space: pre-line; max-height: 55vh; overflow-y: auto; overflow-wrap: anywhere; }
</style>
