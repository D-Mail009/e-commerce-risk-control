import { http } from './client.js'

export const runSimulation = data => http.post('/simulate', data)
export const listSamples = params => http.get('/simulate/samples', { params })
