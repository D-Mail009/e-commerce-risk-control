<script setup>
import { ref, watch } from 'vue'
import { listRuleVersions } from '../api/rules.js'
import { features, events, display } from '../workbench.js'
import { methods } from '../policy.js'

const props = defineProps({ ruleId: Number })
const changes = { create: '新增', edit: '编辑', toggle: '启停' }
const versions = ref([])
const failed = ref(false)
const loading = ref(false)
let revision = 0
function describe(r) {
  if (!r) return '无'
  const groups = r.conditions.groups.map(g => g.conditions.map(c =>
    features[c.feature] + ' ' + c.op + ' ' + display(c.value)).join(' 且 ')).join(' 或 ')
  return [r.rule_name, events[r.event_type] || '全部事件', r.enabled ? '启用' : '停用', r.score + ' 分', groups].join(' · ')
}
async function load() {
  const id = ++revision
  failed.value = false
  versions.value = []
  if (!props.ruleId) return
  loading.value = true
  try {
    const rows = []
    for (let page = 1; ; page++) {
      const res = await listRuleVersions(props.ruleId, { page, page_size: 100 })
      if (id !== revision) return
      rows.push(...res.list)
      if (!res.list.length || rows.length >= res.total) break
    }
    versions.value = rows
  } catch {
    if (id === revision) failed.value = true
  } finally {
    if (id === revision) loading.value = false
  }
}
watch(() => props.ruleId, load, { immediate: true })
</script>
<template>
  <el-card shadow="never">
    <h2 class="panel-title">变更留痕</h2>
    <el-skeleton v-if="loading" animated />
    <el-button v-else-if="failed" @click="load">重新加载变更记录</el-button>
    <el-empty v-else-if="!versions.length" description="该规则暂无变更记录" />
    <el-timeline v-else>
      <el-timeline-item v-for="(v,i) in versions" :key="v.version_id" :timestamp="v.created_at" placement="top" type="primary">
        <b>V{{ v.version }} · {{ changes[v.change_type] || v.change_type }} · {{ v.username }}</b>
        <p>变更前　{{ describe(versions[i+1]) }}</p>
        <p>变更后　{{ describe(v) }}</p>
        <p class="caption">{{ methods[v.verify_method] }} · {{ v.change_reason }}</p>
      </el-timeline-item>
    </el-timeline>
  </el-card>
</template>
<style scoped>.el-timeline { padding-left: 6px; overflow-wrap: anywhere; } p { margin-top: 6px; }</style>
