<script setup>
import { ref, watch } from 'vue'
import { ElMessageBox } from 'element-plus'
import { confirmPayload, dimensions } from '../workbench.js'

const open = defineModel()
const props = defineProps({ caseNo: String, confirmBatch: Object, submitting: Boolean })
const emit = defineEmits(['submit'])
const removeIds = ref([])
watch(open, () => { removeIds.value = [] })
async function submit() {
  const items = props.confirmBatch.items.filter(i => removeIds.value.includes(i.list_entry_id))
  const message = items.length ? '确认移出以下条目？\n' + items.map(i => dimensions[i.dimension] + ' · ' + i.value).join('\n')
    : '确认保留全部黑名单条目？'
  try {
    await ElMessageBox.confirm(message, '确认处理清单', {
      confirmButtonText: '确认提交', cancelButtonText: '返回核对', customClass: 'case-confirm',
    })
    emit('submit', confirmPayload(props.confirmBatch, removeIds.value))
  } catch {
    // 取消二次确认后保留当前选择。
  }
}
</script>

<template>
  <el-dialog v-model="open" title="黑名单处理确认" width="680px" destroy-on-close :close-on-click-modal="false">
    <p>{{ caseNo }} · 仅移出勾选项，未勾选项全部保留。</p>
    <el-table :data="confirmBatch.items" border size="small">
      <el-table-column label="移出" width="56">
        <template #default="{ row }"><el-checkbox v-model="removeIds" :value="row.list_entry_id" :aria-label="'移出' + row.value" /></template>
      </el-table-column>
      <el-table-column label="主体" min-width="132">
        <template #default="{ row }">{{ dimensions[row.dimension] }} · {{ row.value }}</template>
      </el-table-column>
      <el-table-column prop="created_at" label="加入时间" width="108" />
      <el-table-column prop="reason" label="加入原因" min-width="140" />
      <el-table-column prop="created_by_name" label="加入人" width="80" />
    </el-table>
    <template #footer>
      <el-button :disabled="submitting" @click="open = false">稍后处理</el-button>
      <el-button type="primary" :loading="submitting" @click="submit">确认处理</el-button>
    </template>
  </el-dialog>
</template>
