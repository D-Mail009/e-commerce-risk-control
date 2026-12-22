<script setup>
defineProps({ title: String, value: Number, precision: Number, suffix: String, hint: String, caption: String,
  clickable: Boolean, color: String })
defineEmits(['select'])
</script>
<template>
  <el-card shadow="never" class="kpi" :class="{ clickable }" :tabindex="clickable ? 0 : undefined"
    :role="clickable ? 'button' : undefined" @click="clickable && $emit('select')" @keydown.enter="clickable && $emit('select')">
    <el-statistic :value="value" :precision="precision || 0" :suffix="suffix" :value-style="{color}">
      <template #title>
        {{ title }}
        <el-tooltip v-if="hint" :content="hint" placement="top"><el-icon><QuestionFilled /></el-icon></el-tooltip>
        <el-icon v-if="clickable"><ArrowRight /></el-icon>
      </template>
    </el-statistic>
    <p v-if="caption" class="caption" :title="caption">{{ caption }}</p>
  </el-card>
</template>
<style scoped>
.kpi { min-height: 104px; --el-card-padding: 12px 16px; overflow-wrap: anywhere; }
.clickable { cursor: pointer; }
.clickable:hover { border-color: #409eff; }
.el-statistic { --el-statistic-content-font-size: 25px; --el-statistic-title-font-size: 14px; }
.el-icon { vertical-align: -2px; }
</style>
