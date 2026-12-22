import { test } from 'node:test'
import assert from 'node:assert/strict'
import { controls, confirmPayload, queueParams } from '../src/workbench.js'

test('重开人不能改判，持有人以外的审核员只读', () => {
  const c = { status: 'reviewing', source: 'system_auto_reject', last_reopen_by: 1, current_round: 2, claimed_by: 2 }
  assert.equal(controls(c, 1).locked, true)
  assert.equal(controls(c, 2).reverse, true)
  assert.equal(controls(c, 2).dispose, false)
  assert.equal(controls({ ...c, claimed_by: 1 }, 1).reverse, false)
})

test('只有仍拦截的自动案可以重开，归档后不再提供操作', () => {
  const c = { status: 'resolved', source: 'system_auto_reject', final_conclusion: 'manual_reject' }
  assert.equal(controls(c, 2).reopen, true)
  assert.equal(controls({ ...c, final_conclusion: 'manual_pass' }, 2).reopen, false)
  assert.ok(Object.values(controls({ ...c, status: 'archived' }, 1)).every(v => v === false))
})

test('确认名单默认全保留，逐项覆盖候选', () => {
  const batch = { confirm_batch_id: 8, items: [{ list_entry_id: 4 }, { list_entry_id: 2 }] }
  assert.deepEqual(confirmPayload(batch, []).items.map(i => i.decision), ['keep', 'keep'])
  assert.deepEqual(confirmPayload(batch, [2]).items.map(i => i.decision), ['keep', 'remove'])
})

test('快捷筛选优先，组合查询的结束时间覆盖当天', () => {
  const f = { states: ['pending_review', 'resolved'], keyword: ' U-A ', range: ['2026-12-20', '2026-12-21'] }
  const query = queueParams(f, 3)
  assert.equal(query.status, 'pending_review,resolved')
  assert.equal(query.keyword, 'U-A')
  assert.equal(query.trigger_time_end, '2026-12-21 23:59:59')
  assert.equal(queueParams({ ...f, quick: 'all' }, 1).status, undefined)
})
