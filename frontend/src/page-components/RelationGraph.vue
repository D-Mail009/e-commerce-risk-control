<script setup>
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { init, use } from 'echarts/core'
import { GraphChart } from 'echarts/charts'
import { CanvasRenderer } from 'echarts/renderers'
import { dimensions } from '../workbench.js'

use([GraphChart, CanvasRenderer])
const props = defineProps({ graph: { type: Object, required: true }, large: Boolean })
const container = ref()
const selected = ref(null)
const error = ref(false)
const relation = { same_device: '同设备指纹', same_ip: '同IP', same_address: '同收货地址', same_phone: '同收货手机号' }
let chart, observer

function layout(graph) {
  const entities = graph.nodes.filter(n => n.node_type !== 'buyer').sort((a, b) =>
    a.node_id < b.node_id ? -1 : a.node_id > b.node_id ? 1 : 0)
  const groups = new Map(entities.map(n => [n.node_id, []]))
  for (const n of graph.nodes.filter(n => n.node_type === 'buyer' && !n.is_center)) {
    const first = entities.find(entity => graph.edges.some(e => e.source === n.node_id && e.target === entity.node_id))
    if (first) groups.get(first.node_id).push(n)
  }
  const points = new Map([[graph.center.node_id, [0, 0]]])
  const step = 2 * Math.PI / entities.length
  for (const [index, n] of entities.entries()) {
    const peers = groups.get(n.node_id)
    const angle = step * index
    points.set(n.node_id, [Math.cos(angle), Math.sin(angle)])
    peers.forEach((peer, i) => {
      const a = angle + ((i + .5) / peers.length - .5) * step
      points.set(peer.node_id, [2 * Math.cos(a), 2 * Math.sin(a)])
    })
  }
  return graph.nodes.map(n => {
    const buyer = n.node_type === 'buyer'
    const [x, y] = points.get(n.node_id) || [0, 0]
    return {
      id: n.node_id, name: n.label, x, y, node: n, symbol: buyer ? 'circle' : 'roundRect',
      symbolSize: buyer ? (n.is_center ? 48 : 36) : [110, 32],
      itemStyle: buyer ? { color: n.is_center ? '#409eff' : '#67c23a' }
        : { color: '#fff', borderWidth: 1, borderColor: '#dcdfe6', borderRadius: 4 },
      label: { show: true, position: buyer ? 'bottom' : 'inside', width: buyer ? 80 : 100,
        fontSize: 11, color: '#303133', overflow: 'truncate', formatter: () => n.label },
    }
  })
}

function draw() {
  try {
    error.value = false
    selected.value = null
    chart.setOption({
      animation: false,
      series: [{ type: 'graph', layout: 'none', roam: true, left: 60, right: 60, top: 36, bottom: 48,
        data: layout(props.graph), links: props.graph.edges,
        lineStyle: { width: 1.5, color: '#c0c4cc' },
        edgeLabel: { show: true, fontSize: 10, formatter: p => relation[p.data.relation_type] },
        emphasis: { focus: 'adjacency' }, labelLayout: { hideOverlap: true },
      }],
    }, true)
  } catch {
    error.value = true
  }
}
onMounted(() => {
  chart = init(container.value)
  chart.on('click', p => { if (p.dataType === 'node') selected.value = p.data.node })
  observer = new ResizeObserver(() => chart.resize())
  observer.observe(container.value)
  draw()
})
watch(() => props.graph, draw)
onBeforeUnmount(() => {
  observer?.disconnect()
  chart?.dispose()
})
defineExpose({ resize: () => chart?.resize() })
</script>

<template>
  <div class="network">
    <el-alert v-if="error" type="error" title="图谱加载失败" :closable="false">
      <el-button link @click="draw">重试</el-button>
    </el-alert>
    <div ref="container" :style="{height: large ? '70vh' : '320px'}" />
    <el-button class="reset" size="small" @click="draw">复位视图</el-button>
    <el-card v-if="selected" class="popover">
      <div class="line"><b>{{ dimensions[selected.node_type] }}</b><el-button link @click="selected = null">关闭</el-button></div>
      <div>{{ selected.value }}</div>
      <div>{{ selected.relation_types.map(t => relation[t]).join('、') || '涉事用户' }}</div>
      <div>关联事件 {{ selected.event_count }} 条</div>
    </el-card>
  </div>
</template>

<style scoped>
.network { position: relative; background: #fafafa; border: 1px solid #e4e7ed; }
.reset { position: absolute; right: 8px; top: 8px; }
.popover { position: absolute; bottom: 8px; right: 8px; max-width: 80%; font-size: 12px; overflow-wrap: anywhere; }
</style>
