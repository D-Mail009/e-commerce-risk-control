import test from 'node:test'
import assert from 'node:assert/strict'
import { menus, ruleEdit, guard, getDefaultPathByRole } from '../src/router/permissions.js'

for (const [role, home, visible] of [
  ['reviewer', '/workbench', ['/dashboard', '/workbench', '/simulation']],
  ['strategist', '/dashboard', ['/dashboard', '/strategy', '/simulation']],
  ['admin', '/dashboard', ['/dashboard', '/audit', '/system']],
]) {
  test(role + ' 默认首页、菜单与直接访问', async () => {
    const auth = { role, isLoggedIn: true, user: { role } }
    assert.equal(getDefaultPathByRole(role), home)
    for (const path of ['/', '/login', '/LOGIN/']) {
      const name = path === '/' ? 'Root' : 'Login'
      assert.equal(await guard({ path, name, meta: {} }, auth), home)
    }
    for (const path of ['/strategy/rule/edit', '/strategy/rule/edit/R-1']) {
      assert.equal(await guard({ path, meta: ruleEdit }, auth), role === 'strategist' ? true : '/403')
    }
    assert.deepEqual(menus.filter(m => m.roles.includes(role)).map(m => m.path), visible)
    for (const menu of menus) {
      const result = await guard({ path: menu.path, meta: menu }, auth)
      assert.equal(result, visible.includes(menu.path) ? true : '/403')
    }
  })
}

test('未登录保留原路径和查询参数，登录页公开', async () => {
  const to = { meta: { requiresAuth: true }, fullPath: '/workbench?tab=1' }
  assert.deepEqual(await guard(to, {}), { path: '/login', query: { redirect: to.fullPath } })
  assert.equal(await guard({ path: '/login', meta: {} }, {}), true)
})

test('刷新时必须等待身份恢复，失败后回登录页', async () => {
  const to = { path: '/audit', fullPath: '/audit', meta: { requiresAuth: true, roles: ['admin'] } }
  const auth = { isLoggedIn: true, async fetchMe() { this.role = 'reviewer' } }
  assert.equal(await guard(to, auth), '/403')
  auth.fetchMe = async () => { auth.isLoggedIn = false }
  assert.equal((await guard(to, auth)).path, '/login')
})
