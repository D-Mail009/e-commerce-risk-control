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
    const canvas = find('.network canvas')
    const pixels = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data
    // 取蓝色中心账号节点内部一点，避免依赖视口和设备像素比。
    const pos = pixels.findIndex((v, i) => i % 4 === 0 && v === 64 && pixels[i+1] === 158 && pixels[i+2] === 255) / 4
    if (pos < 0) throw Error('中心节点未绘制')
    const box = canvas.getBoundingClientRect()
    const coords = { bubbles: true, clientX: box.left + (pos % canvas.width) * box.width / canvas.width,
      clientY: box.top + Math.floor(pos / canvas.width) * box.height / canvas.height + 10 }
    for (const name of ['mousemove', 'mousedown', 'mouseup', 'click']) {
      canvas.dispatchEvent(new frame.contentWindow.MouseEvent(name, coords))
    }
    await waitFor(() => ['账号', '-R4', '涉事用户', '关联事件'].every(s =>
      find('.network .popover')?.innerText.includes(s)), 'graph-detail')
    find('.network .popover button').click()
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

  function menuItem(text) {
    const el = [...doc().querySelectorAll('.el-menu-item')].find(item => item.textContent.trim() === text)
    el.click()
  }

  async function dashboard(reviewer) {
    menuItem('风控态势大盘')
    await waitFor(() => doc().querySelectorAll('.dashboard canvas').length === 3, 'charts')
    if (Boolean(find('.kpi.clickable')) !== reviewer) throw Error('待审案件跳转权限错误')
    find('#tab-degrade').click()
    await waitFor(() => find('.dashboard')?.innerText.includes('异常与兜底明细'), 'degrade')
    find('#tab-overview').click()
    await waitFor(() => find('.kpis'), 'overview')
    if (reviewer) {
      find('.kpi.clickable').click()
      await waitFor(() => path() === '/workbench' && location().search.includes('view=pending'), 'pending-link')
    }
  }

  async function simulation() {
    menuItem('事件仿真测试')
    await waitFor(() => find('.simulation'), 'simulation')
    click('运行仿真检测')
    await waitFor(() => find('.simulation-result')?.innerText.includes('仅展示决策结论'), 'manual')
    find('.run .el-switch').click()
    await waitFor(() => find('.simulation-result')?.innerText.includes('填写参数'), 'discard')
    click('运行仿真检测')
    await waitFor(() => find('.simulation-result')?.innerText.includes('降级放行'), 'simulated-fault')
    find('.run .el-switch').click()
    doc().querySelectorAll('.simulation .el-radio')[1].click()
    await waitFor(() => find('.el-dialog .el-table__row'), 'samples')
    click('引用')
    await waitFor(() => find('.feature b') && !find('.feature .el-input-number'), 'snapshot')
    click('运行仿真检测')
    await waitFor(() => find('.simulation-result')?.innerText.includes('适用生效规则'), 'six-steps')
    if (doc().querySelectorAll('.simulation-result summary').length !== 6 ||
        doc().querySelectorAll('.simulation-result .el-descriptions__label').length !== 14) throw Error('仿真链路不完整')
  }

  async function strategy() {
    menuItem('策略与规则配置')
    await waitFor(() => find('.thresholds') && find('#pane-rules .el-table__row'), 'rules')
    click('编辑阈值')
    await waitFor(() => find('.el-dialog textarea')?.offsetWidth, 'threshold-dialog')
    const review = find('.el-dialog .el-input-number input')
    function setReview(value) {
      review.value = value
      for (const evt of ['input', 'change']) review.dispatchEvent(new Event(evt, { bubbles: true }))
    }
    setReview('85')
    click('确认变更')
    await waitFor(() => doc().body.innerText.includes('阈值须满足'), 'threshold-invalid')
    setReview('60')
    reason()
    find('.el-dialog .el-radio').click()
    click('确认变更')
    await waitFor(() => find('.thresholds')?.innerText.includes('V2'), 'threshold')
    click('新增规则')
    await waitFor(() => find('input[name=rule_code]'), 'new-rule')
    fill('rule_code', 'R-CHROME')
    fill('rule_name', '浏览器联调规则')
    click('添加条件组')
    await waitFor(() => doc().querySelectorAll('.builder section').length === 2, 'ast')
    click('保存')
    await waitFor(() => doc().body.innerText.includes('变更原因并选择验证方式'), 'change-required')
    click('取消')
    await waitFor(() => find('.el-message-box')?.innerText.includes('尚未保存'), 'dirty')
    click('继续编辑')
    reason()
    find('.edit .el-radio').click()
    click('保存')
    const row = (selector, text) => [...doc().querySelectorAll(selector + ' .el-table__row')].find(r => r.innerText.includes(text))
    const rule = () => row('#pane-rules', 'R-CHROME')
    await waitFor(rule, 'rule-added')
    rule().querySelector('.el-switch').click()
    await waitFor(() => find('.el-dialog textarea')?.offsetWidth, 'toggle-dialog')
    reason()
    find('.el-dialog .el-radio').click()
    click('确认变更')
    await waitFor(() => rule()?.querySelector('.el-switch:not(.is-checked)'), 'disabled')
    rule().querySelector('button').click()
    await waitFor(() => doc().querySelectorAll('.edit .el-timeline-item').length === 2, 'versions')
    fill('rule_name', '浏览器联调修改')
    reason()
    find('.edit .el-radio').click()
    // 在临时实例中模拟另一个编辑会话先保存，当前表单持有旧版本。
    const headers = { Authorization: 'Bearer ' + localStorage.getItem('risk_token'), 'Content-Type': 'application/json' }
    const list = (await (await fetch('/api/rules?keyword=R-CHROME', { headers })).json()).data
    const path = '/api/rules/' + list.list[0].rule_id
    const latest = (await (await fetch(path, { headers })).json()).data
    const concurrent = await fetch(path, { method: 'PUT', headers, body: JSON.stringify({
      rule_name: '并发会话版本', event_type: latest.event_type, version: latest.version, conditions: latest.conditions,
      score: latest.score, change_reason: '测试版本冲突', verify_method: 'experience',
    }) })
    if ((await concurrent.json()).code !== 0) throw Error('并发会话保存失败')
    click('保存')
    const conflictDialog = () => [...doc().querySelectorAll('.el-dialog')].find(el =>
      el.offsetWidth && el.innerText.includes('规则已被其他用户修改'))
    await waitFor(conflictDialog, 'version-conflict')
    click('保留当前内容')
    await waitFor(() => !conflictDialog(), 'preserve')
    if (find('input[name=rule_name]').value !== '浏览器联调修改') throw Error('冲突丢弃了本地内容')
    click('保存')
    await waitFor(conflictDialog, 'conflict-again')
    click('重新加载')
    await waitFor(() => find('input[name=rule_name]')?.value === '并发会话版本', 'reload-latest')
    fill('rule_name', '浏览器联调修改')
    reason()
    find('.edit .el-radio').click()
    click('保存')
    await waitFor(() => rule()?.innerText.includes('联调修改'), 'edited')
    find('#tab-lists').click()
    await waitFor(() => find('#pane-lists .el-table__row'), 'lists')
    click('新增名单')
    await waitFor(() => find('input[name=subject]')?.offsetWidth, 'entry-dialog')
    fill('subject', 'U-CHROME')
    reason()
    click('保存名单')
    const entry = () => row('#pane-lists','U-CHROME')
    await waitFor(entry, 'entry')
    entry().querySelectorAll('button')[2].click()
    await waitFor(() => find('#pane-lists textarea')?.offsetWidth, 'remove-dialog')
    reason()
    click('确认移出')
    await waitFor(() => entry()?.innerText.includes('已移出'), 'removed')
    entry().querySelector('button').click()
    await waitFor(() => [...doc().querySelectorAll('#pane-lists .el-dialog p')].some(p =>
      p.innerText.includes('移出信息') && p.innerText.includes('核实正常交易')), 'removal-detail')
    find('#pane-lists .el-dialog__footer button').click()
    click('批量导入')
    await waitFor(() => find('.el-upload__input'), 'import')
    const win = frame.contentWindow
    const transfer = new win.DataTransfer()
    const csv = ['黑名单,设备,DEV-A1,批量测试,','白名单,设备,DEV-A2,批量测试,','黑名单,手机号,123,非法手机号,',
      '灰名单,设备,DEV-A4,批量测试,','白名单,设备,DEV-A5,批量测试,'].join('\n')
    transfer.items.add(new win.File([csv], 'bad.csv', {type:'text/csv'}))
    const input = find('.el-upload__input')
    input.files = transfer.files
    input.dispatchEvent(new win.Event('change', {bubbles:true}))
    await waitFor(() => find('.el-upload-list__item'), 'file')
    click('确认导入')
    await waitFor(() => doc().body.innerText.includes('整批已拒绝入库') && doc().body.innerText.includes('主体值格式非法'), 'atomic')
    click('取消')
  }

  async function adminPages() {
    menuItem('审计日志中心')
    await waitFor(() => path() === '/audit' && find('.el-table__row'), 'audit')
    click('校验哈希链')
    await waitFor(() => find('.el-alert--success')?.innerText.includes('已核验'), 'verified')
    click('查看详情')
    await waitFor(() => find('.el-dialog .compare'), 'before-after')
    find('.el-dialog__headerbtn').click()
    menuItem('系统与账号配置')
    await waitFor(() => path() === '/system' && doc().querySelectorAll('.el-table__row').length === 4 &&
      find('.console-page').innerText.includes('兜底策略') &&
      find('.console-page').innerText.includes('1h / 24h / 7d / 30d'), 'accounts')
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
    await dashboard(name === 'reviewer_a')
    if (name === 'strategist_a') {
      await simulation()
      await strategy()
    }
    if (name === 'admin_a') await adminPages()
    click('退出登录')
    await waitFor(() => path() === '/login' && find('form') && !localStorage.getItem('risk_token'), 'logout')
  }
  localStorage.setItem('risk_token', 'expired')
  location().href = '/audit'
  await waitFor(() => find('form') && !localStorage.getItem('risk_token') && path() === '/login', 'invalid')
}
