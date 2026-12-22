<script setup>
const conflict = defineModel()
defineProps({ target: { type: String, default: '规则' } })
defineEmits(['reload'])
</script>
<template>
  <el-dialog v-if="conflict" :model-value="true" width="440px" :title="target + '已被其他用户修改'"
    :close-on-click-modal="false" @close="conflict = null">
    <p>当前编辑版本 V{{ conflict.your_version }} / 最新生效版本 V{{ conflict.latest_version }}</p>
    <p>请重新加载最新版本后再编辑</p>
    <template #footer>
      <el-button @click="conflict = null">保留当前内容</el-button>
      <el-button type="primary" @click="conflict = null; $emit('reload')">重新加载</el-button>
    </template>
  </el-dialog>
</template>
