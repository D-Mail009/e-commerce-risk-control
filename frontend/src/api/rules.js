import { http } from './client.js'

export const listRules = params => http.get('/rules', { params })
export const getRule = id => http.get('/rules/' + id)
export const createRule = data => http.post('/rules', data)
export const updateRule = (id, data) => http.put('/rules/' + id, data)
export const toggleRule = (id, data) => http.post('/rules/' + id + '/toggle', data)
export const listRuleVersions = (id, params) => http.get('/rules/' + id + '/versions', { params })
export const getThresholds = () => http.get('/thresholds')
export const updateThresholds = data => http.put('/thresholds', data)
