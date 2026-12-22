<script setup>
defineProps({ data: Object, loading: Boolean, failed: Boolean, empty: String, error: String })
defineEmits(['page', 'reset'])
</script>
<template>
  <el-skeleton v-if="loading" :rows="6" animated />
  <el-alert v-else-if="failed" :title="error || '数据加载失败，请稍后重试'" type="error" :closable="false">
    <el-button link @click="$emit('page', data.page)">重试</el-button>
  </el-alert>
  <el-empty v-else-if="!data.total" :description="empty || '暂无符合条件的记录'">
    <el-button @click="$emit('reset')">重置筛选</el-button>
  </el-empty>
  <template v-else>
    <slot />
    <el-pagination :current-page="data.page" :page-size="data.page_size" :total="data.total"
      :page-sizes="[10,20,50,100]" layout="total, sizes, prev, pager, next, jumper"
      @current-change="$emit('page', $event)" @size-change="$emit('page', 1, $event)" />
  </template>
</template>
