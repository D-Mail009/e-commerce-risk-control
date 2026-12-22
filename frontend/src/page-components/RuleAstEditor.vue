<script setup>
import { features } from '../workbench.js'
import { newGroup, newClause, operators, isBoolean } from '../policy.js'
const model = defineModel({ required: true })
defineProps({ readonly: Boolean })
function changeFeature(condition, key) {
  Object.assign(condition, { feature: key, op: operators(key)[0], value: isBoolean(key) ? true : 0 })
}
</script>
<template>
  <div class="builder">
    <div v-for="(group,index) in model.groups" :key="index">
      <el-divider v-if="index">或 / OR</el-divider>
      <section>
        <div class="panel-title">
          条件组 {{ index + 1 }} · 且 / AND
          <el-button v-if="!readonly && model.groups.length > 1" link type="danger" @click="model.groups.splice(index,1)">移除条件组</el-button>
        </div>
        <div v-for="(cond,i) in group.conditions" :key="i" class="clause">
          <el-select :model-value="cond.feature" :disabled="readonly" @change="changeFeature(cond,$event)">
            <el-option v-for="(label,k) in features" :key="k" :label="label" :value="k" />
          </el-select>
          <el-select v-model="cond.op" :disabled="readonly">
            <el-option v-for="op in operators(cond.feature)" :key="op" :value="op" :label="op" />
          </el-select>
          <el-select v-if="isBoolean(cond.feature)" v-model="cond.value" :disabled="readonly">
            <el-option label="是" :value="true" /><el-option label="否" :value="false" />
          </el-select>
          <el-input-number v-else v-model="cond.value" :disabled="readonly" controls-position="right" />
          <el-button v-if="!readonly" link type="danger" :disabled="group.conditions.length === 1"
            @click="group.conditions.splice(i,1)">移除</el-button>
        </div>
        <el-tooltip v-if="!readonly" content="每组最多 5 个条件" :disabled="group.conditions.length < 5">
          <span><el-button size="small" :disabled="group.conditions.length >= 5" @click="group.conditions.push(newClause())">添加条件</el-button></span>
        </el-tooltip>
      </section>
    </div>
    <el-tooltip v-if="!readonly" content="最多 2 组、共 10 个条件" :disabled="model.groups.length < 2">
      <span><el-button type="primary" plain :disabled="model.groups.length >= 2" @click="model.groups.push(newGroup())">添加条件组</el-button></span>
    </el-tooltip>
  </div>
</template>
<style scoped>
.builder { margin: 16px 0 24px; }
section { background: #f5f7fa; border: 1px solid #e4e7ed; padding: 16px; border-radius: 8px; margin-bottom: 12px; }
.clause { display: grid; grid-template-columns: minmax(180px,1fr) 88px 132px 42px; gap: 12px; margin-bottom: 12px; }
.el-input-number { width: 100%; }
</style>
