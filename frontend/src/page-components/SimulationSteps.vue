<script setup>
import { computed } from 'vue'
import { features, display, dimensions, events } from '../workbench.js'
import RiskLevelTag from '../components/RiskLevelTag.vue'
import DecisionTag from '../components/DecisionTag.vue'
const props = defineProps({ result: Object, running: Boolean })
const steps = ['输入特征值确认', '名单匹配检查', '命中规则明细', '分值累加', '风险等级判定', '最终决策动作']
const rules = computed(() => props.result?.input.rule_set)
const fault = computed(() => props.result?.decision.simulated_fault)
const matches = computed(() => Object.entries({ black_hit: '黑名单', white_hit: '白名单', grey_hit: '灰名单' })
  .flatMap(([key, name]) => props.result.list_check[key].map(row => name + ' · ' + dimensions[row.dimension] + ' ' + row.value)))
</script>
<template>
  <el-alert v-if="fault" type="warning" title="仅演练兜底结论，未建案、未计入大盘降级次数" :closable="false" />
  <el-steps direction="vertical" :active="running ? 0 : 6" finish-status="success">
    <el-step v-for="(name,i) in steps" :key="name">
      <template #title>
        <details :open="i > 0">
          <summary>{{ i + 1 }} · {{ name }}</summary>
          <el-skeleton v-if="running" :rows="1" animated />
          <template v-else-if="result">
            <template v-if="i === 0">
              <p>{{ events[result.input.event_type] }} · {{ result.input.sample_event_no || '手动填写' }}</p>
              <p v-if="result.input.event_basic.amount != null">标的金额　{{ result.input.event_basic.amount }} 元</p>
              <el-descriptions :column="2" size="small" border>
                <el-descriptions-item v-for="(v,k) in result.input.features" :key="k" :label="features[k]">{{ display(v) }}</el-descriptions-item>
              </el-descriptions>
            </template>
            <template v-if="i === 1">
              <p v-for="item in matches" :key="item">{{ item }}</p>
              <p v-if="!matches.length">未命中名单</p>
              <p v-if="result.list_check.short_circuit">{{ result.list_check.short_circuit === 'black' ? '黑名单优先拦截' : '白名单直接放行' }}</p>
            </template>
            <template v-if="i === 2">
              <p v-if="!result.rule_hits.length">{{ fault || result.list_check.short_circuit ? '未执行规则求值' : '无命中规则' }}</p>
              <article v-for="r in result.rule_hits" :key="r.rule_id">
                <b>{{ r.rule_code }} v{{ r.version }} · {{ r.rule_name }}　+{{ r.score }} 分</b>
                <div v-for="group in r.matched_groups" :key="group.group_no">
                  第 {{ group.group_no }} 组 · {{ group.conditions.map(c => features[c.feature] + ' ' + display(c.actual_value) + ' ' + c.op + ' ' + display(c.compare_value)).join(' 且 ') }}
                </div>
              </article>
            </template>
            <template v-if="i === 3">
              <p v-if="fault">模拟故障，未计分</p>
              <p v-else-if="result.list_check.short_circuit">名单直接判定 · {{ result.score.capped_score }} 分</p>
              <p v-else>灰名单 {{ result.score.grey_score }} + 规则 {{ result.score.rules_score }} = {{ result.score.raw_score }} 分
                <b v-if="result.score.cap_applied"> · 封顶 {{ result.score.capped_score }} 分</b></p>
            </template>
            <p v-if="i === 4"><RiskLevelTag :level="result.risk_level" />　人审 ≥ {{ rules.thresholds.review }} · 拦截 ≥ {{ rules.thresholds.reject }}</p>
            <template v-if="i === 5">
              <el-tag v-if="result.decision.degraded" type="warning">降级放行</el-tag>
              <DecisionTag v-else :decision="result.decision.decision" />
              <span v-if="fault">　{{ fault === 'timeout' ? '超时' : '计算异常' }}</span>
              <p>{{ result.decision.note }}</p>
            </template>
          </template>
        </details>
        <p v-if="i === 0 && rules" class="caption">适用生效规则 {{ rules.effective_count }} 条 · 版本 ID {{ rules.effective_rule_version_ids.join('、') || '—' }}</p>
      </template>
    </el-step>
  </el-steps>
</template>
<style scoped>
.el-steps { margin-top: 16px; height: auto; }
.el-step { padding-bottom: 18px; }
details { color: #303133; font-size: 14px; line-height: 24px; font-weight: 400; overflow-wrap: anywhere; }
summary { font-size: 15px; font-weight: 600; cursor: pointer; margin-bottom: 6px; }
article { background: #f5f7fa; padding: 8px 12px; margin: 6px 0; }
</style>
