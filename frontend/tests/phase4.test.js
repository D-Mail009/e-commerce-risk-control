import { test } from 'node:test'
import assert from 'node:assert/strict'
import { createRenderer, h, nextTick, ref } from 'vue'
import { defaults, validChange, validConditions, greyExpiry, newGroup, newClause } from '../src/policy.js'
import { usePolling } from '../src/composables/usePolling.js'
import { usePage } from '../src/composables/usePage.js'

test('仿真初值独立且覆盖 14 项特征', () => {
  const f = defaults()
  assert.equal(Object.keys(f).length, 14)
  assert.equal(Object.values(f).filter(v => typeof v === 'boolean').length, 2)
  assert.equal(f.same_device_reg_users_24h, 1)
  f.is_proxy_or_idc_ip = true
  assert.equal(defaults().is_proxy_or_idc_ip, false)
})
test('规则禁止额外条件组、超限条件和布尔值混用', () => {
  const ast = { groups: [newGroup(), newGroup()] }
  for (const g of ast.groups) g.conditions = Array.from({length: 5}, newClause)
  assert.equal(validConditions(ast), true)
  assert.equal(validConditions({ groups: [...ast.groups, newGroup()] }), false)
  ast.groups[1].conditions.push(newClause())
  assert.equal(validConditions(ast), false)
  ast.groups.pop()
  const condition = ast.groups[0].conditions[0]
  Object.assign(condition, { feature: 'is_proxy_or_idc_ip', op: '==', value: 1 })
  assert.equal(validConditions(ast), false)
  condition.value = false
  assert.equal(validConditions(ast), true)
  condition.op = '>'
  assert.equal(validConditions(ast), false)
})
test('灰名单到期日使用北京自然日，跨年无偏差', () => {
  assert.equal(greyExpiry(Date.parse('2026-12-31T15:59:59Z')), '2027-01-30')
  assert.equal(greyExpiry(Date.parse('2026-12-31T16:00:00Z')), '2027-01-31')
})
test('原因与验证方式同时必填', () => {
  assert.equal(validChange({change_reason:' 有效 ', verify_method:'replay'}), false)
  assert.equal(validChange({change_reason:'通过回放验证', verify_method:''}), false)
  assert.equal(validChange({change_reason:'通过回放验证', verify_method:'replay'}), true)
})
test('翻页保留启用值 0，忽略迟到响应', async () => {
  const requests = []
  const {data, search, load} = usePage(params => new Promise(resolve => requests.push({params, resolve})))
  const first = search({enabled:1})
  const second = search({enabled:0, keyword:''})
  requests[1].resolve({page:1, page_size:20, list:['new'], total:30})
  await second
  requests[0].resolve({page:1, page_size:20, list:['old'], total:1})
  await first
  assert.deepEqual(data.value.list, ['new'])
  const next = load(2)
  assert.deepEqual(requests[2].params, {enabled:0, page:2, page_size:20})
  requests[2].resolve({page:2, list:['second'], total:30, page_size:20})
  await next
})
test('大盘轮询跳过重叠、隐藏暂停、可见重启，卸载后清理', async t => {
  const document = new EventTarget()
  globalThis.document = document
  t.after(() => { delete globalThis.document })
  const timers = new Map()
  t.mock.method(globalThis, 'setInterval', (fn, ms) => { timers.set(fn, ms); return fn })
  t.mock.method(globalThis, 'clearInterval', fn => timers.delete(fn))
  const intervalMs = ref(5000)
  const enabled = ref(true)
  const calls = []
  const renderer = createRenderer({ createElement: () => ({}), insert() {}, remove() {}, parentNode() {}, nextSibling() {} })
  const app = renderer.createApp({
    setup() {
      usePolling(() => new Promise(resolve => calls.push(resolve)), { intervalMs, enabled })
      return () => h('div')
    },
  })
  app.mount({})
  const tick = [...timers.keys()][0]
  const pending = tick()
  await tick()
  assert.equal(calls.length, 1)
  calls[0]()
  await pending
  document.hidden = true
  document.dispatchEvent(new Event('visibilitychange'))
  assert.equal(timers.size, 0)
  document.hidden = false
  document.dispatchEvent(new Event('visibilitychange'))
  intervalMs.value = 30000
  await nextTick()
  assert.deepEqual([...timers.values()], [30000])
  app.unmount()
  document.dispatchEvent(new Event('visibilitychange'))
  assert.equal(timers.size, 0)
})
