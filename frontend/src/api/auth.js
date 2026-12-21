import { http } from './client.js'

// API-01
export const login = data => http.post('/auth/login', data)
// API-02
export const logout = () => http.post('/auth/logout')
// API-03
export const getMe = () => http.get('/auth/me')
