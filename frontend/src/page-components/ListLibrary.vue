<script setup>
import { onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { createEntry, downloadTemplate, importEntries, listEntries, removeEntry, updateEntry } from '../api/lists.js'
import { greyExpiry } from '../policy.js'
import { usePage } from '../composables/usePage.js'
import ResultPage from '../components/ResultPage.vue'

const types = { black: '黑名单', white: '白名单', grey: '灰名单' }
const dimensions = { user: '账号', phone: '手机号', ip: 'IP', device: '设备', address: '地址' }
const states = { active: '生效中', expired: '已失效', removed: '已移出' }
const filters = ref({})
const modal = ref('')
const form = ref({})
const saving = ref(false)
const upload = ref(false)
const file = ref()
const errors = ref([])
const { data, loading, failed, load, search, refresh } = usePage(listEntries)
function reset() {
  filters.value = {}
  search()
}
onMounted(reset)
function edit(kind, row) {
  form.value = row ? { ...row, expire_at: row.expire_at?.slice(0,10) || null, remove_reason: row.remove_reason || '' }
    : { list_type: 'black', dimension: 'user', value: '', reason: '', expire_at: null }
  modal.value = kind
}
async function submit() {
  const f = form.value
  const removing = modal.value === '移出名单'
  const reason = (removing ? f.remove_reason : f.reason).trim()
  if (saving.value) return
  if (reason.length < 2) return ElMessage.warning('原因须为 2–200 字')
  if (!f.value.trim()) return ElMessage.warning('请填写主体值')
  const change = { reason, expire_at: f.expire_at || null }
  saving.value = true
  try {
    if (removing) await removeEntry(f.id, { remove_reason: reason })
    else if (f.id) await updateEntry(f.id, change)
    else await createEntry({ ...change, list_type: f.list_type, dimension: f.dimension, value: f.value.trim() })
    ElMessage.success(modal.value + '成功')
    modal.value = ''
    await refresh()
  } catch { /* 统一提示，保留表单 */ }
  finally { saving.value = false }
}
async function download() {
  try {
    const url = URL.createObjectURL(await downloadTemplate())
    const a = document.createElement('a')
    a.href = url
    a.download = 'list-import-template.csv'
    a.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  } catch { /* 统一提示 */ }
}
function choose(selected) {
  file.value = selected?.raw
  errors.value = []
}
async function submitFile() {
  if (saving.value || !file.value) return
  saving.value = true
  try {
    const res = await importEntries(file.value)
    ElMessage.success('新增 ' + res.inserted_count + ' 条，重新激活 ' + res.reactivated_count + ' 条')
    upload.value = false
    await refresh()
  } catch (e) {
    errors.value = e.data?.errors || [{ message: e.message }]
  } finally {
    saving.value = false
  }
}
</script>
<template>
  <div class="filter-row">
    <el-select v-for="[key,label,options] in [['list_type','名单类型',types],['dimension','主体维度',dimensions],['effective_status','生效状态',states]]"
      :key="key" v-model="filters[key]" :placeholder="label" clearable style="width:118px">
      <el-option v-for="(name,k) in options" :key="k" :label="name" :value="k" />
    </el-select>
    <el-input v-model="filters.keyword" maxlength="255" clearable placeholder="主体值" style="width:146px" @keyup.enter="search(filters)" />
    <el-button type="primary" @click="search(filters)">查询</el-button><el-button @click="reset">重置</el-button>
    <el-button type="primary" class="push" @click="edit('新增名单')">新增名单</el-button>
    <el-button @click="download">下载导入模板</el-button>
    <el-button @click="choose(); upload = true">批量导入</el-button>
  </div>
  <ResultPage :data="data" :loading="loading" :failed="failed" @page="load" @reset="reset">
    <el-table :data="data.list" border stripe>
      <el-table-column label="名单类型" width="94"><template #default="{row}">
        <el-tag :type="({black:'danger',white:'success',grey:'info'})[row.list_type]">{{ types[row.list_type] }}</el-tag>
      </template></el-table-column>
      <el-table-column label="维度" width="80"><template #default="{row}">{{ dimensions[row.dimension] }}</template></el-table-column>
      <el-table-column label="主体值" prop="value" min-width="130" show-overflow-tooltip />
      <el-table-column label="生效状态" width="94"><template #default="{row}">{{ states[row.effective_status] }}</template></el-table-column>
      <el-table-column label="到期日期" width="118"><template #default="{row}">{{ row.expire_at?.slice(0,10) || '永久有效' }}</template></el-table-column>
      <el-table-column prop="created_at" label="加入时间" width="174" />
      <el-table-column prop="created_by_name" label="加入人" width="90" />
      <el-table-column prop="reason" label="原因" min-width="110" show-overflow-tooltip />
      <el-table-column label="操作" width="154" fixed="right"><template #default="{row}">
        <el-button link type="primary" @click="edit('查看名单',row)">查看</el-button>
        <el-button link type="primary" :disabled="row.effective_status !== 'active'" @click="edit('编辑名单',row)">编辑</el-button>
        <el-button link type="danger" :disabled="row.effective_status !== 'active'" @click="edit('移出名单',row)">移出</el-button>
      </template></el-table-column>
    </el-table>
  </ResultPage>
  <el-dialog :model-value="!!modal" :title="modal" :width="modal === '移出名单' ? '460px' : '520px'" @close="modal = ''">
    <el-form label-position="top">
      <el-form-item label="名单类型">
        <el-radio-group v-model="form.list_type" :disabled="!!form.id" @change="form.expire_at = $event === 'grey' ? greyExpiry() : null">
          <el-radio v-for="(name,k) in types" :key="k" :value="k">{{ name }}</el-radio>
        </el-radio-group>
      </el-form-item>
      <el-form-item label="主体维度">
        <el-select v-model="form.dimension" :disabled="!!form.id">
          <el-option v-for="(name,k) in dimensions" :key="k" :value="k" :label="name" />
        </el-select>
      </el-form-item>
      <el-form-item label="主体值" required><el-input v-model="form.value" name="subject" :readonly="!!form.id" maxlength="255" /></el-form-item>
      <template v-if="modal === '移出名单' || modal === '查看名单'">
        <p>加入时间　{{ form.created_at }} · {{ form.created_by_name }}</p>
        <p>加入原因　{{ form.reason }}</p>
        <p>到期日期　{{ form.expire_at || '永久有效' }}</p>
        <p v-if="form.removed_at">移出信息　{{ form.removed_at }} · {{ form.removed_by_name }} · {{ form.remove_reason }}</p>
        <el-form-item v-if="modal === '移出名单'" label="移出原因" required>
          <el-input v-model="form.remove_reason" type="textarea" maxlength="200" show-word-limit />
        </el-form-item>
      </template>
      <template v-else>
        <el-form-item label="加入原因" required><el-input v-model="form.reason" type="textarea" maxlength="200" show-word-limit /></el-form-item>
        <el-form-item label="到期日期（北京时间，当日全天有效）">
          <el-date-picker v-model="form.expire_at" value-format="YYYY-MM-DD"
            :placeholder="!form.id && form.list_type === 'grey' ? '默认 30 自然日' : '永久有效'" />
        </el-form-item>
      </template>
    </el-form>
    <template #footer>
      <el-button @click="modal = ''">{{ modal === '查看名单' ? '关闭' : '取消' }}</el-button>
      <el-button v-if="modal !== '查看名单'" :type="modal === '移出名单' ? 'danger' : 'primary'"
        :loading="saving" @click="submit">{{ modal === '移出名单' ? '确认移出' : '保存名单' }}</el-button>
    </template>
  </el-dialog>
  <el-dialog v-model="upload" title="批量导入" width="560px" destroy-on-close>
    <el-button link type="primary" @click="download">下载固定 5 列模板</el-button>
    <el-upload drag accept=".xlsx,.csv" :auto-upload="false" :limit="1" :on-change="choose" :on-remove="() => choose()"
      :disabled="saving" :on-exceed="() => ElMessage.warning('请先移除已选文件')">
      <el-icon size="32" color="#409eff"><UploadFilled /></el-icon>
      <p>拖拽文件到此处或点击选择</p><p class="caption">CSV / XLSX · 最多 1,000 行 · 不超过 2 MB</p>
    </el-upload>
    <template v-if="errors.length">
      <el-alert type="error" title="校验未通过，整批已拒绝入库" :closable="false" />
      <el-table :data="errors" max-height="280" size="small" border>
        <el-table-column prop="row_no" label="行号" width="60" />
        <el-table-column prop="column" label="列" width="90" />
        <el-table-column prop="raw_value" label="原值" min-width="100" show-overflow-tooltip />
        <el-table-column prop="message" label="原因" min-width="170" />
      </el-table>
    </template>
    <template #footer><el-button @click="upload = false">取消</el-button>
      <el-button type="primary" :disabled="!file" :loading="saving" @click="submitFile">确认导入</el-button></template>
  </el-dialog>
</template>
<style scoped>p { overflow-wrap: anywhere; margin-bottom: 8px; } .el-upload { margin-top: 12px; }</style>
