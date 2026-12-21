// 仅由独立 MySQL 上的浏览器集成测试加载。
export async function checkLogin(frame, password, report) {
  const doc = () => frame.contentDocument
  const find = selector => doc().querySelector(selector)
  const location = () => frame.contentWindow.location
  const path = () => location().pathname

  async function waitFor(check, step) {
    for (let attempt = 0; attempt < 300; attempt++) {
      if (check()) return report(step)
      await new Promise(resolve => setTimeout(resolve, 50))
    }
    throw Error(step + ' failed at ' + path())
  }

  function fill(field, value) {
    const input = find('input[name=' + field + ']')
    input.value = value
    input.dispatchEvent(new Event('input', { bubbles: true }))
  }

  function click(text) {
    const button = [...doc().querySelectorAll('button')].find(b => b.textContent.trim() === text)
    if (!button) throw Error('未找到按钮 ' + text)
    button.click()
  }

  function login(name, secret) {
    fill('username', name)
    find('input[name=username]').dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    if (doc().activeElement.name !== 'password') throw Error('回车后未聚焦密码框')
    fill('password', secret)
    find('form').requestSubmit()
  }

  await waitFor(() => find('form') && path() === '/login' && location().search.includes('redirect='), 'guest')
  find('form').requestSubmit()
  await waitFor(() => doc().querySelectorAll('.el-form-item__error').length === 2, 'required')
  login('reviewer_a', 'incorrect')
  await waitFor(() => find('.el-alert')?.innerText.includes('用户名或密码错误'), 'bad-password')

  for (const [name, home, denied, expected] of [
    ['reviewer_a', '/workbench', '/strategy/rule/edit/R-1', '风控态势大盘,风控审核工作台,事件仿真测试'],
    ['strategist_a', '/dashboard', '/audit', '风控态势大盘,策略与规则配置,事件仿真测试'],
    ['admin_a', '/dashboard', '/workbench', '风控态势大盘,审计日志中心,系统与账号配置'],
  ]) {
    const atHome = () => path() === home && find('.el-header')?.innerText.includes(name)
    login(name, password)
    await waitFor(atHome, name)
    const menu = [...doc().querySelectorAll('.el-menu-item')].map(el => el.textContent.trim())
    if (menu.join(',') !== expected) throw Error('菜单不符 ' + name)
    const previous = doc()
    location().reload()
    await waitFor(() => doc() !== previous && atHome(), 'restore')
    location().href = denied
    await waitFor(() => path() === '/403' && find('.el-result'), 'forbidden')
    click('返回首页')
    await waitFor(atHome, 'home')
    click('退出登录')
    await waitFor(() => path() === '/login' && find('form') && !localStorage.getItem('risk_token'), 'logout')
  }
  localStorage.setItem('risk_token', 'expired')
  location().href = '/audit'
  await waitFor(() => find('form') && !localStorage.getItem('risk_token') && path() === '/login', 'invalid')
}
