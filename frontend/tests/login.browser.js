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
    const button = [...doc().querySelectorAll('button')].find(b => b.textContent.trim() === text && b.offsetWidth)
    if (!button) throw Error('未找到按钮 ' + text)
    button.click()
  }

  function reason() {
    const field = [...doc().querySelectorAll('textarea')].find(el => el.offsetWidth)
    field.value = '核实正常交易'
    field.dispatchEvent(new Event('input', { bubbles: true }))
  }

  function ticket(label) {
    return [...doc().querySelectorAll('.ticket')].find(b => b.innerText.includes(label))
  }

  async function workbench() {
    await waitFor(() => ticket('待审'), 'queue')
    ticket('待审').click()
    await waitFor(() => find('.evidence')?.innerText.includes('1800.00') && find('.network canvas'), 'evidence')
    if (!find('.actions').innerText.includes('开始审核')) throw Error('打开详情意外占锁')
    find('.evidence .el-table__row').click()
    await waitFor(() => find('.evidence')?.innerText.includes('2500.00'), 'switch')
    click('开始审核')
    await waitFor(() => find('.actions textarea'), 'claim')
    find('.actions .el-radio').click()
    reason()
    click('提交处置')
    await waitFor(() => find('.case-confirm')?.innerText.includes('2 条事件'), 'confirm')
    click('确认提交')
    await waitFor(() => find('.actions')?.innerText.includes('人工放行') && ticket('自动拦截'), 'dispose')
    ticket('自动拦截').click()
    await waitFor(() => find('.actions')?.innerText.includes('重开复核'), 'auto')
    click('重开复核')
    await waitFor(() => find('.actions textarea')?.offsetWidth, 'reopen-dialog')
    reason()
    click('确认重开')
    await waitFor(() => find('.actions')?.innerText.includes('其他审核员复核'), 'separation')
    click('退出登录')
    await waitFor(() => path() === '/login' && find('form'), 'switch-reviewer')
    login('reviewer_b', password)
    await waitFor(() => ticket('待审'), 'reopened')
    ticket('待审').click()
    await waitFor(() => find('.actions')?.innerText.includes('开始审核'), 'second-review')
    click('开始审核')
    await waitFor(() => find('.actions textarea'), 'second-claim')
    find('.actions .el-radio').click()
    reason()
    click('提交复核')
    await waitFor(() => find('.case-confirm')?.offsetWidth, 'reverse')
    click('确认提交')
    await waitFor(() => find('.actions .el-dialog')?.innerText.includes('198.51.100.88'), 'blacklist')
    if (find('.actions .el-dialog input[type=checkbox]').checked) throw Error('错误默认移出')
    click('确认处理')
    await waitFor(() => find('.case-confirm')?.innerText.includes('保留全部'), 'keep')
    click('确认提交')
    await waitFor(() => find('.actions')?.innerText.includes('已恢复') &&
      !find('.actions').innerText.includes('处理黑名单确认'), 'recovered')
    click('归档')
    await waitFor(() => find('.actions .el-dialog')?.innerText.includes('归档后为终态'), 'archive-dialog')
    click('确认归档')
    await waitFor(() => find('.actions')?.innerText.includes('已归档（终态）') &&
      find('.actions').innerText.includes('已恢复'), 'archive')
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
    if (name === 'reviewer_a') await workbench()
    click('退出登录')
    await waitFor(() => path() === '/login' && find('form') && !localStorage.getItem('risk_token'), 'logout')
  }
  localStorage.setItem('risk_token', 'expired')
  location().href = '/audit'
  await waitFor(() => find('form') && !localStorage.getItem('risk_token') && path() === '/login', 'invalid')
}
