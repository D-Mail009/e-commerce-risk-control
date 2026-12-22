<script setup>
import { onBeforeUnmount, ref, watch } from 'vue'
import { init, use } from 'echarts/core'
import { BarChart, LineChart, PieChart } from 'echarts/charts'
import { GridComponent, TooltipComponent, LegendComponent, TitleComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import { ElMessage } from 'element-plus'
use([BarChart, LineChart, PieChart, GridComponent, TooltipComponent, LegendComponent, TitleComponent, CanvasRenderer])
const props = defineProps({ title: String, option: Object, loading: Boolean, empty: Boolean,
  height: { type: String, default: '280px' } })
const emit = defineEmits(['resize'])
const host = ref()
let chart, observer
function dispose() {
  observer?.disconnect()
  chart?.dispose()
  chart = null
}
watch(host, node => {
  dispose()
  if (!node) return
  chart = init(node)
  chart.setOption(props.option)
  chart.on('click', e => {
    if (e.seriesType === 'pie') ElMessage.info(e.name + '占比 ' + e.percent + '%')
  })
  observer = new ResizeObserver(() => {
    chart?.resize()
    emit('resize')
  })
  observer.observe(node)
}, { flush: 'post' })
watch(() => props.option, option => chart?.setOption(option, true))
onBeforeUnmount(dispose)
</script>
<template>
  <el-card shadow="never">
    <div class="panel-title">{{ title }}<slot name="extra" /></div>
    <el-skeleton v-if="loading" :rows="4" animated />
    <el-empty v-else-if="empty" :image-size="72" description="当前时间范围内暂无数据" :style="{height}" />
    <div v-else ref="host" :style="{height}"><slot /></div>
  </el-card>
</template>
