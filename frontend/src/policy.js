import { features } from './workbench.js'

export const isBoolean = key => ['same_user_login_ip_city_diff', 'is_proxy_or_idc_ip'].includes(key)
export const defaults = () => Object.fromEntries(Object.keys(features).map(k =>
  [k, isBoolean(k) ? false : k.endsWith('_reg_users_24h') ? 1 : 0]))
export const methods = { simulation: '仿真验证', replay: '历史样本回放', experience: '经验判断' }
export const blankChange = () => ({ change_reason: '', verify_method: '' })
export const validChange = f => f.change_reason.trim().length >= 5 && f.change_reason.length <= 200 && !!methods[f.verify_method]
export const newClause = () => ({ feature: 'user_reg_age_hours', op: '<', value: 24 })
export const newGroup = () => ({ logic: 'AND', conditions: [newClause()] })
export const operators = key => isBoolean(key) ? ['=='] : ['>', '>=', '<', '<=', '==']
export const validConditions = ({ groups }) => groups.length > 0 && groups.length <= 2 &&
  groups.every(group => group.logic === 'AND' && group.conditions.length > 0 && group.conditions.length <= 5 &&
    group.conditions.every(c => Object.hasOwn(features, c.feature) && operators(c.feature).includes(c.op) &&
      (isBoolean(c.feature) ? typeof c.value === 'boolean' : Number.isFinite(c.value))))

export function greyExpiry(now = Date.now()) {
  return new Date(now + (30 * 24 + 8) * 3600000).toISOString().slice(0, 10)
}
