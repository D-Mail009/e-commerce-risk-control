import { http } from './client.js'

export const getOverview = params => http.get('/dashboard/overview', { params })
export const getDegrade = params => http.get('/dashboard/degrade', { params })
