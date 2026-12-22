import { http } from './client.js'

export const listEntries = params => http.get('/lists', { params })
export const createEntry = data => http.post('/lists', data)
export const updateEntry = (id, data) => http.put('/lists/' + id, data)
export const removeEntry = (id, data) => http.post('/lists/' + id + '/remove', data)
export const downloadTemplate = () => http.get('/lists/import-template', { responseType: 'blob' })
export function importEntries(file) {
  const data = new FormData()
  data.append('file', file)
  return http.post('/lists/import', data)
}
