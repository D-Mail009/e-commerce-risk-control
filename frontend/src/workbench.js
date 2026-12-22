export const CASE_STATUS_MAP = {
  pending_review: ['待审', 'warning'], reviewing: ['审核中', 'primary'],
  resolved: ['已处置', 'success'], archived: ['已归档', 'info'],
}
export const RISK_LEVEL_MAP = { high: ['高风险', 'danger'], medium: ['中风险', 'warning'], low: ['低风险', 'success'] }
export const DECISION_MAP = {
  pass: ['放行', 'success'], review: ['转人审', 'warning'], reject: ['自动拦截', 'danger'],
  manual_pass: ['人工放行', 'success'], manual_reject: ['人工拦截', 'danger'],
  manual_reject_blacklist: ['拦截并拉黑', 'danger'], auto_reject: ['自动拦截', 'danger'],
}
export const events = {
  login: '登录', coupon_receive: '领券', order_create: '下单', order_pay: '支付', after_sale_apply: '售后退款',
}
export const dimensions = { buyer: '账号', user: '账号', device: '设备', ip: 'IP', phone: '手机号', address: '收货地址' }
export const business = {
  created: '待支付', paid_shipping: '已支付待发货', completed: '已完成', cancelled_by_risk: '风控取消',
  cancelled_by_user: '用户已取消', closed_timeout: '超时关闭', valid: '有效', invalid_by_risk: '风控作废',
  used: '已核销', expired: '已过期', pending_process: '待处理', rejected_by_risk: '风控驳回',
  refund_completed: '退款完成', withdrawn_by_user: '用户已撤回', suspended: '挂起', normal: '正常',
  blocked: '已拦截', released: '已解除',
}
export const features = {
  user_reg_age_hours: '注册时长（小时）', same_device_reg_users_24h: '设备注册人数 · 24h',
  same_ip_reg_users_24h: 'IP 注册人数 · 24h', same_device_coupon_cnt_1h: '设备领券次数 · 1h',
  same_ip_coupon_cnt_1h: 'IP 领券次数 · 1h', same_user_coupon_cnt_1h: '账号领券次数 · 1h',
  same_device_order_cnt_1h: '设备下单次数 · 1h', same_user_unpaid_order_cnt_24h: '待支付订单 · 24h',
  same_user_login_ip_city_diff: '异地登录', same_user_order_pay_cnt_1h: '支付次数 · 1h',
  same_address_refund_users_30d: '同址退款人数 · 30d', same_phone_refund_rate_24h: '同手机号退款率 · 24h',
  same_user_high_value_refund_cnt_7d: '高额退款次数 · 7d', is_proxy_or_idc_ip: '代理或机房 IP',
}
export const display = v => typeof v === 'boolean' ? (v ? '是' : '否') : (v ?? '—')
export function controls(c, userId) {
  const reviewing = c.status === 'reviewing'
  const mine = reviewing && c.claimed_by === userId
  const resolved = c.status === 'resolved'
  const reopened = c.source === 'system_auto_reject' && c.current_round > 1
  return {
    claim: c.status === 'pending_review', locked: reviewing && !mine, release: mine,
    dispose: mine && c.source === 'system_review' && c.current_round === 1,
    reverse: mine && reopened && c.last_reopen_by !== userId,
    reopen: resolved && c.source === 'system_auto_reject' && ['auto_reject', 'manual_reject'].includes(c.final_conclusion),
    archive: resolved,
  }
}

export function confirmPayload(batch, removeIds) {
  return {
    confirm_batch_id: batch.confirm_batch_id,
    items: batch.items.map(({ list_entry_id }) => ({
      list_entry_id, decision: removeIds.includes(list_entry_id) ? 'remove' : 'keep',
    })),
  }
}

export function queueParams(f, page) {
  const range = f.range || []
  return {
    quick_view: f.quick || undefined, status: f.quick ? undefined : f.states.join(',') || undefined,
    keyword: f.keyword.trim() || undefined, source: f.source || undefined,
    risk_level: f.level || undefined, event_type: f.event || undefined,
    trigger_time_start: range[0] && range[0] + ' 00:00:00',
    trigger_time_end: range[1] && range[1] + ' 23:59:59', page, page_size: 20,
  }
}
