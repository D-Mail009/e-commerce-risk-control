<script setup>
defineProps({ items: Array, loading: Boolean, total: Number, page: Number, pageSize: { type: Number, default: 20 } })
defineEmits(['select-item', 'page-change'])
</script>

<template>
  <el-skeleton v-if="loading" animated />
  <el-empty v-else-if="!items.length" description="暂无案件审计记录" />
  <template v-else>
    <el-timeline>
      <el-timeline-item v-for="item in items" :key="item.audit_id" :timestamp="item.created_at" placement="top">
        <el-button link type="primary" @click="$emit('select-item', item)">{{ item.summary }}</el-button>
        <p>{{ item.username }} · {{ item.reason || '—' }}</p>
      </el-timeline-item>
    </el-timeline>
    <el-pagination v-if="total > pageSize" :current-page="page" :page-size="pageSize" :total="total"
      layout="prev, pager, next" @current-change="$emit('page-change', $event)" />
  </template>
</template>
