<script setup>
import { computed, onMounted, onBeforeUnmount, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { listRules, getRule, createRule, updateRule } from '../api/rules.js'
import { events } from '../workbench.js'
import { blankChange, newGroup, validChange, validConditions } from '../policy.js'
import ChangeFields from '../page-components/ChangeFields.vue'
import RuleAstEditor from '../page-components/RuleAstEditor.vue'
import RuleHistory from '../page-components/RuleHistory.vue'
import VersionConflict from '../page-components/VersionConflict.vue'

const route = useRoute()
const router = useRouter()
const form = ref()
const ruleId = ref()
const conflict = ref(null)
const original = ref('')
const loading = ref(true)
const failed = ref('')
const saving = ref(false)
const dirty = computed(() => Boolean(original.value && original.value !== JSON.stringify(form.value)))
let version = 0
async function load() {
  const token = ++version
  const code = route.params.ruleCode
  loading.value = true
  failed.value = ''
  try {
    let data = { rule_code: '', rule_name: '', event_type: 'all', score: 1, conditions: { groups: [newGroup()] } }
    if (code) {
      for (let page = 1; ; page++) {
        const res = await listRules({ keyword: code, page, page_size: 100 })
        const exact = res.list.find(r => r.rule_code === code)
        if (exact) {
          data = await getRule(exact.rule_id)
          break
        }
        if (!res.list.length || page * 100 >= res.total) throw Error('没有找到对应的规则编码')
      }
    }
    if (token !== version) return
    ruleId.value = data.rule_id
    form.value = { ...data, ...blankChange() }
    original.value = JSON.stringify(form.value)
  } catch (e) {
    if (token === version) failed.value = e.message
  } finally {
    if (token === version) loading.value = false
  }
}
async function leave() {
  if (saving.value) return false
  if (!dirty.value) return true
  try {
    await ElMessageBox.confirm('当前修改尚未保存，离开将丢失', '离开规则编辑', {
      confirmButtonText: '确认离开', cancelButtonText: '继续编辑', type: 'warning',
    })
    return true
  } catch { return false }
}
function unload(e) {
  if (dirty.value) {
    e.preventDefault()
    e.returnValue = ''
  }
}
onBeforeRouteLeave(to => to.name === 'Login' ? true : leave())
onBeforeRouteUpdate(leave)
watch(() => route.params.ruleCode, () => { if (route.name === 'RuleEdit') load() }, { immediate: true })
onMounted(() => window.addEventListener('beforeunload', unload))
onBeforeUnmount(() => window.removeEventListener('beforeunload', unload))
async function save() {
  if (saving.value) return
  const f = form.value
  if (!/^[A-Z0-9-]{2,32}$/.test(f.rule_code)) return ElMessage.warning('规则编码须为 2–32 位大写字母、数字或连字符')
  if (f.rule_name.trim().length < 2 || !Number.isInteger(f.score)) return ElMessage.warning('请检查规则名称与分值')
  if (!validConditions(f.conditions)) return ElMessage.warning('请完整填写条件，每组至多 5 条')
  if (!validChange(f)) return ElMessage.warning('请填写至少 5 字的变更原因并选择验证方式')
  const data = { rule_name: f.rule_name.trim(), event_type: f.event_type, conditions: f.conditions, score: f.score,
    verify_method: f.verify_method, change_reason: f.change_reason.trim() }
  saving.value = true
  try {
    if (ruleId.value) await updateRule(ruleId.value, { ...data, version: f.version })
    else await createRule({ ...data, rule_code: f.rule_code })
    original.value = JSON.stringify(f)
    ElMessage.success(ruleId.value ? '已保存规则' : '已新增并启用规则')
  } catch (e) {
    if (e.code === 40006) conflict.value = e.data
    return
  } finally {
    saving.value = false
  }
  router.push('/strategy')
}
</script>
<template>
  <div class="console-page">
    <el-skeleton v-if="loading" :rows="10" animated />
    <el-alert v-else-if="failed" type="error" :title="failed" :closable="false"><el-button @click="load">重试</el-button></el-alert>
    <div v-else class="edit">
      <el-card shadow="never">
        <h2 class="panel-title">{{ ruleId ? '编辑规则 · V' + form.version : '新增规则' }}</h2>
        <el-alert type="info" :closable="false" title="保存后到仿真测试页验证。新增规则立即启用，编辑保留当前启停状态。" />
        <el-form label-position="top" :disabled="saving">
          <div class="pair">
            <el-form-item label="规则编码" required><el-input v-model="form.rule_code" name="rule_code" maxlength="32" :disabled="!!ruleId" /></el-form-item>
            <el-form-item label="规则名称" required><el-input v-model="form.rule_name" name="rule_name" maxlength="40" /></el-form-item>
            <el-form-item label="适用事件" required><el-select v-model="form.event_type">
              <el-option v-for="(name,key) in {all:'全部事件',...events}" :key="key" :label="name" :value="key" />
            </el-select></el-form-item>
            <el-form-item label="分值" required><el-input-number v-model="form.score" :min="1" :max="100" :precision="0" /></el-form-item>
          </div>
          <RuleAstEditor v-model="form.conditions" />
          <ChangeFields v-model:reason="form.change_reason" v-model:method="form.verify_method" />
          <el-button @click="router.push('/strategy')">取消</el-button>
          <el-button type="primary" :loading="saving" @click="save">保存</el-button>
        </el-form>
      </el-card>
      <RuleHistory :rule-id="ruleId" :key="form.version" />
    </div>
    <VersionConflict v-model="conflict" @reload="load" />
  </div>
</template>
<style scoped>
.edit { display: grid; grid-template-columns: minmax(580px,65fr) minmax(0,35fr); gap: 16px; align-items: start; }
.pair { display: grid; grid-template-columns: 1fr 1fr; gap: 0 16px; margin-top: 16px; }
</style>
