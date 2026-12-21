export const roleNames = {
  reviewer: '风控审核员', strategist: '风控策略师', admin: '系统管理员',
}

export const menus = [
  { path: '/dashboard', name: 'Dashboard', title: '态势大盘', label: '风控态势大盘', icon: 'DataAnalysis', roles: ['reviewer', 'strategist', 'admin'] },
  { path: '/workbench', name: 'Workbench', title: '审核工作台', label: '风控审核工作台', icon: 'DocumentChecked', roles: ['reviewer'] },
  { path: '/strategy', name: 'Strategy', title: '策略中心', label: '策略与规则配置', icon: 'Setting', roles: ['strategist'] },
  { path: '/simulation', name: 'Simulation', title: '事件仿真', label: '事件仿真测试', icon: 'VideoPlay', roles: ['reviewer', 'strategist'] },
  { path: '/audit', name: 'Audit', title: '审计中心', label: '审计日志中心', icon: 'Notebook', roles: ['admin'] },
  { path: '/system', name: 'System', title: '系统配置', label: '系统与账号配置', icon: 'User', roles: ['admin'] },
]

export function getDefaultPathByRole(role) {
  if (role === 'reviewer') return '/workbench'
  if (role === 'strategist' || role === 'admin') return '/dashboard'
  return '/403'
}

export const ruleEdit = {
  path: '/strategy/rule/edit/:ruleCode?', name: 'RuleEdit', title: '规则编辑', roles: ['strategist'],
}

export async function guard(to, auth) {
  if (auth.isLoggedIn && !auth.user) await auth.fetchMe()
  if (!auth.isLoggedIn) {
    return to.meta.requiresAuth ? { path: '/login', query: { redirect: to.fullPath } } : true
  }
  if (to.meta.roles && !to.meta.roles.includes(auth.role)) return '/403'
  // Vue Router 同时匹配 /login、/login/ 和大小写变体。
  if (to.name === 'Root' || to.name === 'Login') return getDefaultPathByRole(auth.role)
  return true
}
