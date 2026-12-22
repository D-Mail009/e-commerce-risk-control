import { http } from './client.js'

export const listAccounts = params => http.get('/system/accounts', { params })
export const getSystemParams = () => http.get('/system/params')
