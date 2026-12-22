import { http } from './client.js'

export const listAuditLogs = params => http.get('/audit-logs', { params })
export const getAuditLog = id => http.get('/audit-logs/' + id)
export const verifyChain = () => http.get('/audit-logs/verify')
