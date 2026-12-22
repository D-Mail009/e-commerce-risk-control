<script setup>
defineProps({ batches: { type: Array, default: () => [] } })
const status = { success: '成功', failed: '失败', in_progress: '恢复中' }
const outcomes = { recovered: '已恢复', not_required: '无需恢复', failed: '未恢复' }
</script>
<template>
  <article v-for="batch in batches" :key="batch.batch_id">
    <h3>业务恢复结果</h3>
    <el-alert :closable="false" :title="status[batch.status]"
      :type="batch.status === 'success' ? 'success' : batch.status === 'failed' ? 'error' : 'info'" />
    <p v-for="item in batch.items" :key="item.item_id">
      {{ item.object_no }} · {{ outcomes[item.result] || '待处理' }} {{ item.reason || '' }}
    </p>
    <p v-if="batch.failed_count" class="quiet">请线下协调未恢复的业务对象。</p>
  </article>
</template>
